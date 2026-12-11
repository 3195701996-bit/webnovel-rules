package com.webnovel.mobile

import android.view.KeyEvent
import android.content.Context
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.StateRestorationTester
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.lifecycle.Lifecycle
import androidx.test.ext.junit.runners.AndroidJUnit4
import coil.ImageLoader
import java.io.File
import java.util.Locale
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Exercises the production reader, gesture recognizers, local catalog and history on an isolated AVD. */
@RunWith(AndroidJUnit4::class)
@OptIn(ExperimentalTestApi::class)
class MangaHandsFreeUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val id = "survey-${UUID.randomUUID()}"
    private val source = "mangadex"
    private lateinit var ctx: Context
    private lateinit var original: ReaderPrefs
    private lateinit var rates: Map<String, *>
    private lateinit var engine: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var loader: ImageLoader
    private lateinit var restore: StateRestorationTester
    private val readerOpen = mutableStateOf(true)
    private var pageTag = "manga_pager"

    @Before fun setup() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1") { "仅用于隔离 AVD" }
        ctx = ui.activity.applicationContext
        original = ReaderPrefs.load(ctx)
        rates = ctx.getSharedPreferences("manga_hands_free", Context.MODE_PRIVATE).all
        engine = EngineGateway(ctx)
        val ready = runBlocking { engine.connect() }
        check(ready is EngineState.Ready) { "本机引擎启动失败" }
        ep = ready.endpoint
        loader = engineImageLoader(ctx, ep)
        val directory = File(ctx.filesDir, "runtime/manga/downloads/$source/$id")
        check(directory.mkdirs())
        val chapters = JSONArray()
        for ((name, count) in listOf("港池测深" to 5, "潮位校核" to 1)) {
            val chapter = "survey-${chapters.length()}"
            chapters.put(JSONObject().put("id", chapter).put("name", name).put("download_page_count", count))
            val folder = File(directory, chapter)
            check(folder.mkdir())
            repeat(count) { index ->
                val sheet = Bitmap.createBitmap(240, 960, Bitmap.Config.ARGB_8888)
                val canvas = Canvas(sheet)
                canvas.drawColor(Color.WHITE)
                val pen = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.BLACK; textSize = 18f }
                for (line in 1..22) {
                    val y = line * 40f
                    canvas.drawLine(8f, y, 228f, y - index * 3, pen)
                    canvas.drawText("Depth ${index + line} m", 16f, y - 5, pen)
                }
                File(folder, String.format(Locale.ROOT, "%04d.jpg", index)).outputStream().use {
                    check(sheet.compress(Bitmap.CompressFormat.JPEG, 90, it))
                }
                sheet.recycle()
            }
        }
        File(directory, "_info.json").writeText(JSONObject().put("title", "港口水深测量图册")
            .put("source", source).put("comic_id", id).put("chapters", chapters).toString())
    }

    @After fun cleanup() {
        if (!::ctx.isInitialized) return
        ui.activityRule.scenario.close()
        if (::loader.isInitialized) releaseEngineImageLoader(loader)
        if (::engine.isInitialized) engine.close()
        MangaReadCache.invalidate(source, id)
        SelfTestComic(source, id).cleanupFixtureOnly()
        ReaderPrefs.setBookDirection(ctx, source, id, "auto")
        ReaderPrefs.save(ctx, original)
        val edit = ctx.getSharedPreferences("manga_hands_free", Context.MODE_PRIVATE).edit()
        for (key in listOf("dp_per_second", "seconds_per_screen")) {
            val value = rates[key] as? Int
            if (value == null) edit.remove(key) else edit.putInt(key, value)
        }
        edit.commit()
    }

    private fun open(paged: Boolean, spreads: Boolean = false, startPage: Int = 1) {
        pageTag = if (paged) "manga_pager" else "manga_pages"
        ReaderPrefs.save(ctx, original.copy(horizontalPaging = paged, wideSpreads = spreads))
        if (spreads) ReaderPrefs.setBookDirection(ctx, source, id, "rtl")
        restore = StateRestorationTester(ui)
        restore.setContent {
            // Exercise the wide-layout branch even if the isolated AVD is a phone in portrait.
            val base = LocalConfiguration.current
            val config = remember(base) { Configuration(base).apply { if (spreads) screenWidthDp = 800 } }
            CompositionLocalProvider(LocalConfiguration provides config) {
                MaterialTheme {
                    if (readerOpen.value) MangaReaderScreen(engine, ep, source, id, 0, startPage, loader,
                        onBack = { readerOpen.value = false }, startChapterId = "survey-0", localCatalog = true)
                    else Text("已离开图册")
                }
            }
        }
        ui.waitUntil(30_000) { ui.onAllNodesWithTag(pageTag).fetchSemanticsNodes().isNotEmpty() }
        ui.mainClock.autoAdvance = false
    }

    private fun advance(ms: Long) { ui.mainClock.advanceTimeBy(ms); ui.waitForIdle() }

    private fun awaitText(text: String) {
        ui.waitUntil(10_000) {
            advance(32)
            ui.onAllNodesWithText(text, substring = true).fetchSemanticsNodes().isNotEmpty()
        }
    }

    private fun center() {
        ui.onNodeWithTag(pageTag).performTouchInput { click() }
        advance(450)
        ui.onNodeWithTag("reader_progress_label").assertExists()
    }

    private fun start(rate: Int, controlsVisible: Boolean = false) {
        if (!controlsVisible) center()
        ui.openMangaReaderTools()
        ui.onNodeWithText("免手持").performScrollTo().performClick()
        advance(250)
        val paged = pageTag == "manga_pager"
        val label = if (paged) "每 ${rate} 秒翻屏" else mapOf(30 to "慢速", 60 to "标准", 120 to "快速", 240 to "特快").getValue(rate)
        ui.onNodeWithText(label, substring = true).performClick()
        advance(32)
        ui.onNodeWithText("✓ $label").assertExists()
        ui.onNodeWithText(if (paged) "开始自动翻页" else "开始自动滚动").performClick()
        advance(64)
        ui.waitUntil(5000) {
            advance(16)
            ui.activity.hasWindowFocus() && ui.onAllNodes(isFocused() and hasAnyDescendant(hasTestTag(pageTag)))
                .fetchSemanticsNodes().isNotEmpty()
        }
    }

    private fun assertPosition(page: Int, count: Int = 5) {
        ui.onNodeWithTag("reader_progress_label").assertTextContains("$page/${count}页", substring = true)
    }

    private fun scrollPosition(): Float {
        val axis = ui.onNodeWithTag(pageTag).fetchSemanticsNode().config[SemanticsProperties.VerticalScrollAxisRange]
        return ui.runOnIdle { axis.value() }
    }

    @Test fun controllerUsesPhysicalRtlSpreadsAndReturnsFromRealMenus() {
        open(paged = true, spreads = true)
        ControllerInput.press(KeyEvent.KEYCODE_DPAD_LEFT, repeats = 4)
        advance(100)
        ControllerInput.move(x = -0.9f)
        advance(100)
        ControllerInput.move(x = -0.8f)
        ControllerInput.move()
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_A)
        awaitText("5/5页")
        assertPosition(5)
        ui.openMangaReaderTools()
        ui.onNodeWithText("背景 · ", substring = true).performScrollTo().performClick()
        awaitText("按页自适应")
        ControllerInput.press(KeyEvent.KEYCODE_DPAD_DOWN)
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_B)
        advance(400)
        ui.onNodeWithText("完成").performClick()
        advance(64)
        assertPosition(5)
        ui.onNodeWithText("目录").performClick()
        advance(100)
        ControllerInput.move(y = 1f)
        ControllerInput.move()
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_B)
        advance(100)
        ui.onNodeWithTag("manga_toc").assertDoesNotExist()
        ControllerInput.move(x = 0.85f)
        ControllerInput.move()
        advance(100)
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_A)
        awaitText("3/5页")
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_B)
        advance(100)
        ui.onNodeWithTag("reader_progress_label").assertDoesNotExist()
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_R1, repeats = 3)
        ui.waitUntil(10_000) {
            advance(32)
            runCatching { JSONObject(File(ctx.filesDir, "runtime/manga/_history.json").readText())
                .getJSONObject("$source:$id").getString("chapter_id") == "survey-1" }.getOrDefault(false)
        }
        awaitReader()
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_A)
        awaitText("1/1页")
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_B)
        advance(100)
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_B)
        awaitText("已离开图册")
    }

    @Test fun controllerScrollsWithinTallImagesAndStopsAtTheChapterBoundary() {
        open(paged = false)
        val start = scrollPosition()
        ControllerInput.move(y = 0.9f)
        advance(100)
        val step = scrollPosition() - start
        assertTrue(step > 0f)
        ControllerInput.move()
        ControllerInput.press(KeyEvent.KEYCODE_DPAD_DOWN, repeats = 4)
        advance(100)
        assertTrue(scrollPosition() > start + step)
        ControllerInput.press(KeyEvent.KEYCODE_DPAD_UP)
        advance(100)
        assertEquals(start + step, scrollPosition(), 2f)
        repeat(30) { ControllerInput.press(KeyEvent.KEYCODE_DPAD_DOWN) }
        advance(100)
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_A)
        awaitText("5/5页")
        ui.onNodeWithTag("reader_progress_label").assertTextContains("1 / 2", substring = true)
    }

    @Test fun rtlSpreadsWaitOneIntervalAdvanceBySpreadAndStopAtOddFinalPage() {
        open(paged = true, spreads = true)
        start(2)
        advance(900)
        center()
        assertPosition(1)
        start(2, controlsVisible = true)
        advance(2100)
        center()
        assertPosition(3)
        start(2, controlsVisible = true)
        advance(2100)
        ui.onNodeWithText("停止免手持").assertDoesNotExist()
        ui.onNodeWithText("已到本章末尾").assertExists()
        advance(5000)
        center()
        assertPosition(5)
        // Starting at the boundary never wraps or enters the second chapter.
        start(2, controlsVisible = true)
        advance(2400)
        center()
        assertPosition(5)
        ui.onNodeWithTag("reader_progress_label").assertTextContains("1 / 2", substring = true)
    }

    @Test fun pagedBackgroundRestoreAndRecreateRequireExplicitRestartAtSavedPage() {
        open(paged = true)
        start(2)
        advance(2100)
        ui.activityRule.scenario.moveToState(Lifecycle.State.CREATED)
        ui.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
        advance(5000)
        ui.onNodeWithText("停止免手持").assertDoesNotExist()
        center()
        assertPosition(2)
        start(5, controlsVisible = true)
        advance(2500)
        ui.mainClock.autoAdvance = true
        restore.emulateSavedInstanceStateRestore()
        ui.mainClock.autoAdvance = false
        awaitReader()
        advance(6000)
        center()
        assertPosition(2)
        ui.openMangaReaderTools()
        ui.onNodeWithText("免手持").performScrollTo().performClick()
        advance(200)
        ui.onNodeWithText("✓ 每 5 秒翻屏").assertExists()
        ui.onNodeWithText("开始自动翻页").performClick()
        advance(64)
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        awaitText("已离开图册")
        advance(6000)
        ui.onNodeWithText("停止免手持").assertDoesNotExist()
        val row = JSONObject(File(ctx.filesDir, "runtime/manga/_history.json").readText()).getJSONObject("$source:$id")
        assertTrue(row.getString("pos").endsWith(" P2"))
    }

    private fun awaitReader() {
        ui.waitUntil(20_000) {
            advance(32)
            ui.onAllNodesWithTag(pageTag).fetchSemanticsNodes().isNotEmpty()
        }
    }

    @Test fun manualKeyTurnsOnlyOnceAndCatalogSelectionStaysIdle() {
        open(paged = true)
        start(2)
        ui.onNodeWithTag(pageTag).performKeyInput { pressKey(Key.PageDown) }
        advance(5200)
        center()
        assertPosition(2)
        ui.onNodeWithText("目录").performClick()
        advance(5200)
        ui.onNodeWithText("停止免手持").assertDoesNotExist()
        ui.onNodeWithTag("manga_toc_entry:survey-1", useUnmergedTree = true).performClick()
        ui.waitUntil(20_000) {
            advance(32)
            runCatching {
                JSONObject(File(ctx.filesDir, "runtime/manga/_history.json").readText())
                    .getJSONObject("$source:$id").getString("chapter_id") == "survey-1"
            }.getOrDefault(false)
        }
        // A single-page chapter ends immediately even when explicitly started.
        center()
        assertPosition(1, 1)
        start(2, controlsVisible = true)
        advance(200)
        ui.onNodeWithText("已到本章末尾").assertExists()
        ui.onNodeWithText("停止免手持").assertDoesNotExist()
    }

    @Test fun switchingModeKeepsPositionAndSettingsMenuOutlivesIdleHide() {
        open(paged = true)
        start(2)
        advance(2100)
        center()
        assertPosition(2)
        ui.onNodeWithText("连续").performClick()
        pageTag = "manga_pages"
        advance(64)
        assertPosition(2)
        ui.openMangaReaderTools()
        ui.onNodeWithText("免手持").performScrollTo().performClick()
        advance(200)
        ui.onNodeWithText("慢速", substring = true).performClick()
        advance(6500)
        ui.onNodeWithText("✓ 慢速").assertExists()
        assertPosition(2)
        ui.onNodeWithText("开始自动滚动").performClick()
        advance(300)
        ui.onNodeWithText("停止免手持").assertExists()
        center()
        ui.onNodeWithText("翻页").performClick()
        advance(64)
        assertPosition(2)
        ui.openMangaReaderTools()
        ui.onNodeWithText("免手持").performScrollTo().performClick()
        advance(200)
        ui.onNodeWithText("✓ 每 2 秒翻屏").assertExists()
    }

    @Test fun continuousScrollMovesWithinTheFinalSheetAndCenterRemainsATap() {
        open(paged = false, startPage = 5)
        val list = ui.onNodeWithTag(pageTag)
        val lastImage = hasContentDescription("第 5 页")
        // The final placeholder plus footer can be shorter than the viewport. LazyColumn
        // backfills from P4, whose decoded 4:1 sheet can then push P5 off screen.
        // Position the real list before waiting for its visible-only image painter.
        list.performScrollToIndex(4)
        ui.waitUntil("第 5 页应进入屏幕并完成解码", 15_000) {
            advance(32)
            ui.onNodeWithTag("manga_page_retry_4").assertDoesNotExist()
            val visible = ui.onAllNodes(lastImage, useUnmergedTree = true)
                .fetchSemanticsNodes().any { it.boundsInRoot.height > 0f }
            if (!visible) list.performScrollToIndex(4)
            visible
        }
        list.performScrollToIndex(4)
        advance(64)
        val imageBounds = ui.onNode(lastImage, useUnmergedTree = true).getUnclippedBoundsInRoot()
        val ratio = (imageBounds.bottom - imageBounds.top).value / (imageBounds.right - imageBounds.left).value
        assertEquals("末张测深图应按 240×960 原比例显示", 4f, ratio, .05f)
        start(120)
        val initial = scrollPosition()
        advance(600)
        assertTrue("最后一张长图仍应匀速滚动", scrollPosition() > initial)
        ui.onNodeWithText("停止免手持").performClick()
        advance(64)
        val stopped = scrollPosition()
        advance(500)
        assertEquals(stopped, scrollPosition(), 0f)
        start(120)
        ui.onNodeWithTag(pageTag).performTouchInput { click(Offset(width * .2f, height * .5f)) }
        advance(480)
        ui.onNodeWithText("停止免手持").assertDoesNotExist()
        ui.onNodeWithTag("reader_progress_label").assertDoesNotExist()
        start(120)
        center()
        assertPosition(5)
        start(120, controlsVisible = true)
        ui.onNodeWithTag(pageTag).performTouchInput { swipeUp() }
        advance(800)
        ui.onNodeWithText("停止免手持").assertDoesNotExist()
        ui.onNodeWithTag("reader_progress_label").assertDoesNotExist()
        start(120)
        val deadline = ui.mainClock.currentTime + 90_000
        while (ui.mainClock.currentTime < deadline &&
            ui.onAllNodesWithText("停止免手持").fetchSemanticsNodes().isNotEmpty()) {
            advance(400)
        }
        ui.onNodeWithText("已到本章末尾").assertExists()
        val end = ui.onNodeWithTag(pageTag).fetchSemanticsNode().config[SemanticsProperties.VerticalScrollAxisRange]
        ui.runOnIdle { assertEquals(end.maxValue(), end.value(), 0.001f) }
        center()
        assertPosition(5)
        ui.onNodeWithTag("reader_progress_label").assertTextContains("1 / 2", substring = true)
    }
}
