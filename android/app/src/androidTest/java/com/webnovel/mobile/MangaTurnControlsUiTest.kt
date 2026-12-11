package com.webnovel.mobile

import android.content.Context
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.view.KeyEvent
import androidx.activity.compose.setContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import java.io.File
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*

class MangaTurnControlsUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private lateinit var comic: SelfTestComic
    private lateinit var previous: ReaderPrefs
    private var images: ImageLoader? = null
    private lateinit var hand: MangaToolbarHand
    private lateinit var saved: Map<String, *>
    private val store get() = ui.activity.getSharedPreferences("manga_turn_controls", Context.MODE_PRIVATE)
    private val pager get() = ui.onNodeWithTag("manga_pager")
    private fun waitFor(m: SemanticsMatcher) = ui.waitUntil(20_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
    private fun page(n: Int) = ui.waitUntil(12_000) { ui.onNodeWithContentDescription("第 $n 页").isDisplayed() }
    private fun click(s: String) {
        val button = hasText(s) and hasClickAction()
        waitFor(button)
        val node = ui.onNode(button)
        if (!node.isDisplayed()) node.performScrollTo()
        node.performClick()
    }
    private fun key(code: Int) = InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(code)
    private fun shelfEntry() {
        ui.openCachedShelf()
        val tag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
        waitFor(hasTestTag(tag))
        ui.onNodeWithTag(tag).performClick()
        waitFor(hasTestTag("manga_read_primary"))
        ui.onNodeWithTag("manga_read_primary").performClick()
        waitFor(hasTestTag("manga_pager"))
    }
    private fun showControls() {
        waitFor(hasTestTag("manga_pager"))
        if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) {
            pager.performTouchInput { click(center) }
        }
        waitFor(hasTestTag("reader_progress_label"))
    }
    private fun hideControls() {
        if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isNotEmpty())
            pager.performTouchInput { click(center) }
        ui.waitUntil { ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty() }
    }
    private fun settings() { showControls(); ui.openMangaReaderTools(); click("翻页与快捷键") }
    private fun bind(slot: MangaShortcut) {
        ui.onNodeWithTag("bind_${slot.name}").performScrollTo().performClick()
        waitFor(hasText("为「${slot.label}」绑定按键"))
    }
    @Before fun open() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        saved = store.all.toMap()
        store.edit().clear().commit()
        previous = ReaderPrefs.load(ui.activity)
        ReaderPrefs.save(ui.activity, previous.copy(horizontalPaging = true, wideSpreads = false))
        MangaHandPreferences(ui.activity).apply { this@MangaTurnControlsUiTest.hand = this.hand; choose(MangaToolbarHand.Default) }
        comic = SelfTestComic().also { it.create() }
        ui.activityRule.scenario.recreate()
        shelfEntry()
        page(1)
    }
    @After fun restore() {
        if (!::previous.isInitialized) return
        ui.activityRule.scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED }
        ReaderPrefs.save(ui.activity, previous)
        MangaHandPreferences(ui.activity).choose(hand)
        store.edit().apply {
            clear()
            saved.forEach { (key, value) ->
                when (value) {
                    is String -> putString(key, value)
                    is Int -> putInt(key, value)
                }
            }
        }.commit()
        ui.activityRule.scenario.close()
        images?.shutdown()
        if (::comic.isInitialized) comic.cleanup()
    }

    @Test fun edgeActionsSwipeOnlyRotationAndReopen() {
        pager.performTouchInput { click(Offset(width * .9f, centerY)) }
        page(2)
        settings()
        click("仅滑动")
        click("完成")
        hideControls()
        key(KeyEvent.KEYCODE_BACK)
        waitFor(hasTestTag("manga_read_primary"))
        ui.onNodeWithTag("manga_read_primary").performClick()
        page(2)
        repeat(5) {
            pager.performTouchInput { click(Offset(width * .08f, centerY)) }
            page(2)
        }
        pager.performTouchInput { swipeRight() }
        page(1)
        repeat(5) {
            pager.performTouchInput { click(Offset(width * .92f, centerY)) }
            page(1)
        }
        ui.activityRule.scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE }
        ui.waitUntil(10_000) { ui.activity.resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE }
        settings()
        ui.onNodeWithText("仅滑动").assertIsSelected()
        click("自定义热区")
        click("10%")
        // Each set of radio buttons is scoped to its own physical edge.
        ui.onAllNodes(hasText("下一页") and hasClickAction()).onFirst().performScrollTo().performClick()
        ui.onAllNodes(hasText("无动作") and hasClickAction()).onLast().performScrollTo().performClick()
        click("完成")
        hideControls()
        pager.performTouchInput { click(Offset(width * .15f, centerY)) }
        page(1)
        pager.performTouchInput { click(Offset(width * .05f, centerY)) }
        page(2)
        key(KeyEvent.KEYCODE_BACK)
        waitFor(hasTestTag("manga_read_primary"))
        key(KeyEvent.KEYCODE_PAGE_DOWN)
        pager.assertDoesNotExist()
        ui.onNodeWithTag("manga_read_primary").performClick()
        page(2)
        settings()
        ui.onNodeWithText("10%").assertIsSelected()
        click("恢复默认")
        waitFor(hasText("已恢复默认热区与快捷键"))
        click("完成")
        hideControls()
        pager.performTouchInput { click(Offset(width * .15f, centerY)) }
        page(1)
    }

    @Test fun keyboardGamepadConflictsAndFocusedNote() {
        settings()
        bind(MangaShortcut.Next)
        key(KeyEvent.KEYCODE_J)
        waitFor(hasText("下一页 · J") and hasClickAction())
        bind(MangaShortcut.Previous)
        key(KeyEvent.KEYCODE_J)
        waitFor(hasText("J 已用于「下一页」，请先解绑或换键。"))
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_X)
        waitFor(hasText("上一页 · 手柄 X") and hasClickAction())
        click("完成")
        hideControls()
        key(KeyEvent.KEYCODE_J)
        page(2)
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_X, repeats = 2)
        page(1)
        val history = File(ui.activity.filesDir, "runtime/manga/_history.json")
        ui.waitUntil("手柄翻回第 1 页并保存", 12_000) {
            runCatching {
                JSONObject(history.readText()).getJSONObject("${comic.sourceKey}:${comic.comicIdValue}")
                    .getString("pos").endsWith(" P1")
            }.getOrDefault(false)
        }
        showControls()
        ui.onNodeWithTag("reader_progress_label").assertTextContains("1/2页", substring = true)
        click("目录")
        waitFor(hasTestTag("manga_toc"))
        key(KeyEvent.KEYCODE_J)
        click("页书签")
        click("收藏第 1 页")
        click("备注")
        ui.onNode(hasSetTextAction()).performClick()
        key(KeyEvent.KEYCODE_J)
        ui.onNode(hasSetTextAction()).assertTextContains("j", substring = true)
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_X)
        click("保存备注")
        waitFor(hasText("j"))
        click("关闭")
        waitFor(hasTestTag("manga_toc"))
        click("关闭")
        page(1)
        hideControls()
        key(KeyEvent.KEYCODE_J)
        page(2)
        settings()
        click("恢复默认")
        click("完成")
        hideControls()
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_X)
        ui.onNodeWithTag("reader_progress_label").assertDoesNotExist()
        page(2)
        key(KeyEvent.KEYCODE_PAGE_UP)
        page(1)
    }

    @Test fun diskReaderUsesTheSameBindingsAndKeepsTheCatalogModal() {
        settings()
        bind(MangaShortcut.Next)
        key(KeyEvent.KEYCODE_J)
        click("完成")
        MangaHandPreferences(ui.activity).choose(MangaToolbarHand.Left)
        ui.activityRule.scenario.onActivity { activity ->
            val loader = ImageLoader.Builder(activity).build().also { images = it }
            activity.setContent { OfflineMangaReaderScreen(comic.sourceKey, comic.comicIdValue, loader, onBack = {}) }
        }
        val pages = hasTestTag("offline_manga_pages")
        waitFor(pages)
        fun offset() = ui.onNode(pages).fetchSemanticsNode().config[SemanticsProperties.VerticalScrollAxisRange].value()
        ui.waitUntil(10_000) { ui.onNode(pages).fetchSemanticsNode().config[SemanticsProperties.VerticalScrollAxisRange].maxValue() > 0 }
        val start = offset()
        key(KeyEvent.KEYCODE_J)
        ui.waitUntil(10_000) { offset() > start }
        ui.tapReaderCenterAndShowControls()
        click("目录")
        waitFor(hasText("本地目录"))
        val before = offset()
        key(KeyEvent.KEYCODE_J)
        assertEquals(before, offset(), 0f)
        click("关闭")
        ui.openMangaReaderTools()
        click("翻页与快捷键")
        ui.onNodeWithTag("bind_Next").assertTextContains("下一页 · J")
    }
}
