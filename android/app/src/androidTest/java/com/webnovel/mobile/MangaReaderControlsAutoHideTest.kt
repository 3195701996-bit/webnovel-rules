package com.webnovel.mobile

import android.content.pm.ActivityInfo
import android.content.res.Configuration
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.ComposeTimeoutException
import androidx.compose.ui.test.isRoot
import androidx.compose.ui.test.printToString
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isEnabled
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.performKeyInput
import androidx.compose.ui.test.click
import androidx.compose.ui.test.swipeUp
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.pressKey
import androidx.compose.ui.input.key.Key
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.LargeTest
import java.io.File
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertFalse
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Verifies reader-only controls start hidden, use the small center target, and idle-hide again. */
@RunWith(AndroidJUnit4::class)
@LargeTest
@OptIn(ExperimentalTestApi::class)
class MangaReaderControlsAutoHideTest {
    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()

    private lateinit var comic: SelfTestComic

    private fun nodes(tag: String) = rule.onAllNodesWithTag(tag).fetchSemanticsNodes().size

    private fun waitFor(timeoutMs: Long = 30_000, condition: () -> Boolean) {
        try { rule.waitUntil(timeoutMs, condition) }
        catch (error: ComposeTimeoutException) {
            throw AssertionError(rule.onNode(isRoot()).printToString(), error)
        }
    }

    private fun rotateTo(requested: Int, expected: Int) {
        rule.activityRule.scenario.onActivity { it.requestedOrientation = requested }
        waitFor(timeoutMs = 20_000) {
            var orientation = Configuration.ORIENTATION_UNDEFINED
            rule.activityRule.scenario.onActivity {
                orientation = it.resources.configuration.orientation
            }
            orientation == expected
        }
    }

    @Before
    fun setUp() {
        val qemu = ProcessBuilder("getprop", "ro.kernel.qemu").start()
            .inputStream.bufferedReader().use { it.readText().trim() }
        assertTrue("合成阅读测试只能运行于专用模拟器", qemu == "1")
        comic = SelfTestComic()
        comic.create()
        rule.activityRule.scenario.recreate()
    }

    @After
    fun tearDown() {
        if (!::comic.isInitialized) return
        comic.cleanup()
        assertFalse("自检漫画目录未清理干净", comic.exists())
        assertTrue("自检书库条目未清理", comic.libraryEntryCount() == 0)
        assertTrue("自检历史条目未清理", comic.historyEntryCount() == 0)
    }

