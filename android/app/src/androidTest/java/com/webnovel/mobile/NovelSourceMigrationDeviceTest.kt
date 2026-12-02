package com.webnovel.mobile

import android.graphics.Bitmap
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import kotlinx.coroutines.*
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList

class NovelSourceMigrationDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val root get() = OfflineStore.runtimeDir(ctx)
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private lateinit var fixture: PyObject
    private val run = "harbour-" + UUID.randomUUID().toString().take(8)
    private val title = "沿岸潮汐调查 $run"
    private fun uid(edition: String) = "$edition-$run"
    private fun url(edition: String) = "https://$edition.example/$run/"
    private fun key(edition: String) = searchNovelKey(uid(edition), url(edition))
    private fun ref(edition: String) = JSONObject().put("source_uid", uid(edition)).put("book_url", url(edition))
    private fun folder(edition: String) = File(root, "books/" + key(edition))
    private fun oldFiles() = folder("old").walkTopDown().filter { it.isFile }.associate {
        it.relativeTo(folder("old")).path to MessageDigest.getInstance("SHA-256").digest(it.readBytes()).toList()
    }
    private fun stored(edition: String) = JSONObject(File(root, "book_progress.json").readText()).getJSONObject(key(edition))
    private fun post(path: String, data: JSONObject) = runBlocking { gateway.httpPost(ep.port, path, data.toString()).parsed() }
    private fun get(path: String) = runBlocking { gateway.httpText(ep.port, path).parsed() }
    private val tasks = CopyOnWriteArrayList<String>()
    private val writes = CopyOnWriteArrayList<Pair<String, JSONObject>>()
    private val held = CompletableDeferred<Unit>()
    private val release = CompletableDeferred<Unit>()
    @Volatile private var targetWire = ""
    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 30_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun click(s: String) = wait(hasText(s) and hasClickAction()).performClick()
    private fun panel(m: SemanticsMatcher): SemanticsNodeInteraction {
        val list = wait(hasTestTag("position_list"))
        ui.waitUntil(m.description, 15_000) { runCatching { list.performScrollToNode(m) }.isSuccess }
        return ui.onNode(m and hasAnyAncestor(hasTestTag("position_list")))
    }
    private fun finishTask(id: String) {
        var result = JSONObject()
        ui.waitUntil("下载写入正文", 60_000) {
            result = get("/api/tasks/$id")
            result.optString("status") in listOf("done", "error", "stopped", "paused")
        }
        assertEquals(result.toString(), "done", result.getString("status"))
    }

    @Before fun setup() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val py = Python.getInstance()
        val ns = py.getModule("types").callAttr("ModuleType", "source_position_fixture")
        val code = inst.context.assets.open("novel_source_migration/harbour.py").bufferedReader().use { it.readText() }
        py.getModule("builtins").callAttr("exec", code, ns.get("__dict__"))
        fixture = ns.callAttr("Harbour", run, title)
        val task = post("/api/tasks", ref("old")).getString("id")
        tasks += task
        finishTask(task)
        post(bookPath(key("old"), "/progress"), JSONObject().put("idx", 3).put("pct", 47).put("name", "第二章 靠岸")
            .put("chapter_url", url("old") + "berth"))
    }

    @After fun cleanup() {
        release.complete(Unit)
        ui.activityRule.scenario.close()
        try {
            if (::ep.isInitialized) for (id in tasks) runBlocking { gateway.httpDelete(ep.port, "/api/tasks/$id") }
        } finally {
            if (::fixture.isInitialized) {
                fixture.callAttr("close")
                val f = File(root, "book_progress.json")
                if (f.isFile) {
                    val rows = JSONObject(f.readText())
                    for (edition in listOf("old", "new")) rows.remove(key(edition))
                    f.writeText(rows.toString())
                }
                for (edition in listOf("old", "new")) {
                    ReadingPages(ctx).close(ActivityBook("novel", key(edition)))
                    folder(edition).deleteRecursively()
                }
            }
            gateway.close()
        }
    }

    private fun search(delayOld: Boolean) {
        val sources = JSONArray(listOf("old", "new").map { ref(it).put("source_name", uid(it)) })
        val search = object : MangaSearchGateway by gateway {
            override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int, onEvent: (JSONObject) -> Unit): Int {
                check(path.startsWith("/api/search/stream?"))
                onEvent(JSONObject().put("groups", JSONArray().put(JSONObject().put("name", title).put("sources", sources)))
                    .put("finished", true).put("done", 2).put("total", 2))
                return 200
            }
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                val result = gateway.httpPost(port, path, json, auth)
                val body = JSONObject(json ?: "{}")
                if (path.startsWith("/api/search-toc?") && result.ok) {
                    if (body.getString("source_uid") == uid("new")) targetWire = result.parsed().getJSONObject("position_target").toString()
                    else if (delayOld) {
                        held.complete(Unit)
                        withContext(NonCancellable) { release.await() }
                    }
                }
                if (path.startsWith("/api/reading-position/")) writes += path.substringAfterLast("/") to body
                if (path == "/api/tasks" && result.ok) tasks += result.parsed().getString("id")
                return result
            }
        }
        ui.activityRule.scenario.onActivity { host -> host.setContent { MaterialTheme {
            var shelf by remember { mutableStateOf(false) }
            if (shelf) AppShell(gateway, EngineState.Ready(ep), "", {})
            else NovelSearchScreen(gateway, ep, {}, { shelf = true }, searchGateway = search)
        } } }
        wait(hasTestTag("novel_search_field")).performTextInput(title)
        wait(hasTestTag("novel_search_btn") and isEnabled()).performClick()
        wait(hasText("其他 1 个来源")).performScrollTo().performClick()
    }

    private fun move(revision: String) {
        val original = stored("old").toString()
        val files = oldFiles()
        assertTrue(files.isNotEmpty())
        val delayOld = revision == "reordered"
        search(delayOld)
        fun open(edition: String) {
            wait(hasContentDescription("查看${title}详情（${uid(edition)}）")).performScrollTo().performClick()
            wait(hasText("从其他版本迁入阅读位置") and hasClickAction()).performScrollTo().performClick()
        }
        if (delayOld) {
            open("old")
            ui.waitUntil(20_000) { held.isCompleted }
            click("返回作品")
            click("返回")
        }
        open("new")
        panel(hasTestTag("position_record:" + key("old")))
        release.complete(Unit)
        fun review() {
            panel(hasTestTag("position_record:" + key("old"))).performClick()
            panel(hasText("显示 1–20，共 24 项"))
            panel(hasText("下一页") and hasClickAction()).performClick()
            panel(hasText("显示 21–24，共 24 项"))
            panel(hasTestTag("position_chapter:" + url("new") + "berth")).performClick()
            panel(hasTestTag("position_previous")).performClick()
        }
        review()
        if (revision == "removed") {
            fixture.callAttr("expire_new_catalog")
            panel(hasTestTag("position_apply")).performClick()
            panel(hasTestTag("position_error")).assertExists()
            assertFalse(JSONObject(File(root, "book_progress.json").readText()).has(key("new")))
            panel(hasText("重新读取来源目录") and hasClickAction()).performClick()
            review()
        }
        assertFalse(folder("new").exists())
        panel(hasTestTag("position_apply")).performClick()
        panel(hasTestTag("position_saved")).assertTextContains("第二章 靠岸", substring = true)
        val round = listOf("history", "preview", "preview", "apply")
        assertEquals(if (revision == "removed") round + round else round, writes.map { it.first })
        assertTrue(targetWire.isNotEmpty())
        writes.forEach { (operation, body) ->
            assertEquals(targetWire, body.getJSONObject("work").toString())
            if (operation != "history") {
                assertEquals(key("old"), body.getJSONObject("previous").getString("key"))
                assertFalse(body.getJSONObject("previous").has("catalog"))
            }
        }
        assertFalse(folder("new").exists())
        assertEquals(original, stored("old").toString())
        assertEquals(47, stored("new").getInt("pct"))
        assertEquals(url("new") + "berth", stored("new").getString("chapter_url"))
        fixture.put("revision", revision)
        click("返回目录")
        click("返回作品")
        click("下载到书库")
        ui.waitUntil(15_000) { tasks.size == 2 }
        finishTask(tasks.last())
        val progress = get(bookPath(key("new"), "/progress"))
        wait(hasTestTag("novel_search_back")).performClick()
        ui.openCachedNovel(title)
        if (revision == "removed") {
            assertTrue(progress.getBoolean("needs_selection"))
            assertEquals(0, progress.getInt("idx"))
            ui.novelInfoNode(hasText(progress.getString("note"))).assertIsDisplayed()
            ui.novelInfoNode(hasText("查看目录")).performClick()
            wait(hasText("第一章 出航", substring = true)).assertExists()
        } else {
            assertEquals(4, progress.getInt("idx"))
            assertEquals(47, progress.getInt("pct"))
            assertEquals(url("new") + "berth", progress.getString("chapter_url"))
            ui.novelInfoNode(hasTestTag("novel_detail_read")).assertTextContains("第 4 章", substring = true).performClick()
            val paragraphs = ui.onAllNodesWithText("new · 第二章 靠岸 · 沿岸潮位观测记录", substring = true)
            ui.waitUntil("新版目标章正文进入视口", 20_000) {
                paragraphs.fetchSemanticsNodes().indices.any { paragraphs[it].isDisplayed() }
            }
            val image = inst.uiAutomation.takeScreenshot()
            try {
                val path = File(ctx.getExternalFilesDir(null), "novel-migration-021").apply { mkdirs() }
                File(path, "${ctx.resources.configuration.screenWidthDp}dp-新版正文.png").outputStream().use {
                    check(image.compress(Bitmap.CompressFormat.PNG, 100, it))
                }
            } finally { image.recycle() }
        }
        assertTrue(folder("old").isDirectory && folder("new").isDirectory)
        assertEquals(files, oldFiles())
        assertEquals(original, stored("old").toString())
    }

    @Test fun lateOldCatalogAndReorderedDownloadOpenTheChosenNewText() = move("reordered")
    @Test fun removedChapterRequiresSelectionAfterDownload() = move("removed")
}
