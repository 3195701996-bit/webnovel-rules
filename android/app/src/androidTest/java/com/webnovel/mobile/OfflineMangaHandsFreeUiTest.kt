package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.lifecycle.Lifecycle
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest
import java.util.UUID

@OptIn(ExperimentalTestApi::class)
class OfflineMangaHandsFreeUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val book = "港区测深与基准校核图册"
    private val titles = listOf("港池测深", "潮位联测", "岸线复测")
    private val preferenceName = "qa-offline-hands-free-${UUID.randomUUID()}"
    private lateinit var app: Context
    private lateinit var files: File
    private lateinit var gateway: EngineGateway
    private val pages get() = ui.onNodeWithTag("offline_manga_pages")

    @Before fun openFailedEngineShelf() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1") { "磁盘技术图册仅用于模拟器" }
        app = ui.activity.applicationContext
        files = File(app.cacheDir, preferenceName)
        val manga = File(files, "runtime/manga")
        val series = File(manga, "downloads/local_cbz/survey")
        val chapters = JSONArray()
        titles.forEachIndexed { index, title ->
            val id = "survey-$index"
            val count = if (index == 0) 2 else 1
            chapters.put(JSONObject().put("id", id).put("name", title).put("download_page_count", count))
            val chapter = File(series, id)
            check(chapter.mkdirs())
            repeat(count) { page -> writeSection(File(chapter, "000$page.jpg"), index, page) }
        }
        File(series, "_info.json").writeText(JSONObject().put("chapters", chapters).toString())
        File(manga, "_library.json").writeText(JSONArray().put(JSONObject().put("source", "local_cbz")
            .put("comic_id", "survey").put("title", book)).toString())
        File(manga, "_history.json").writeText("""{"local_cbz:survey":{"read_chapter_ids":["survey-1"]}}""")

        gateway = EngineGateway(app)
        ui.activityRule.scenario.onActivity { activity ->
            val isolated = object : ContextWrapper(activity) {
                override fun getFilesDir(): File = files
                override fun getSharedPreferences(name: String, mode: Int): SharedPreferences =
                    super.getSharedPreferences(if (name in setOf("manga_hands_free", "reading_pages")) "$preferenceName-$name" else name, mode)
            }
            activity.setContent {
                CompositionLocalProvider(LocalContext provides isolated) {
                    MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                        AppShell(gateway, EngineState.Failed("磁盘图册验收", "引擎未就绪"), "", onRetry = {})
                    }
                }
            }
        }
        enterBook()
        ui.mainClock.autoAdvance = false
    }

    private fun writeSection(file: File, section: Int, page: Int) {
        val bitmap = Bitmap.createBitmap(240, 1200, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bitmap)
        canvas.drawColor(Color.WHITE)
        val ink = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.BLUE; textSize = 13f }
        for (station in 1..24) {
            val y = station * 48f
            val depth = (station * 3 + section * 5 + page) % 16
            canvas.drawLine(8f, y, 232f, y - depth, ink)
            canvas.drawText("Section ${section + 1} / Station $station / ${depth}m", 8f, y - 19f, ink)
        }
        file.outputStream().use { check(bitmap.compress(Bitmap.CompressFormat.JPEG, 90, it)) }
        bitmap.recycle()
    }

    @After fun cleanup() {
        if (!::app.isInitialized) return
        ui.mainClock.autoAdvance = true
        ui.activityRule.scenario.close()
        if (::gateway.isInitialized) gateway.close()
        for (name in listOf("manga_hands_free", "reading_pages")) app.deleteSharedPreferences("$preferenceName-$name")
        files.deleteRecursively()
    }

    private fun advance(ms: Long) { ui.mainClock.advanceTimeBy(ms); ui.waitForIdle() }

    private fun waitFor(matcher: SemanticsMatcher) {
        try { ui.waitUntil(15_000) {
            ui.mainClock.advanceTimeBy(32)
            ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty()
        } } catch (error: ComposeTimeoutException) {
            throw AssertionError("等待 $matcher\n${ui.onRoot().printToString()}", error)
        }
    }

    private fun enterBook() {
        waitFor(hasTestTag("offline_shelf"))
        ui.onNodeWithTag("offline_shelf").performScrollToNode(hasText(book))
        ui.onNodeWithText(book).performClick()
        atChapter(0)
    }

    private fun atChapter(index: Int) {
        waitFor(hasTestTag("offline_manga_chapter:survey-$index"))
        waitFor(hasTestTag("offline_manga_pages"))
        ui.tapReaderCenterAndShowControls()
        waitFor(hasText("${titles[index]} · ${index + 1}/3"))
        waitForSheet("0000.jpg")
    }

    private fun waitForSheet(name: String) {
        val sheet = ui.onNodeWithContentDescription(name, useUnmergedTree = true)
        ui.waitUntil(15_000) {
            ui.mainClock.advanceTimeBy(32)
            val bounds = runCatching { sheet.getUnclippedBoundsInRoot() }.getOrNull()
            bounds != null && (bounds.right - bounds.left).value > 0f &&
                kotlin.math.abs((bounds.bottom - bounds.top).value / (bounds.right - bounds.left).value - 5f) < .05f
        }
    }

    private fun position(): Float {
        val axis = pages.fetchSemanticsNode().config[SemanticsProperties.VerticalScrollAxisRange]
        return ui.runOnIdle { axis.value() }
    }

    private fun start() {
        ui.openMangaReaderTools()
        ui.onNodeWithText("免手持").performScrollTo().assertIsEnabled().performClick()
        advance(250)
        ui.onNodeWithText("开始自动翻页").assertDoesNotExist()
        ui.onNodeWithText("快速", substring = true).performClick()
        advance(32)
        ui.onNodeWithText("✓ 快速").assertExists()
        ui.onNodeWithText("开始自动滚动").performClick()
        advance(80)
        ui.onNodeWithText("停止免手持").assertExists()
    }

    private fun assertIdle() {
        advance(64)
        ui.onNodeWithText("停止免手持").assertDoesNotExist()
        val anchor = position()
        advance(800)
        assertEquals("应停在同一阅读位置", anchor, position(), 0f)
    }

    @Test fun pressDragAndDoubleTapInterruptMotionWithoutLosingManualZoom() {
        start()
        val initial = position()
        advance(500)
        assertTrue("磁盘长图应随时间移动", position() > initial)
        pages.performTouchInput { click(center) }
        assertIdle()

        start()
        val beforeDrag = position()
        pages.performTouchInput { swipe(center, center.copy(y = center.y - height * .25f), 600) }
        advance(1200)
        assertTrue("手动拖动仍能移动列表", position() > beforeDrag)
        assertIdle()

        start()
        pages.performTouchInput { doubleClick(center) }
        advance(450)
        ui.openMangaReaderTools()
        ui.onNodeWithText("免手持").performScrollTo().assertIsNotEnabled()
        assertIdle()
        ui.onNodeWithText("完成").performClick()
        advance(64)
        pages.performTouchInput { doubleClick(center) }
        advance(450)
        ui.openMangaReaderTools()
        ui.onNodeWithText("免手持").performScrollTo().assertIsEnabled()
        assertIdle()
        start()
        ui.onNodeWithText("停止免手持").performClick()
        assertIdle()
    }

    @Test fun finalLongSheetScrollsToItsBottomAndStaysInTheChapter() {
        // A loading placeholder has a different height. Anchor the last sheet after decode.
        pages.performScrollToIndex(1)
        waitForSheet("0001.jpg")
        pages.performScrollToIndex(1)
        advance(64)
        val last = ui.onNodeWithContentDescription("0001.jpg", useUnmergedTree = true)
        val distance = (last.getUnclippedBoundsInRoot().bottom - pages.getUnclippedBoundsInRoot().bottom).value
        assertTrue("末张技术图应高于视口", distance > 0f)
        start()
        val initial = position()
        advance(400)
        assertTrue(position() > initial)
        advance((distance / 120f * 1000).toLong() + 800)
        ui.onNodeWithText("已到本地可读末页").assertIsDisplayed()
        assertEquals(pages.getUnclippedBoundsInRoot().bottom.value, last.getUnclippedBoundsInRoot().bottom.value, 1f)
        assertIdle()
        ui.tapReaderCenterAndShowControls()
        ui.onNodeWithText("${titles[0]} · 1/3").assertIsDisplayed()
    }

    @Test fun backgroundChapterActionsAndBothBackPathsRequireExplicitRestart() {
        fun snapshot() = files.walkTopDown().filter { it.isFile && it.name != "recent_widget_position.json" && it.parentFile?.name != "_offline_reads" }.associate {
            it.relativeTo(files).path to MessageDigest.getInstance("SHA-256").digest(it.readBytes()).toList()
        }
        val original = snapshot()
        start()
        advance(450)
        val beforePause = position()
        ui.activityRule.scenario.moveToState(Lifecycle.State.CREATED)
        ui.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
        assertIdle()
        assertEquals(beforePause, position(), 0f)

        start()
        ui.openMangaReaderTools()
        ui.onNodeWithTag("offline_manga_next_unread").performScrollTo().performClick()
        atChapter(2)
        assertIdle()
        start()
        ui.tapReaderCenterAndShowControls()
        ui.onNodeWithText("上一话").performClick()
        atChapter(1)
        assertIdle()
        start()
        ui.tapReaderCenterAndShowControls()
        ui.onNodeWithText("下一话").performClick()
        atChapter(2)
        assertIdle()

        start()
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        enterBook()
        assertIdle()
        start()
        ui.tapReaderCenterAndShowControls()
        ui.onNodeWithContentDescription("返回").performClick()
        enterBook()
        assertIdle()
        assertEquals("离线浏览应保持原磁盘图集与历史", original, snapshot())
    }
}