    @Test
    fun sparseLocalPagesKeepOriginalPageAfterGapIsFilled() {
        ReaderPrefs.save(rule.activity, ReaderPrefs.load(rule.activity).copy(horizontalPaging = true, wideSpreads = false))
        val root = File(rule.activity.filesDir, "runtime/manga")
        val directory = File(root, "downloads/${comic.sourceKey}/${comic.comicIdValue}/${SelfTestComic.CH1_ID}")
        val middle = File(directory, "0001.jpg")
        val third = File(directory, "0002.jpg")
        assertTrue(middle.renameTo(third))
        assertTrue(File(directory.parentFile, "${SelfTestComic.CH2_ID}/0000.jpg").delete())
        val shelf = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
        rule.openCachedShelf()
        waitFor { nodes(shelf) > 0 }
        rule.onNodeWithTag(shelf).performClick()
        waitFor { rule.onAllNodesWithText("开始阅读").fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithText("开始阅读").performClick()
        waitFor { nodes("manga_pager") > 0 }
        rule.onNodeWithTag("manga_pager").performKeyInput { pressKey(Key.DirectionRight) }
        fun recordedPage() = runCatching {
            JSONObject(File(root, "_history.json").readText()).getJSONObject("${comic.sourceKey}:${comic.comicIdValue}")
                .getString("pos").substringAfterLast(" P").toInt()
        }.getOrNull()
        waitFor { recordedPage() == 3 }
        rule.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        val resume = "继续阅读"
        waitFor { rule.onAllNodesWithText(resume, substring = true).fetchSemanticsNodes().isNotEmpty() }
        File(directory, "0000.jpg").copyTo(middle)
        rule.onNodeWithText(resume, substring = true).performClick()
        waitFor { nodes("manga_pager") > 0 }
        rule.onNodeWithTag("manga_pager").performTouchInput { click() }
        waitFor { rule.onAllNodesWithText("3/3页", substring = true).fetchSemanticsNodes().isNotEmpty() }
        assertEquals(3, recordedPage())
    }

    @Test
    fun continuousReaderCenterTapSurvivesScrollableChild() {
        ReaderPrefs.save(rule.activity, ReaderPrefs.load(rule.activity).copy(horizontalPaging = false))
        rule.openCachedShelf()
        val shelfTag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
        waitFor { nodes(shelfTag) > 0 }
        rule.onNodeWithTag(shelfTag).performClick()
        waitFor { rule.onAllNodesWithText("开始阅读").fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithText("开始阅读").performClick()
        waitFor { nodes("manga_pages") > 0 }
        assertEquals(0, nodes("reader_progress_label"))
        rule.onNodeWithTag("manga_pages").performTouchInput {
            click(androidx.compose.ui.geometry.Offset(width * 0.25f, height * 0.5f))
        }
        assertEquals(0, nodes("reader_progress_label"))
        rule.onNodeWithTag("manga_pages").performTouchInput { longClick(durationMillis = 800) }
        // Observe beyond the single-tap delay; an immediate assertion would miss
        // the erroneous deferred callback after releasing a long press.
        android.os.SystemClock.sleep(600)
        assertEquals("长按松手不能被识别为中央单击", 0, nodes("reader_progress_label"))
        rule.onNodeWithTag("manga_pages").performTouchInput { click() }
        waitFor(timeoutMs = 10_000) { nodes("reader_progress_label") > 0 }
        assertTrue(nodes("reader_progress_slider") > 0)
        waitFor(timeoutMs = 10_000) { nodes("reader_progress_label") == 0 }
        rule.onNodeWithTag("manga_pages").performTouchInput { swipeUp() }
        assertEquals("滚动不能唤出阅读栏", 0, nodes("reader_progress_label"))
        rule.onNodeWithTag("manga_pages").performTouchInput { click() }
        waitFor(timeoutMs = 10_000) { nodes("reader_progress_label") > 0 }
        rule.onNodeWithTag("reader_progress_slider").performTouchInput {
            click(androidx.compose.ui.geometry.Offset(width * 0.96f, height / 2f))
        }
        waitFor(timeoutMs = 10_000) {
            rule.onAllNodesWithText("2/2页", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
    }

    @Test
    fun pageMarkCanBeRestoredAndOpenTheSameImageAfterFillingAGap() {
        val ctx = rule.activity.applicationContext
        val prefs = ReaderPrefs.load(ctx)
        val root = File(ctx.filesDir, "runtime/manga")
        val store = File(root, "_bookmarks.json")
        val previous = if (store.isFile) store.readBytes() else null
        val archive = File.createTempFile("page-marks", ".zip", ctx.cacheDir)
        val work = "${comic.sourceKey}:${comic.comicIdValue}"
        fun clickText(text: String, partial: Boolean = false) {
            waitFor { rule.onAllNodesWithText(text, substring = partial).fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithText(text, substring = partial).performClick()
        }
        fun openMarks() {
            rule.tapReaderCenterAndShowControls()
            clickText("目录")
            clickText("页书签")
        }
        fun actualPage() = runCatching {
            JSONObject(File(root, "_history.json").readText()).getJSONObject(work)
                .getString("pos").substringAfterLast(" P").toInt()
        }.getOrNull()
        try {
            ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = true, wideSpreads = false))
            val directory = File(root, "downloads/${comic.sourceKey}/${comic.comicIdValue}/${SelfTestComic.CH1_ID}")
            val middle = File(directory, "0001.jpg")
            assertTrue(middle.renameTo(File(directory, "0002.jpg")))
            assertTrue(File(directory.parentFile, "${SelfTestComic.CH2_ID}/0000.jpg").delete())
            rule.openCachedShelf()
            waitFor { nodes("manga_cached:$work") > 0 }
            rule.onNodeWithTag("manga_cached:$work").performClick()
            clickText("开始阅读")
            waitFor { nodes("manga_pager") > 0 }
            rule.onNodeWithTag("manga_pager").performKeyInput { pressKey(Key.DirectionRight) }
            waitFor { actualPage() == 3 }
            openMarks()
            clickText("收藏第 3 页")
            clickText("备注")
            rule.onNodeWithText("书签备注").performTextInput("原第三页")
            clickText("保存备注")
            waitFor { rule.onAllNodesWithText("备注已保存").fetchSemanticsNodes().isNotEmpty() }
            assertEquals(3, actualPage())
            val expected = store.readBytes()
            kotlinx.coroutines.runBlocking {
                Backup.create(ctx, android.net.Uri.fromFile(archive), appVersion = "page-mark-test")
                assertTrue(store.delete())
                Backup.restore(ctx, android.net.Uri.fromFile(archive))
            }
            org.junit.Assert.assertArrayEquals(expected, store.readBytes())
            clickText("关闭")
            clickText("关闭")
            rule.onNodeWithTag("manga_pager").performKeyInput { pressKey(Key.DirectionLeft) }
            waitFor { actualPage() == 1 }
            rule.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
            waitFor { rule.onAllNodesWithText("继续阅读", substring = true).fetchSemanticsNodes().isNotEmpty() }
            File(directory, "0000.jpg").copyTo(middle)
            clickText("继续阅读", partial = true)
            waitFor { nodes("manga_pager") > 0 }
            openMarks()
            waitFor { rule.onAllNodesWithText("原第三页").fetchSemanticsNodes().isNotEmpty() }
            assertEquals(1, actualPage())
            clickText("从这里阅读")
            waitFor { actualPage() == 3 }
            rule.tapReaderCenterAndShowControls()
            waitFor { rule.onAllNodesWithText("3/3页", substring = true).fetchSemanticsNodes().isNotEmpty() }
        } finally {
            archive.delete()
            if (previous == null) store.delete() else store.writeBytes(previous)
            ReaderPrefs.save(ctx, prefs)
        }
    }

    @Test
    fun eitherImageCanBeMarkedInRightToLeftSpread() {
        val ctx = rule.activity.applicationContext
        val prefs = ReaderPrefs.load(ctx)
        val root = File(ctx.filesDir, "runtime/manga")
        val store = File(root, "_bookmarks.json")
        val previous = store.takeIf { it.exists() }?.readBytes()
        val key = "${comic.sourceKey}:${comic.comicIdValue}"
        val direction = ReaderPrefs.bookDirection(ctx, comic.sourceKey, comic.comicIdValue)
        fun has(value: String) = rule.onAllNodesWithText(value).fetchSemanticsNodes().isNotEmpty()
        fun clickText(value: String) {
            val action = hasText(value) and isEnabled()
            try {
                waitFor { rule.onAllNodes(action).fetchSemanticsNodes().isNotEmpty() }
            } catch (timeout: ComposeTimeoutException) {
                val roots = rule.onAllNodes(isRoot(), useUnmergedTree = true)
                val tree = (0 until roots.fetchSemanticsNodes().size).joinToString("\n") {
                    roots[it].printToString(maxDepth = 12)
                }
                throw AssertionError("未找到可操作的「$value」，当时的阅读器与弹窗：\n$tree", timeout)
            }
            rule.onNode(action).performClick()
        }
        try {
            ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = true, wideSpreads = true))
            ReaderPrefs.setBookDirection(ctx, comic.sourceKey, comic.comicIdValue, "rtl")
            val directory = File(root, "downloads/${comic.sourceKey}/${comic.comicIdValue}/${SelfTestComic.CH1_ID}")
            assertTrue(File(directory, "0001.jpg").renameTo(File(directory, "0002.jpg")))
            assertTrue(File(directory.parentFile, "${SelfTestComic.CH2_ID}/0000.jpg").delete())
            rule.openCachedShelf()
            val tag = "manga_cached:$key"
            waitFor { nodes(tag) > 0 }
            rule.onNodeWithTag(tag).performClick()
            clickText("开始阅读")
            waitFor { nodes("manga_pager") > 0 }
            rotateTo(ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE, Configuration.ORIENTATION_LANDSCAPE)
            waitFor { nodes("manga_pager") > 0 }
            rule.tapReaderCenterAndShowControls()
            clickText("目录")
            clickText("页书签")
            waitFor { has("收藏第 1 页") && has("收藏第 3 页") }
            clickText("收藏第 3 页")
            waitFor { has("已保存第 3 页") }
            val entry = JSONObject(store.readText()).getJSONObject(key)
            assertEquals(1, entry.length())
            assertEquals(3, entry.getJSONObject(entry.keys().next()).getInt("page"))
            val pos = JSONObject(File(root, "_history.json").readText()).getJSONObject(key).getString("pos")
            assertTrue(pos.endsWith(" P1"))
            clickText("移除")
            clickText("确认移除")
            waitFor { has("书签已移除") }
            assertFalse(JSONObject(store.readText()).has(key))
        } finally {
            ReaderPrefs.setBookDirection(ctx, comic.sourceKey, comic.comicIdValue, direction)
            ReaderPrefs.save(ctx, prefs)
            if (previous == null) store.delete() else store.writeBytes(previous)
            rotateTo(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT, Configuration.ORIENTATION_PORTRAIT)
        }
    }

    @Test
    fun spreadRotationAndDirectionKeepTheSelectedPhysicalPage() {
        val prefs = ReaderPrefs.load(rule.activity)
        try {
            ReaderPrefs.save(rule.activity, prefs.copy(horizontalPaging = true, wideSpreads = true))
            rotateTo(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT, Configuration.ORIENTATION_PORTRAIT)
            rule.openCachedShelf()
            val tag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
            waitFor { nodes(tag) > 0 }
            rule.onNodeWithTag(tag).performClick()
            waitFor { rule.onAllNodesWithText("开始阅读").fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithText("开始阅读").performClick()
            waitFor { nodes("manga_pager") > 0 }
            rotateTo(ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE, Configuration.ORIENTATION_LANDSCAPE)
            waitFor {
                rule.activity.hasWindowFocus() && nodes("manga_pager") > 0 &&
                    rule.onNodeWithTag("manga_pager").fetchSemanticsNode().boundsInRoot.let { it.width > it.height }
            }
            rule.tapReaderCenterAndShowControls()
            rule.openMangaReaderTools()
            rule.onNodeWithText("本书页序 · 左开").performScrollTo().performClick()
            rule.onNodeWithText("从右向左").performClick()
            assertEquals("rtl", ReaderPrefs.bookDirection(rule.activity, comic.sourceKey, comic.comicIdValue))
            rule.onNodeWithText("完成").performClick()
            rule.waitUntil(5000) { rule.activity.hasWindowFocus() }
            rule.mainClock.advanceTimeBy(250)
            rule.onNodeWithTag("reader_progress_slider").performTouchInput {
                click(androidx.compose.ui.geometry.Offset(width * 0.96f, height / 2f))
            }
            waitFor { rule.onAllNodesWithText("2/2页", substring = true).fetchSemanticsNodes().isNotEmpty() }
            rotateTo(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT, Configuration.ORIENTATION_PORTRAIT)
            waitFor {
                rule.activity.hasWindowFocus() && nodes("manga_pager") > 0 &&
                    rule.onNodeWithTag("manga_pager").fetchSemanticsNode().boundsInRoot.let { it.height > it.width }
            }
            rule.tapReaderCenterAndShowControls()
            waitFor { rule.onAllNodesWithText("2/2页", substring = true).fetchSemanticsNodes().isNotEmpty() }
            rule.openMangaReaderTools()
            assertTrue(rule.onAllNodesWithText("本书页序 · 右开").fetchSemanticsNodes().isNotEmpty())
            rule.onNodeWithText("完成").performClick()
            rule.waitUntil(5000) { rule.activity.hasWindowFocus() }
            rule.mainClock.advanceTimeBy(250)
            rule.onNodeWithTag("manga_pager").performTouchInput { click() }
            waitFor { nodes("reader_progress_label") == 0 }
            // In right-to-left reading, the right edge returns to the preceding physical page.
            rule.onNodeWithTag("manga_pager").performTouchInput {
                click(androidx.compose.ui.geometry.Offset(width * 0.92f, height / 2f))
            }
            rule.tapReaderCenterAndShowControls()
            waitFor { rule.onAllNodesWithText("1/2页", substring = true).fetchSemanticsNodes().isNotEmpty() }
        } finally {
            ReaderPrefs.setBookDirection(rule.activity, comic.sourceKey, comic.comicIdValue, "auto")
            ReaderPrefs.save(rule.activity, prefs)
        }
    }

    @Test
    fun readerControlsStartHiddenRevealAtCenterAndHideAfterIdle() {
        ReaderPrefs.save(rule.activity, ReaderPrefs.load(rule.activity).copy(horizontalPaging = true))
        rule.openCachedShelf()
        val shelfTag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
        waitFor { nodes(shelfTag) > 0 }
        rule.onNodeWithTag(shelfTag).performClick()
        waitFor { rule.onAllNodesWithText("开始阅读").fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithText("开始阅读").performClick()

        val pageTag = if (runCatching { nodes("manga_pages") > 0 }.getOrDefault(false)) {
            "manga_pages"
        } else "manga_pager"
        waitFor { nodes(pageTag) > 0 }
        assertEquals(0, nodes("reader_progress_label"))

        // Ordinary page-area taps outside the deliberately small center hotspot must not reveal bars.
        rule.onNodeWithTag(pageTag).performTouchInput {
            click(androidx.compose.ui.geometry.Offset(width * 0.25f, height * 0.5f))
        }
        assertEquals(0, nodes("reader_progress_label"))

        rule.onNodeWithTag(pageTag).performTouchInput {
            click(androidx.compose.ui.geometry.Offset(width / 2f, height / 2f))
        }
        waitFor(timeoutMs = 10_000) { nodes("reader_progress_label") > 0 }
        waitFor(timeoutMs = 10_000) { nodes("reader_progress_label") == 0 }

        // The timeout is reader-scoped; reopening remains possible with the same small center tap.
        rule.onNodeWithTag(pageTag).performTouchInput { click() }
        waitFor(timeoutMs = 10_000) { nodes("reader_progress_label") > 0 }

        assertTrue("两页本地章节应显示可调节进度滑杆", nodes("reader_progress_slider") > 0)
        rule.onNodeWithTag("reader_progress_slider").performTouchInput {
            click(androidx.compose.ui.geometry.Offset(width * 0.96f, height / 2f))
        }
        waitFor(timeoutMs = 10_000) {
            rule.onAllNodesWithText("2/2页", substring = true).fetchSemanticsNodes().isNotEmpty()
        }

        waitFor { rule.onNodeWithContentDescription("第 2 页").isDisplayed() }
        // Hardware direction keys use the same page ordering as touch in paged mode.
        rule.focusMangaReaderCanvas(pageTag)
        androidx.test.platform.app.InstrumentationRegistry.getInstrumentation()
            .sendKeyDownUpSync(android.view.KeyEvent.KEYCODE_DPAD_LEFT)
        waitFor(timeoutMs = 10_000) {
            rule.onAllNodesWithText("1/2页", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        waitFor { rule.onNodeWithContentDescription("第 1 页").isDisplayed() }
        rule.focusMangaReaderCanvas(pageTag)
        androidx.test.platform.app.InstrumentationRegistry.getInstrumentation()
            .sendKeyDownUpSync(android.view.KeyEvent.KEYCODE_DPAD_RIGHT)
        waitFor(timeoutMs = 10_000) {
            rule.onAllNodesWithText("2/2页", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        waitFor { rule.onNodeWithContentDescription("第 2 页").isDisplayed() }

        // Force real configuration changes in both directions. This recreates MainActivity
        // on the API35 AVD and must preserve the reader route and current page.
        rotateTo(ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE,
            Configuration.ORIENTATION_LANDSCAPE)
        waitFor(timeoutMs = 30_000) {
            nodes("manga_pages") > 0 || nodes("manga_pager") > 0
        }
        assertEquals("重建后阅读控件仍应默认隐藏", 0, nodes("reader_progress_label"))
        rule.tapReaderCenterAndShowControls()
        waitFor(timeoutMs = 15_000) {
            rule.onAllNodesWithText("2/2页", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        rotateTo(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT,
            Configuration.ORIENTATION_PORTRAIT)
        waitFor(timeoutMs = 30_000) {
            nodes("manga_pages") > 0 || nodes("manga_pager") > 0
        }
        assertEquals("返回竖屏后阅读控件仍应默认隐藏", 0, nodes("reader_progress_label"))
        rule.tapReaderCenterAndShowControls()
        waitFor(timeoutMs = 15_000) {
            rule.onAllNodesWithText("2/2页", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
    }
}
