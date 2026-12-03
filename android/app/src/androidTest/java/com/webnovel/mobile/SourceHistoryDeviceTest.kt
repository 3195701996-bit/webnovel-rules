package com.webnovel.mobile

import android.graphics.Bitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File

class SourceHistoryDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    private fun node(text: String, prefix: Boolean = false): SemanticsNodeInteraction {
        val matcher = hasText(text, substring = prefix)
        ui.waitUntil(text, 30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(matcher).onFirst()
    }

    private fun withPublisher(test: (PyObject, EngineGateway, EngineEndpoint) -> Unit) {
        val inst = InstrumentationRegistry.getInstrumentation()
        val ctx = inst.targetContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val root = OfflineStore.runtimeDir(ctx)
        val py = Python.getInstance()
        val module = py.getModule("types").callAttr("ModuleType", "source_history_publisher")
        val code = inst.context.assets.open("recent_chapters/harbor.py").bufferedReader().use { it.readText() }
        py.getModule("builtins").callAttr("exec", code, module.get("__dict__"))
        val book = module.callAttr("RevisingHarbor", File(root, "books").absolutePath)
        try {
            test(book, gateway, ep)
        } finally {
            ui.activityRule.scenario.close()
            ReadingPages(ctx).close(ActivityBook("novel", book.get("key").toString()))
            book.callAttr("close")
            gateway.close()
        }
    }

    @Test fun completeCatalogCanFetchTheSelectedChapter() = withPublisher { book, gateway, ep ->
        val key = book.get("key").toString()
        assertTrue(runBlocking { gateway.httpPost(ep.port, bookPath(key, "/chapter/40")) }.ok)
        book.callAttr("publish", "B")
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(book.get("title").toString())
        ui.onNodeWithTag("book_detail_list").performScrollToNode(hasText("查看完整目录"))
        node("查看完整目录").performClick()
        ui.novelTool(hasText("来源修订") and hasClickAction()).performClick()
        node("选中版 · #1", true)
        node("联网重新获取本章").performScrollTo().performClick()
        node("已重新获取本章")
        node("+乙版：校准蓝色标尺。", true)
        assertEquals("/40.html,/40.html", book.callAttr("visits").toString())
        assertTrue(File(book.callAttr("cache",40).toString()).readText().endsWith("乙版：校准蓝色标尺。"))
    }

    @Test fun offlineABDiffAndExplicitRestorePreserveOtherChaptersProgressAndOriginalNote() = withPublisher { book, gateway, ep ->
        val inst = InstrumentationRegistry.getInstrumentation()
        val ctx = inst.targetContext
        val key = book.get("key").toString()
        val url = book.get("url").toString() + "40.html"
        fun cache(i: Int) = File(book.callAttr("cache", i).toString())
        fun get(path: String) = runBlocking { JSONObject(gateway.httpText(ep.port, bookPath(key, path)).body) }
        fun post(path: String, body: JSONObject = JSONObject()) =
            runBlocking { gateway.httpPost(ep.port, bookPath(key, path), body.toString()) }
        fun capture(name: String) {
            val screenshot = inst.uiAutomation.takeScreenshot()
            try {
                File(ctx.getExternalFilesDir(null), name).outputStream().use {
                    check(screenshot.compress(Bitmap.CompressFormat.PNG, 100, it))
                }
            } finally { screenshot.recycle() }
        }
        val originals = (1..41).associateWith { cache(it).readBytes() }
        var mark = JSONObject()
        for (release in listOf("A", "B", "C", "C")) {
            book.callAttr("publish", release)
            assertTrue(post("/chapter/40").ok)
            if (release == "B") {
                val body = JSONObject().put("url", url).put("chapter_revision", get("/chapter/40").getString("revision"))
                    .put("start", JSONObject().put("paragraph", 0).put("offset", 3))
                    .put("end", JSONObject().put("paragraph", 0).put("offset", 5))
                    .put("quote", "校准").put("note", "蓝色标尺").put("color", "blue")
                mark = JSONObject(post("/annotations", body).body).getJSONObject("item")
                assertTrue(post("/progress", JSONObject().put("idx",40).put("chapter_url",url).put("pct",37)).ok)
            }
        }
        book.callAttr("disconnect")
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(book.get("title").toString())
        ui.novelTool(hasText("来源修订") and hasClickAction()).performClick()
        node("选中版 · #1", true)
        node("对照版 · #3", true).performScrollTo().performClick()
        ui.onNodeWithTag("history_choice_2").assertExists().performClick()
        node("对照版 · #2", true)
        node("+乙版：校准蓝色标尺。", true).assertExists()
        node("-甲版：潮位三格。", true).assertExists()
        node("批注出自 #2 · 需核对原文 · 校准").assertExists()
        node("+乙版：校准蓝色标尺。", true).performScrollTo()
        capture("source-history.png")
        node("阅读选中版全文").performScrollTo().performClick()
        node("第40章 港口记录\n\n甲版：潮位三格。")
        node("返回版本差异").performScrollTo().performClick()
        node("固定选中版").performScrollTo().performClick()
        node("取消固定选中版")
        node("恢复选中版…").performScrollTo().performClick()
        node("取消").performClick()
        assertTrue(cache(40).readText().contains("丙版"))
        node("恢复选中版…").performScrollTo().performClick()
        node("确认恢复本章").performClick()
        node("已恢复选中版本")
        assertEquals("甲版：潮位三格。", get("/chapter/40").getString("content").substringAfterLast("\n"))
        originals.forEach { (i, raw) -> assertArrayEquals("chapter $i", raw, cache(i).readBytes()) }
        assertEquals(37, get("/progress").getInt("pct"))
        val stored = get("/annotations").getJSONArray("items").getJSONObject(0)
        assertEquals(mark.getString("chapter_revision"), stored.getString("chapter_revision"))
        assertEquals("蓝色标尺", stored.getString("note"))
        assertEquals(409, post("/annotations/${mark.getString("id")}/resolve").code)
        node("本书保留与占用").performScrollTo().performClick()
        node("预览保留设置").performScrollTo().performClick()
        node("将移除 0 个旧版", true)
        capture("retention.png")
        node("关闭").performClick()
        ui.closeNovelTools()
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        node("甲版：潮位三格。")
        assertEquals("/40.html,/40.html,/40.html,/40.html", book.callAttr("visits").toString())
    }
}
