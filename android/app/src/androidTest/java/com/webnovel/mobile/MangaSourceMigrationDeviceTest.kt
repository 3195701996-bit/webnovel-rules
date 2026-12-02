package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.Color
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID
import kotlin.math.abs

/** Online source migration, native first download and local playback on an isolated emulator. */
class MangaSourceMigrationDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val context get() = inst.targetContext
    private val root get() = OfflineStore.runtimeDir(context)
    private val gateway by lazy { EngineGateway(context) }
    private lateinit var ep: EngineEndpoint
    private val key = "estuary-" + UUID.randomUUID().toString().take(8)
    private val old = "baozi"
    private val target = "mangadex"
    private lateinit var survey: PyObject
    private val targetFolder get() = File(root, "manga/downloads/$target/$key")
    private val oldTitle = "河口航记 · 旧版 $key"
    private val newTitle = "河口航记 · 新版 $key"
    private val pageColor = Color.rgb(221, 57, 153)

    private fun post(path: String, body: JSONObject) = runBlocking { gateway.httpPost(ep.port, path, body.toString()).parsed() }
    private fun base(source: String) = JSONObject().put("source", source).put("comic_id", key)
        .put("title", if (source == old) oldTitle else newTitle)
    private fun read(source: String, id: String, name: String, idx: Int, page: Int) {
        post("/api/manga/history", base(source).put("chapter_id", id).put("chapter_label", name).put("idx", idx).put("pos", "$name P$page"))
    }
    private fun stored(source: String) = JSONObject(File(root, "manga/_history.json").readText()).getJSONObject("$source:$key")
    private fun readSet(row: JSONObject): Set<String> = row.getJSONArray("read_chapter_ids").let { ids ->
        (0 until ids.length()).map { ids.getString(it) }.toSet()
    }
    private fun fav() = File(root, "manga/_favorites.json").readText()
    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 30_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun panel(m: SemanticsMatcher): SemanticsNodeInteraction {
        val list = wait(hasTestTag("migration_list"))
        ui.waitUntil(m.description, 15_000) { runCatching { list.performScrollToNode(m) }.isSuccess }
        return ui.onNode(m and hasAnyAncestor(hasTestTag("migration_list")))
    }

    @Before fun setup() {
        check(context.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        MangaFavoriteStartupCheck.claim(ep.instanceId)
        val py = Python.getInstance()
        val module = py.getModule("types").callAttr("ModuleType", "estuary_source_021")
        val code = inst.context.assets.open("manga_source_migration/harbour.py").bufferedReader().use { it.readText() }
        py.getModule("builtins").callAttr("exec", code, module.get("__dict__"))
        survey = module.callAttr("Survey", key, newTitle, oldTitle)
        read(old, "a", "第1话 海堤", 0, 2)
        read(old, "x", "海域附图", 8, 1)
        read(old, "v", "第3卷", 1, 2)
        read(old, "s", "第3话 番外", 4, 2)
        read(old, "night", "3: 番外 夜测", 5, 2)
        read(old, "c", "第03話 潮位", 2, 3)
        read(target, "n5", "5: 返航", 4, 1)
        post("/api/manga/favorites", base(old))
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        wait(hasText("最近阅读")).performClick()
        wait(hasText(newTitle)).performClick()
        ui.openMangaDetailTools()
        val entry = wait(hasText("从其他来源迁入阅读记录") and hasClickAction())
        entry.performScrollTo().performClick()
        panel(hasText(oldTitle, substring = true) and hasClickAction()).performClick()
    }

    @After fun cleanup() {
        ui.activityRule.scenario.close()
        if (::ep.isInitialized) {
            gateway.close()
            for (source in listOf(old, target)) ReadingPages(context).close(ActivityBook("manga", key, source))
            if (::survey.isInitialized) survey.callAttr("close")
            for (name in listOf("_history.json", "_favorites.json")) {
                val f = File(root, "manga/$name")
                if (f.isFile) {
                    val json = JSONObject(f.readText())
                    json.remove("$old:$key")
                    json.remove("$target:$key")
                    f.writeText(json.toString())
                }
            }
        }
    }

    private fun click(label: String) {
        val action = hasText(label) and hasClickAction()
        if (label == "返回详情") wait(action).performClick() else panel(action).performClick()
    }
    private fun chooseRead(id: String, caption: String) {
        panel(hasTestTag("migration_row:id:$id")).performClick()
        panel(hasText(caption, substring = true) and hasClickAction()).performClick()
        panel(hasText("迁入这条已读记录") and hasClickAction()).performClick()
        click("选好这一话")
    }
    private fun shot(label: String, verifyPage: Boolean = false) {
        ui.waitForIdle()
        val dir = File(context.getExternalFilesDir(null), "manga-migration-021").apply { mkdirs() }
        fun capture(): Boolean {
            val bitmap = inst.uiAutomation.takeScreenshot()
            try {
                if (verifyPage) {
                    var count = 0
                    for (y in 0 until bitmap.height step 32) for (x in 0 until bitmap.width step 32) {
                        val c = bitmap.getPixel(x, y)
                        if (abs(Color.red(c) - Color.red(pageColor)) < 5 && abs(Color.green(c) - Color.green(pageColor)) < 5 &&
                            abs(Color.blue(c) - Color.blue(pageColor)) < 5) count++
                    }
                    if (count < 15) return false
                }
                File(dir, "${context.resources.configuration.screenWidthDp}dp-$label.png").outputStream().use {
                    check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it))
                }
                return true
            } finally { bitmap.recycle() }
        }
        ui.waitUntil("rendered $label", 15_000) { capture() }
    }

    @Test fun subsetAndIndependentCursorOpenTheActualThirdPage() {
        val original = stored(old).toString()
        val originalFiles = survey.callAttr("old_digest").toString()
        val favorites = fav()
        assertEquals(setOf("a", "v", "s", "night", "x", "c"), readSet(stored(old)))
        assertEquals(setOf("n5"), readSet(stored(target)))
        panel(hasTestTag("migration_row:id:x")).assertIsNotEnabled()
        panel(hasTestTag("migration_row:id:s")).assertIsNotEnabled()
        chooseRead("v", "第3卷")
        chooseRead("night", "3: 番外 夜测")
        chooseRead("a", "1: 海堤")
        panel(hasTestTag("migration_row:id:c")).performClick()
        panel(hasText("3: 河口 · Vol.1", substring = true) and hasClickAction()).performClick()
        panel(hasText("迁入原页码") and hasClickAction()).assertIsNotEnabled()
        panel(hasText("3: 河口 · Vol.2", substring = true) and hasClickAction()).performClick()
        panel(hasText("迁入原页码") and hasClickAction()).performClick()
        click("选好这一话")
        click("核对所选记录（4）")
        panel(hasText("海堤 →", substring = true)).assertExists()
        panel(hasText("潮位 →", substring = true)).assertExists()
        panel(hasText("确认迁入") and hasClickAction()).assertIsDisplayed()
        shot("核对")
        assertEquals(setOf("n5"), readSet(stored(target)))
        val button = panel(hasText("确认迁入") and hasClickAction()).fetchSemanticsNode()
        val coordinates = button.layoutInfo.coordinates
        val center = coordinates.localToScreen(androidx.compose.ui.geometry.Offset(coordinates.size.width / 2f, coordinates.size.height / 2f))
        Shell.run("input tap ${center.x.toInt()} ${center.y.toInt()}")
        panel(hasText("续读位置已更新。", substring = true))
        val merged = stored(target)
        assertEquals(setOf("n1", "n5", "vol", "side"), readSet(merged))
        assertEquals("n3", merged.getString("chapter_id"))
        assertTrue(merged.getString("pos").endsWith(" P3"))
        assertTrue(merged.getBoolean("position_claimed"))
        assertEquals(original, stored(old).toString())
        assertEquals(favorites, fav())
        assertFalse(File(root, "manga/downloads/$target/$key").exists())
        click("返回详情")
        wait(hasTestTag("detail_pane_title") and hasText("更多操作"))
        pressDetailBack()
        download("other3")
        survey.callAttr("verify_download", "other3")
        returnToCachedCopy()
        wait(hasTestTag("manga_read_primary")).assertIsNotEnabled()
        wait(hasTestTag("manga_resume_note")).assertTextContains("已确认的续读话不在当前目录", substring = true)
        assertEquals(merged.toString(), stored(target).toString())
        shot("同名话尚未补齐")
        wait(hasText("查看完整目录") and hasClickAction()).performScrollTo().performClick()
        download("n3")
        survey.callAttr("verify_download", "other3,n3")
        assertEquals(merged.toString(), stored(target).toString())
        survey.put("offline", true)
        returnToCachedCopy()
        wait(hasTestTag("manga_read_primary")).performScrollTo().assertTextContains("3: 河口", substring = true).performClick()
        wait(hasContentDescription("第 3 页")).assertIsDisplayed()
        shot("第3话第3页", verifyPage = true)
        ui.waitUntil(15_000) { !stored(target).optBoolean("position_claimed") }
        assertEquals(setOf("n1", "n3", "n5", "vol", "side"), readSet(stored(target)))
        assertEquals(original, stored(old).toString())
        assertEquals(JSONObject(favorites).getJSONObject("$old:$key").toString(),
            JSONObject(fav()).getJSONObject("$old:$key").toString())
        assertEquals(originalFiles, survey.callAttr("old_digest").toString())
        assertEquals("[]", survey.get("network_after_disconnect").toString())
    }

    private fun download(id: String) {
        wait(hasText("下载") and hasClickAction()).performScrollTo().performClick()
        fun find(m: SemanticsMatcher): SemanticsNodeInteraction {
            val list = wait(hasTestTag("manga_detail_list"))
            list.performScrollToNode(m)
            return ui.onNode(m and hasAnyAncestor(hasTestTag("manga_detail_list")))
        }
        find(hasTestTag("detail_chapter:$id")).performClick()
        find(hasTestTag("download_selected")).assertTextContains("1 话", substring = true).performClick()
        val path = "/api/manga/download/status?source=$target&cid=$key"
        var status = JSONObject()
        ui.waitUntil("下载任务结束：$id", 60_000) {
            status = runBlocking { gateway.httpText(ep.port, path).parsed() }
            status.optString("status") == "error" || status.optString("status") == "done" && File(targetFolder, id).listFiles().orEmpty().size >= 3
        }
        assertEquals(status.toString(), "done", status.optString("status"))
    }

    private fun returnToCachedCopy() {
        // Leave the download pane, full detail and any earlier detail on the native back stack.
        for (depth in 0 until 6) {
            if (ui.onAllNodes(hasTestTag("shelf_cached_list")).fetchSemanticsNodes().isNotEmpty() ||
                ui.onAllNodes(hasText("书架") and hasClickAction()).fetchSemanticsNodes().isNotEmpty()) break
            pressDetailBack()
            ui.waitForIdle()
        }
        ui.openCachedShelf()
        val book = hasTestTag("manga_cached:$target:$key")
        ui.waitUntil("本地书架列出下载的版本", 30_000) {
            runCatching { ui.onNodeWithTag("shelf_cached_list").performScrollToNode(book) }.isSuccess
        }
        ui.onNode(book).performClick()
    }

    @Test fun changedTargetDiscardsStaleReviewAndKeepsNewPosition() {
        chooseRead("a", "1: 海堤")
        click("核对所选记录（1）")
        read(target, "n2", "2", 1, 2)
        val newer = stored(target).toString()
        click("确认迁入")
        panel(hasText("请重新核对。", substring = true))
        assertEquals(newer, stored(target).toString())
        panel(hasText("重新读取") and hasClickAction()).performClick()
        panel(hasText("核对所选记录（0）")).assertIsNotEnabled()
        chooseRead("a", "1: 海堤")
        click("核对所选记录（1）")
        click("确认迁入")
        panel(hasText("已保留目标续读位置。", substring = true))
        assertEquals(setOf("n1", "n2", "n5"), readSet(stored(target)))
        assertEquals("n2", stored(target).getString("chapter_id"))
        assertTrue(stored(target).getString("pos").endsWith(" P2"))
    }
}
