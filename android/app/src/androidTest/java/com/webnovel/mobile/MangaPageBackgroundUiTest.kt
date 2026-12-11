package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.Color
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.click
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import kotlin.math.abs

@RunWith(AndroidJUnit4::class)
@OptIn(ExperimentalTestApi::class)
class MangaPageBackgroundUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    @Test fun localPageGuttersFollowTheDisplayedBitmapAndFixedChoice() {
        assertTrue("仅用于专用模拟器", ProcessBuilder("getprop", "ro.kernel.qemu").start()
            .inputStream.bufferedReader().use { it.readText().trim() } == "1")
        val ctx = rule.activity.applicationContext
        val original = ReaderPrefs.load(ctx)
        val background = ReaderPrefs.mangaBackground(ctx)
        val comic = SelfTestComic()
        val red = Color.rgb(160, 36, 44)
        val green = Color.rgb(24, 128, 96)
        val blue = Color.rgb(48, 72, 152)
        fun fixturePage(chapter: String, filename: String, edge: Int) {
            val file = File(ctx.filesDir, "runtime/manga/downloads/${comic.sourceKey}/${comic.comicIdValue}/$chapter/$filename")
            require(file.isFile)
            val bitmap = Bitmap.createBitmap(1024, 128, Bitmap.Config.ARGB_8888)
            bitmap.eraseColor(edge)
            android.graphics.Canvas(bitmap).drawRect(64f, 16f, 960f, 112f,
                android.graphics.Paint().apply { color = Color.YELLOW })
            file.outputStream().use { check(bitmap.compress(Bitmap.CompressFormat.JPEG, 95, it)) }
            bitmap.recycle()
        }
        // These wide pages leave a gutter above the image, clear of both toolbars.
        fun awaitGutter(expected: Int, tag: String = "manga_pager") {
            rule.waitUntil(15_000) {
                if (rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isEmpty()) return@waitUntil false
                val pixels = rule.onNodeWithTag(tag).captureToImage().toPixelMap()
                val y = if (tag == "manga_pager") pixels.height / 3 else pixels.height * 4 / 5
                val actual = pixels[pixels.width / 2, y].toArgb()
                listOf(0, 8, 16).all { shift ->
                    abs(((actual ushr shift) and 255) - ((expected ushr shift) and 255)) <= 4
                }
            }
        }
        fun showControls() {
            if (rule.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty())
                rule.tapReaderCenterAndShowControls()
        }
        fun select(old: String, next: String) {
            showControls()
            rule.openMangaReaderTools()
            rule.onNodeWithText("背景 · $old").performScrollTo().performClick()
            rule.onNodeWithText(next).performClick()
            rule.onNodeWithText("完成").performClick()
        }
        try {
            comic.create()
            fixturePage(SelfTestComic.CH1_ID, "0000.jpg", red)
            fixturePage(SelfTestComic.CH1_ID, "0001.jpg", green)
            fixturePage(SelfTestComic.CH2_ID, "0000.jpg", blue)
            ReaderPrefs.save(ctx, original.copy(horizontalPaging = true, wideSpreads = false))
            ReaderPrefs.setMangaBackground(ctx, MangaPageBackground.Default)
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            val shelf = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
            rule.waitUntil(30_000) { rule.onAllNodesWithTag(shelf).fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithTag(shelf).performClick()
            rule.waitUntil(30_000) { rule.onAllNodesWithText("开始阅读").fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithText("开始阅读").performClick()
            rule.waitUntil(30_000) { rule.onAllNodesWithTag("manga_pager").fetchSemanticsNodes().isNotEmpty() }
            awaitGutter(Color.WHITE)
            select("默认", "按页自适应")
            awaitGutter(red)
            rule.onNodeWithTag("manga_pager").performTouchInput { click(Offset(width * .85f, height * .5f)) }
            awaitGutter(green)
            showControls()
            rule.onNodeWithText("下一话").performClick()
            awaitGutter(blue)
            select("按页自适应", "黑色")
            awaitGutter(Color.BLACK)
            rule.activityRule.scenario.recreate()
            rule.waitUntil(30_000) { rule.onAllNodesWithTag("manga_pager").fetchSemanticsNodes().isNotEmpty() }
            awaitGutter(Color.BLACK)
            showControls()
            rule.onNodeWithText("连续").performClick()
            select("黑色", "按页自适应")
            rule.waitUntil(10_000) { rule.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty() }
            awaitGutter(blue, "manga_pages")
        } finally {
            ReaderPrefs.save(ctx, original)
            ReaderPrefs.setMangaBackground(ctx, background)
            comic.cleanup()
        }
    }
}
