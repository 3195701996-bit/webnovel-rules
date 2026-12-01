package com.webnovel.mobile

import android.os.SystemClock
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID

class NovelDetailLayoutUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val instrumentation get() = InstrumentationRegistry.getInstrumentation()

    @Test fun narrowPhone() = checkWindow("840x1760", 420, 320)
    @Test fun narrowPhoneWithLargeText() = checkWindow("840x1760", 420, 320, fontScale = 2f)
    @Test fun wideTablet() = checkWindow("2240x1440", 320, 1120)

    private fun checkWindow(size: String, density: Int, widthDp: Int, fontScale: Float = 1f) {
        assumeTrue(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val oldSize = Shell.run("wm size").substringAfter("Override size:", "reset").trim()
        val oldDensity = Shell.run("wm density").substringAfter("Override density:", "reset").trim()
        val oldScale = Shell.run("settings get system font_scale").trim()
        val context = instrumentation.targetContext
        val book = SelfTestBook("detail_" + UUID.randomUUID())
        val engine = EngineGateway(context)
        try {
            Shell.run("wm size $size")
            Shell.run("wm density $density")
            Shell.run("settings put system font_scale $fontScale")
            ui.waitUntil("Requested window configuration", 15_000) {
                val config = context.resources.configuration
                config.screenWidthDp == widthDp && config.fontScale == fontScale
            }
            val title = if (fontScale > 1f) "海岸潮汐观测手记：北岸灯塔与三十年潮位实录" else "海岸潮汐观测手记"
            val intro = "沿岸观测站记录月升、潮汐与候鸟迁徙。".repeat(8)
            book.create()
            val directory = File(OfflineStore.runtimeDir(context), "books/${book.bookKey}")
            val file = File(directory, "_state.json")
            val state = JSONObject(file.readText())
            state.getJSONObject("book").put("name", title).put("intro", intro).put("author", "沿岸记录组")
            val chapters = JSONArray()
            for (index in 1..40) {
                val url = "local://${book.bookKey}/$index"
                chapters.put(JSONObject().put("name", "观测记录 $index").put("url", url))
                if (index % 2 == 0) File(directory, OfflineStore.cacheKeyOf(url) + ".cache").writeText(body(index))
            }
            file.writeText(state.put("chapters", chapters).put("completed", JSONArray()).put("failed", JSONObject()).toString())
            val endpoint = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
            ui.activityRule.scenario.recreate()
            ui.openCachedNovel(title)

            val read = node(hasTestTag("novel_detail_read"))
            val more = node(hasTestTag("novel_tools_toggle"))
            val toc = node(hasText("查看目录") and hasClickAction())
            node(hasText(title)).assertIsDisplayed()
            node(hasText(intro)).assertIsDisplayed()
            val window = ui.onRoot().getUnclippedBoundsInRoot()
            for (button in listOf(read, more, toc)) {
                val rect = button.assertIsDisplayed().getUnclippedBoundsInRoot()
                assertTrue("Off-screen action $rect in $window", rect.left >= window.left && rect.top >= window.top &&
                    rect.right <= window.right && rect.bottom <= window.bottom)
                assertTrue("Small tap target $rect", (rect.bottom - rect.top).value >= 48)
            }
            if (widthDp == 1120) {
                val info = node(hasTestTag("novel_detail_info")).getUnclippedBoundsInRoot()
                assertTrue(info.right <= catalog().getUnclippedBoundsInRoot().left)
                node(hasText("观测记录 2")).assertIsDisplayed()
            } else ui.onNodeWithTag("novel_detail_info").assertDoesNotExist()
            ui.onNodeWithText("从书架删除").assertDoesNotExist()
            if (fontScale > 1f) {
                click("展开作品资料")
                ui.novelInfoNode(hasText("收起作品资料")).performClick()
            }
            more.performTouchInput { click(center) }
            node(hasText("更多工具 · $title")).assertIsDisplayed()
            ui.novelTool(hasText("从书架删除")).performClick()
            node(hasText("从书架删除？")).assertIsDisplayed()
            click("取消")
            ui.onNodeWithText("检查更新").assertDoesNotExist()
            back()
            node(hasTestTag("novel_detail_read")).performTouchInput { click(center) }
            readOnScreen(body(2))
            back()
            node(hasText("继续阅读 第 2 章")).assertIsDisplayed()
            click("查看目录")
            catalog().performScrollToNode(hasText("观测记录 38"))
            click("观测记录 38")
            readOnScreen(body(38))
            back()
            catalog().performScrollToNode(hasText("定位在读"))
            node(hasTestTag("novel_chapter_query")).performTextReplacement("6")
            click("定位在读")
            node(hasText("观测记录 38") and hasText("在读")).assertIsDisplayed()
            catalog().performScrollToNode(hasText("查看完整目录"))
            click("查看完整目录")
            catalog().performScrollToNode(hasText("完整目录 40 章"))
            catalog().performScrollToNode(hasText("观测记录 1"))
            node(hasText("观测记录 1") and hasText("未下载")).assertIsDisplayed()
            back()
            catalog().performScrollToNode(hasText("本地目录 · 20 章"))
            val progress = runBlocking { engine.httpText(endpoint.port, bookPath(book.bookKey, "/progress")) }
            assertEquals("local://${book.bookKey}/38", JSONObject(progress.body).getString("chapter_url"))
        } finally {
            try {
                ui.activityRule.scenario.close()
                engine.close()
                book.cleanupFixtureOnly()
            } finally {
                Shell.run("wm size $oldSize")
                Shell.run("wm density $oldDensity")
                if (oldScale == "null") Shell.run("settings delete system font_scale")
                else Shell.run("settings put system font_scale $oldScale")
            }
        }
    }

    private fun body(index: Int) = "第 $index 次沿岸观测的实盘正文。"
    private fun catalog() = node(hasTestTag("book_detail_list"))
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun click(label: String) = node(hasText(label) and hasClickAction()).performClick()
    private fun node(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 20_000) {
            ui.onAllNodes(matcher).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onAllNodes(matcher).onFirst()
    }

    private fun readOnScreen(text: String) {
        fun visible(node: AccessibilityNodeInfo?): Boolean {
            if (node == null) return false
            if (node.isVisibleToUser && node.text?.toString() == text) return true
            return (0 until node.childCount).any { visible(node.getChild(it)) }
        }
        val deadline = SystemClock.elapsedRealtime() + 20_000
        while (!visible(instrumentation.uiAutomation.rootInActiveWindow)) {
            assertTrue("Reader did not display $text", SystemClock.elapsedRealtime() < deadline)
            ui.mainClock.advanceTimeBy(80)
            instrumentation.waitForIdleSync()
            SystemClock.sleep(60)
        }
    }
}
