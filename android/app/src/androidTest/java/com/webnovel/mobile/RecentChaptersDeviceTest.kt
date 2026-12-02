package com.webnovel.mobile

import android.graphics.Bitmap
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File

class RecentChaptersDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    private fun waitFor(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 30_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun click(text: String) = waitFor(hasText(text) and hasClickAction()).performClick()

    @Test fun limitedReviewKeepsCachedTextAndBookmarkAcrossRetries() {
        val inst = InstrumentationRegistry.getInstrumentation()
        val ctx = inst.targetContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val root = OfflineStore.runtimeDir(ctx)
        val py = Python.getInstance()
        val module = py.getModule("types").callAttr("ModuleType", "recent_harbor")
        val code = inst.context.assets.open("recent_chapters/harbor.py").bufferedReader().use { it.readText() }
        py.getModule("builtins").callAttr("exec", code, module.get("__dict__"))
        val book = module.callAttr("Harbor", File(root, "books").absolutePath)
        val key = book.get("key").toString()
        val quote = book.get("quote").toString()
        fun cache(n: Int) = File(book.callAttr("cache", n).toString())
        val old40 = cache(40).readBytes()
        val old41 = cache(41).readBytes()
        val store = File(root, "novel_bookmarks.json")
        val previous = store.takeIf { it.isFile }?.readBytes()
        fun readMark() {
            click("书签/查找")
            waitFor(hasText("1 枚书签"))
            click("从这里阅读")
            val paragraph = waitFor(hasText(quote + "在退潮时露出。")).fetchSemanticsNode()
                .config[SemanticsProperties.Text].single()
            val span = paragraph.spanStyles.single()
            assertEquals(quote, paragraph.text.substring(span.start, span.end))
        }
        fun runReview(revised: Int, added: Int, unavailable: Int) {
            click("开始复查")
            waitFor(hasText("本次新发现修订 ${revised} 章，新增 ${added} 章。暂时无法核对 ${unavailable} 章。"))
        }
        try {
            ui.activityRule.scenario.recreate()
            ui.openCachedNovel(book.get("title").toString())
            ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
            click("书签/查找")
            waitFor(hasText("本书还没有书签"))
            ui.onNode(hasSetTextAction()).performTextInput(quote)
            click("查找")
            waitFor(hasTestTag("save_loc_1_0")).performClick()
            waitFor(hasText("已保存书签", substring = true))
            click("关闭")
            ui.onNodeWithContentDescription("返回").performClick()
            waitFor(hasTestTag("book_detail_list")).performScrollToNode(hasText("查看完整目录"))
            click("查看完整目录")
            ui.novelTool(hasText("复查最近章节") and hasClickAction()).performClick()
            waitFor(hasText("3章")).assertIsSelected()
            assertEquals("", book.callAttr("visits").toString())
            runReview(1, 1, 1)
            waitFor(hasText("本地：港口水尺为四十格。", substring = true))
            waitFor(hasText("书源：港口水尺为四十六格。", substring = true))
            val screenshot = inst.uiAutomation.takeScreenshot()
            try {
                File(ctx.getExternalFilesDir(null), "recent-chapters.png").outputStream().use {
                    check(screenshot.compress(Bitmap.CompressFormat.PNG, 100, it))
                }
            } finally { screenshot.recycle() }
            runReview(0, 0, 1)
            waitFor(hasText("第40章 港口记录 · 已见修订"))
            book.callAttr("recover")
            runReview(0, 0, 0)
            assertEquals(List(3) { "/,/39.html,/40.html,/41.html" }.joinToString(","), book.callAttr("visits").toString())
            assertArrayEquals(old40, cache(40).readBytes())
            assertArrayEquals(old41, cache(41).readBytes())
            assertFalse(cache(42).exists())
            click("关闭")
            ui.closeNovelTools()
            ui.onNodeWithTag("book_detail_list").performScrollToNode(hasText("第41章 港口记录"))
            click("第41章 港口记录")
            waitFor(hasText("记录员将水位写入本地旧册第41页。"))
            readMark()
            ui.onNodeWithContentDescription("返回").performClick()
            assertTrue(runBlocking { gateway.httpPost(ep.port, bookPath(key, "/chapter/40")) }.ok)
            ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
            readMark()
            waitFor(hasText("校订说明已补录。"))
            assertArrayEquals(old41, cache(41).readBytes())
        } finally {
            ui.activityRule.scenario.close()
            ReadingPages(ctx).close(ActivityBook("novel", key))
            book.callAttr("close")
            if (previous == null) store.delete() else store.writeBytes(previous)
        }
    }
}
