package com.webnovel.mobile

import android.content.ClipData
import android.content.ClipboardManager
import android.graphics.Bitmap
import android.util.Base64
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID

/** Real preview and existing queues through the downloads tab. Only the upstream publications are fixtures. */
class DownloadLinksEngineDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val root get() = OfflineStore.runtimeDir(ctx)
    private val engine by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private val run = "links-" + UUID.randomUUID().toString().take(8)
    private val book = "河岸档案-$run"
    private fun uid(edition: String) = "$edition-$run"
    private fun url(edition: String) = "https://$edition.example/$run/"
    private fun key(edition: String) = searchNovelKey(uid(edition), url(edition))
    private lateinit var novel: PyObject
    private lateinit var manga: PyObject
    private fun get(path: String) = runBlocking { engine.httpText(ep.port, path).parsed() }
    private fun taskRows(): List<JSONObject> {
        val all = get("/api/tasks").getJSONArray("tasks")
        return (0 until all.length()).map { all.getJSONObject(it) }.filter { it.optString("book_key") in setOf(key("old"), key("new"), run) }
    }
    private fun asset(path: String) = inst.context.assets.open(path).use { it.readBytes() }
    private fun module(path: String): PyObject {
        val py = Python.getInstance()
        val mod = py.getModule("types").callAttr("ModuleType", "download_links_fixture")
        py.getModule("builtins").callAttr("exec", asset(path).toString(Charsets.UTF_8), mod.get("__dict__"))
        return mod
    }
    private fun find(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 20_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun panel(m: SemanticsMatcher): SemanticsNodeInteraction {
        val list = find(hasTestTag("download_links_list"))
        ui.waitUntil(m.description, 15_000) { runCatching { list.performScrollToNode(m) }.isSuccess }
        return ui.onNode(m and hasAnyAncestor(hasTestTag("download_links_list")))
    }
    private fun tap(s: String) {
        val action = hasText(s) and hasClickAction()
        if (s.startsWith("确认加入队列")) find(action).assertIsDisplayed().performClick() else panel(action).performClick()
    }

    @Before fun setup() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
        novel = module("novel_source_migration/harbour.py").callAttr("Harbour", run, book)
        // Put books under the rules’ directory roots, and publish a second enabled rule
        // on the old host so the real resolver must ask which edition to queue.
        for (edition in listOf("old", "new")) {
            val path = File(root, "sources/" + uid(edition) + ".json")
            val rule = JSONObject(path.readText()).put("bookSourceUrl", "https://$edition.example")
            path.writeText(rule.toString())
            if (edition == "old") File(root, "sources/alias-$run.json").writeText(
                rule.put("uid", "alias-$run").put("bookSourceName", "档案备用源").toString())
        }
        val pages = JSONObject()
        for (name in listOf("soundings", "benchmark", "handover", "nightwatch")) {
            pages.put(name, Base64.encodeToString(asset("favorite_auto_download/$name.png"), Base64.NO_WRAP))
        }
        manga = module("favorite_auto_download/estuary_fixture.py").callAttr("EstuarySource", run, pages.toString())
        for (edition in listOf("old", "new")) {
            val body = JSONObject().put("source_uid", uid(edition)).put("book_url", url(edition))
            runBlocking { engine.httpPost(ep.port, "/api/search-toc", body.toString()).parsed() }
        }
    }

    @After fun cleanup() {
        ui.activityRule.scenario.close()
        try {
            if (::manga.isInitialized) {
                manga.callAttr("join_worker")
                for (path in listOf(mangaPath("baozi", run, "/downloads"), "/api/manga/library/baozi/$run", "/api/manga/favorites/baozi/$run")) {
                    runBlocking { engine.httpDelete(ep.port, path) }
                }
            }
            if (::ep.isInitialized) for (task in taskRows()) {
                runBlocking { engine.httpDelete(ep.port, "/api/tasks/" + task.getString("id")) }
            }
        } finally {
            if (::manga.isInitialized) { manga.callAttr("remove_test_files"); manga.callAttr("close") }
            if (::novel.isInitialized) {
                novel.callAttr("close")
                File(root, "sources/alias-$run.json").delete()
                for (edition in listOf("old", "new")) File(root, "books/" + key(edition)).deleteRecursively()
            }
            engine.close()
        }
    }

    @Test fun pastedNovelAndMangaReachTheRealQueueAndWriteTheSelectedContent() {
        find(hasText("下载") and hasClickAction()).performClick()
        find(hasTestTag("downloads_list")).performScrollToNode(hasText("粘贴作品链接"))
        find(hasText("粘贴作品链接") and hasClickAction()).performClick()
        val same = "/novel_detail?source_uid=" + uid("old") + "&book_url=" + android.net.Uri.encode(url("old"))
        val clip = listOf(url("old"), manga.get("detail_url").toString(), url("new"), same, "无效行").joinToString("\n")
        ui.runOnUiThread { ctx.getSystemService(ClipboardManager::class.java).setPrimaryClip(ClipData.newPlainText("合成作品", clip)) }
        tap("从剪贴板粘贴")
        tap("预览链接")
        panel(hasTestTag("download_link_0")).assertHasNoClickAction()
        panel(hasText(uid("old"), substring = true) and hasClickAction() and hasAnyAncestor(hasTestTag("download_link_card_0"))).performClick()
        panel(hasTestTag("download_link_0")).assertIsOff().performClick()
        panel(hasTestTag("download_link_1")).assertIsOff().performClick()
        panel(hasTestTag("download_link_2")).assertIsOff()
        panel(hasTestTag("download_link_3")).assertHasNoClickAction().assertTextContains("同一版本", substring = true)
        panel(hasTestTag("download_link_4")).assertHasNoClickAction()
        assertTrue(taskRows().isEmpty())
        tap("确认加入队列（2）")
        panel(hasText("已确认 2 项，失败 0 项，共选择 2 项")).assertIsDisplayed()
        val bitmap = inst.uiAutomation.takeScreenshot()
        try {
            val dir = File(ctx.getExternalFilesDir(null), "download-links-076").apply { mkdirs() }
            File(dir, "${ctx.resources.configuration.screenWidthDp}dp-结果.png").outputStream().use {
                check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { bitmap.recycle() }
        find(hasText("返回下载页") and hasClickAction()).performClick()
        ui.waitUntil("两部作品写入本地书库", 60_000) {
            val rows = taskRows()
            assertFalse(rows.toString(), rows.any { it.optString("status") in listOf("stopped", "error") })
            rows.size == 2 && rows.all { it.optString("status") == "done" }
        }
        assertEquals(setOf(key("old"), run), taskRows().map { it.getString("book_key") }.toSet())
        val text = get(bookPath(key("old"), "/chapter/3"))
        assertTrue(text.toString().contains("old · 第二章 靠岸 · 沿岸潮位观测记录"))
        val page = get(mangaPath("baozi", run, "/chapter/10/urls?catalog=local&prefetch=0"))
        assertTrue(page.getJSONArray("images").getJSONObject(0).getBoolean("local"))
        assertFalse(File(root, "books/" + key("new")).exists())
    }
}
