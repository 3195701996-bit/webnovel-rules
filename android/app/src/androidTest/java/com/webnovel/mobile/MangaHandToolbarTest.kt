package com.webnovel.mobile

import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.view.KeyEvent
import androidx.activity.compose.setContent
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import coil.ImageLoader
import java.io.File
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class MangaHandToolbarTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private lateinit var comic: SelfTestComic
    private lateinit var readerPrefs: ReaderPrefs
    private lateinit var savedHand: MangaToolbarHand
    private var savedCompact = false
    private var loader: ImageLoader? = null
    private val dock get() = ui.onNodeWithTag("manga_hand_toolbar")

    @Before fun prepare() {
        assertEquals("1", Shell.run("getprop ro.kernel.qemu").trim())
        val prefs = MangaHandPreferences(ui.activity)
        savedHand = prefs.hand
        savedCompact = prefs.compact
        prefs.choose(MangaToolbarHand.Default)
        prefs.resize(false)
        readerPrefs = ReaderPrefs.load(ui.activity)
        ReaderPrefs.save(ui.activity, readerPrefs.copy(horizontalPaging = true, wideSpreads = false))
        comic = SelfTestComic()
        comic.create()
        ui.activityRule.scenario.recreate()
    }

    @After fun restore() {
        if (!::comic.isInitialized) return
        MangaHandPreferences(ui.activity).apply { choose(savedHand); resize(savedCompact) }
        ReaderPrefs.save(ui.activity, readerPrefs)
        comic.cleanup()
        loader?.shutdown()
    }

    private fun await(matcher: SemanticsMatcher) = ui.waitUntil(30_000) {
        ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty()
    }

    private fun enterReader() {
        ui.openCachedShelf()
        val shelf = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
        await(hasTestTag(shelf))
        ui.onNodeWithTag(shelf).performClick()
        await(hasText("开始阅读"))
        ui.onNodeWithText("开始阅读").performClick()
        await(hasTestTag("manga_pager"))
    }

    private fun choose(hand: String, size: String) {
        ui.onNodeWithText(hand).performScrollTo().performClick().assertIsSelected()
        ui.onNodeWithText(size).performScrollTo().performClick().assertIsSelected()
        ui.onNodeWithText("完成").performClick()
    }

    private fun checkDock(left: Boolean, compact: Boolean) {
        val box = dock.fetchSemanticsNode().boundsInRoot
        val root = ui.onRoot().fetchSemanticsNode().boundsInRoot
        assertEquals(with(ui.density) { (if (compact) 224.dp else 304.dp).toPx() }, box.width, 1f)
        if (left) assertTrue(box.center.x < root.center.x) else assertTrue(box.center.x > root.center.x)
        assertTrue(box.top > root.center.y)
        listOf("目录", "上一页", "下一页", "工具").forEach {
            val button = ui.onNode(hasText(it) or hasContentDescription(it)).assertIsDisplayed().fetchSemanticsNode().boundsInRoot
            assertTrue(with(ui.density) { button.width >= 48.dp.toPx() - 1 && button.height >= 48.dp.toPx() - 1 })
        }
    }

    @Test fun leftAndRightSeekReopenAndRestoreDefault() {
        enterReader()
        ui.tapReaderCenterAndShowControls()
        ui.openMangaReaderTools()
        choose("左手", "展开")
        checkDock(left = true, compact = false)
        ui.onNodeWithText("上一页").assertIsNotEnabled()
        ui.onNodeWithText("下一页").performClick()
        await(hasText("2/2页"))
        ui.onNodeWithText("下一页").assertIsNotEnabled()
        ui.onNodeWithTag("reader_progress_slider").performSemanticsAction(SemanticsActions.SetProgress) { it(0f) }
        await(hasText("1/2页"))
        ui.openMangaReaderTools()
        choose("右手", "紧凑")
        checkDock(left = false, compact = true)
        ui.onNodeWithText("下一页").performClick()
        ui.onNodeWithText("目录").performClick()
        await(hasText("页书签"))
        ui.onNodeWithText("关闭").performClick()
        dock.assertDoesNotExist()
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        await(hasText("继续阅读", substring = true))
        ui.onNodeWithText("继续阅读", substring = true).performClick()
        await(hasTestTag("manga_pager"))
        dock.assertDoesNotExist()
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_A)
        await(hasText("2/2页"))
        checkDock(left = false, compact = true)
        await(hasText("目录") and isFocused())
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_A)
        await(hasText("页书签"))
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_B)
        await(hasTestTag("manga_pager"))
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_A)
        await(hasText("工具"))
        ui.openMangaReaderTools()
        ui.onNodeWithText("默认").performClick()
        ui.onNodeWithText("完成").performClick()
        dock.assertDoesNotExist()
        ui.onNodeWithText("目录").assertIsDisplayed()
        await(hasText("更多") and isFocused())
        ui.onNodeWithTag("reader_progress_label").assertTextContains("2/2页", substring = true)
        assertEquals(readerPrefs.copy(horizontalPaging = true, wideSpreads = false), ReaderPrefs.load(ui.activity))
    }

    @Test fun shortLandscapeKeepsViewportAndScrollableToolsAccessible() {
        MangaHandPreferences(ui.activity).choose(MangaToolbarHand.Right)
        enterReader()
        ui.activityRule.scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE }
        ui.waitUntil(20_000) { ui.activity.resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE }
        await(hasTestTag("manga_pager"))
        ui.onNodeWithTag("manga_pager").performTouchInput { click(center.copy(x = width / 4f)) }
        dock.assertDoesNotExist()
        ui.tapReaderCenterAndShowControls()
        ui.waitUntil(10_000) { ui.onAllNodesWithTag("manga_hand_toolbar").fetchSemanticsNodes().isEmpty() }
        val reveal = SemanticsMatcher("显示阅读工具的读屏操作") { node ->
            node.config.getOrElse(SemanticsActions.CustomActions) { emptyList() }.any { it.label == "显示阅读工具" }
        }
        await(reveal)
        val actions = ui.onNode(reveal).fetchSemanticsNode().config[SemanticsActions.CustomActions]
        ui.runOnIdle { assertTrue(actions.single { it.label == "显示阅读工具" }.action()) }
        checkDock(left = false, compact = false)
        val viewport = ui.onNodeWithTag("manga_pager").fetchSemanticsNode().boundsInRoot
        assertTrue(viewport.height >= with(ui.density) { 96.dp.toPx() })
        ui.openMangaReaderTools()
        ui.onNodeWithTag("manga_image_settings").performScrollTo().assertIsDisplayed().performClick()
        ui.onNodeWithText("漫画图像设置").assertIsDisplayed()
        ui.onNode(hasText("完成") and hasAnyAncestor(hasAnyDescendant(hasText("漫画图像设置")))).performClick()
        ui.openMangaReaderTools()
        choose("左手", "紧凑")
        checkDock(left = true, compact = true)
        ui.activityRule.scenario.recreate()
        await(hasTestTag("manga_pager"))
        dock.assertDoesNotExist()
        ui.tapReaderCenterAndShowControls()
        checkDock(left = true, compact = true)
    }

    @Test fun diskReaderSharesHandAndListsOnlyDownloadedChapters() {
        MangaHandPreferences(ui.activity).apply { choose(MangaToolbarHand.Left); resize(true) }
        val history = File(ui.activity.filesDir, "runtime/manga/_history.json")
        fun entry() = if (history.exists()) JSONObject(history.readText())
            .optJSONObject("${comic.sourceKey}:${comic.comicIdValue}")?.toString() else null
        val before = entry()
        ui.activityRule.scenario.onActivity { activity ->
            val images = ImageLoader.Builder(activity).build()
            loader = images
            activity.setContent { OfflineMangaReaderScreen(comic.sourceKey, comic.comicIdValue, images) {} }
        }
        await(hasTestTag("offline_manga_pages"))
        ui.tapReaderCenterAndShowControls()
        checkDock(left = true, compact = true)
        ui.onNodeWithText("下一页").performClick()
        await(hasText("2/2页"))
        ui.onNodeWithText("目录").performClick()
        ui.onNodeWithText("本地目录").assertIsDisplayed()
        ui.onNodeWithText(SelfTestComic.CH3_NAME).assertDoesNotExist()
        ui.onNodeWithTag("offline_manga_toc:${SelfTestComic.CH2_ID}").performClick()
        ui.tapReaderCenterAndShowControls()
        await(hasText("1/1页"))
        ui.onNodeWithText("下一页").assertIsNotEnabled()
        ui.onNodeWithTag("reader_progress_slider").assertDoesNotExist()
        ui.openMangaReaderTools()
        ui.onNodeWithText("默认").performClick()
        ui.onNodeWithText("完成").performClick()
        ui.openMangaReaderTools()
        ui.onNodeWithTag("offline_manga_next_unread").performScrollTo().assertIsDisplayed()
        assertEquals(before, entry())
    }
}
