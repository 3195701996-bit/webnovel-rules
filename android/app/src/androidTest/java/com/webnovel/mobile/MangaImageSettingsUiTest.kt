package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.graphics.Bitmap
import android.graphics.Color
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.PixelMap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import coil.ImageLoader
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.UUID
import kotlin.math.abs
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
@OptIn(ExperimentalTestApi::class)
class MangaImageSettingsUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val id = "image-calibration-${UUID.randomUUID()}"
    private val original = Color.rgb(68, 104, 168)
    private lateinit var files: File
    private lateinit var app: Context
    private lateinit var loader: ImageLoader
    private lateinit var chart: ByteArray
    private lateinit var server: MangaPrefetchFixture
    private lateinit var gateway: EngineGateway
    private lateinit var pageTag: String
    private val offline get() = pageTag == "offline_manga_pages"
    private val imageName get() = if (offline) "0000.jpg" else "第 1 页"
    private val invert get() = ui.onNodeWithTag("manga_image_invert")
    private val back get() = ui.onNodeWithContentDescription("返回")

    private fun isolated(base: Context) = object : ContextWrapper(base) {
        override fun getFilesDir() = files
        override fun getSharedPreferences(name: String, mode: Int) =
            super.getSharedPreferences(if (name == "reader_prefs") id else name, mode)
    }

    @Before fun prepareChart() {
        assertEquals("仅用于专用模拟器", "1", Shell.run("getprop ro.kernel.qemu").trim())
        app = ui.activity.applicationContext
        files = File(app.cacheDir, id).apply { check(mkdir()) }
        chart = swatch(original)
        loader = ImageLoader.Builder(app).diskCache(null).networkObserverEnabled(false).build()
    }

    private fun swatch(color: Int): ByteArray {
        val bitmap = Bitmap.createBitmap(160, 120, Bitmap.Config.ARGB_8888)
        bitmap.eraseColor(color)
        return try {
            ByteArrayOutputStream().use {
                check(bitmap.compress(Bitmap.CompressFormat.JPEG, 100, it))
                it.toByteArray()
            }
        } finally {
            bitmap.recycle()
        }
    }

    @After fun cleanup() {
        ui.mainClock.autoAdvance = true
        ui.activityRule.scenario.close()
        if (::loader.isInitialized) loader.shutdown()
        if (::gateway.isInitialized) gateway.close()
        if (::server.isInitialized) server.close()
        if (::app.isInitialized) app.deleteSharedPreferences(id)
        if (::files.isInitialized) files.deleteRecursively()
    }

    private fun mount() {
        ui.activityRule.scenario.onActivity { activity ->
            val context = isolated(activity)
            activity.setContent {
                CompositionLocalProvider(LocalContext provides context) {
                    MaterialTheme {
                        var reading by remember { mutableStateOf(true) }
                        if (!reading) Text("校准图已关闭")
                        else if (offline) OfflineMangaReaderScreen("local_cbz", id, loader) { reading = false }
                        else MangaReaderScreen(gateway, server.endpoint, server.source, server.book, 0, 1,
                            loader, onBack = { reading = false })
                    }
                }
            }
        }
        ui.mainClock.autoAdvance = false
    }

    private fun rgbDistance(a: Int, b: Int) = maxOf(abs(Color.red(a) - Color.red(b)),
        abs(Color.green(a) - Color.green(b)), abs(Color.blue(a) - Color.blue(b)))

    private fun expectPage(expected: Int) {
        val name = imageName
        var last: Int? = null
        try {
            ui.waitUntil(15_000) {
                ui.mainClock.advanceTimeBy(32)
                val page = ui.onNodeWithContentDescription(name, useUnmergedTree = true)
                if (ui.onAllNodesWithContentDescription(name, useUnmergedTree = true)
                        .fetchSemanticsNodes().none { it.boundsInRoot.height > 0 }) return@waitUntil false
                val pixels = page.captureToImage().toPixelMap()
                val center = pixels[pixels.width / 2, pixels.height / 2].toArgb()
                last = center
                rgbDistance(center, expected) <= 4
            }
        } catch (e: ComposeTimeoutException) {
            throw AssertionError("$pageTag / $name 预期 %08x，实际 %s".format(expected, last?.toUInt()?.toString(16)), e)
        }
    }

    private fun showControls() {
        if (!offline && ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) {
            ui.onNodeWithTag(pageTag).performTouchInput { click(center) }
            ui.mainClock.advanceTimeBy(450)
        }
        back.assertIsDisplayed()
    }

    private fun settings(change: () -> Unit) {
        showControls()
        ui.onNodeWithTag("manga_image_settings").assertIsDisplayed().performClick()
        ui.mainClock.advanceTimeBy(250)
        change()
        ui.onNodeWithText("完成").performClick()
        ui.mainClock.advanceTimeBy(300)
    }

    private fun slider(tag: String, value: Int) {
        ui.onNodeWithTag("manga_image_$tag").performScrollTo()
            .performSemanticsAction(SemanticsActions.SetProgress) { it(value.toFloat()) }
    }

    private fun expectSettings(contrast: Int, saturation: Int, inverted: Boolean) {
        ui.mainClock.advanceTimeBy(32)
        val state = androidx.compose.ui.semantics.SemanticsProperties.StateDescription
        ui.onNodeWithTag("manga_image_contrast").assert(SemanticsMatcher.expectValue(state, "$contrast%"))
        ui.onNodeWithTag("manga_image_saturation").assert(SemanticsMatcher.expectValue(state, "$saturation%"))
        ui.onNodeWithText("对比度 · ${contrast}%").assertExists()
        ui.onNodeWithText("饱和度 · ${saturation}%").assertExists()
        if (inverted) invert.assertIsOn() else invert.assertIsOff()
    }

    private fun toolbarIcon(): PixelMap {
        showControls()
        return ui.onNodeWithContentDescription("返回", useUnmergedTree = true).captureToImage().toPixelMap()
    }

    private fun expectSameIcon(before: PixelMap) {
        val after = toolbarIcon()
        assertEquals(before.width, after.width)
        assertEquals(before.height, after.height)
        val background = before[0, 0].toArgb()
        var hasInk = false
        var maxDifference = 0
        for (y in 0 until before.height) for (x in 0 until before.width) {
            val color = before[x, y].toArgb()
            if (rgbDistance(color, background) > 40) hasInk = true
            maxDifference = maxOf(maxDifference, rgbDistance(color, after[x, y].toArgb()))
        }
        assertTrue("顶栏采样应同时包含箭头和背景", hasInk)
        assertTrue("图像反相改变了顶栏返回图标，最大通道差 $maxDifference", maxDifference <= 3)
    }

    private fun reopen() {
        showControls()
        back.performClick()
        ui.mainClock.autoAdvance = true
        ui.waitUntil(10_000) { ui.onAllNodesWithText("校准图已关闭").fetchSemanticsNodes().isNotEmpty() }
        ui.activityRule.scenario.recreate()
        mount()
    }

    private fun adjustAndReopen() {
        mount()
        expectPage(original)
        val icon = toolbarIcon()
        settings {
            expectSettings(100, 100, false)
            slider("contrast", 150)
        }
        // Independent sRGB swatch expectations, with tolerance for JPEG and renderer rounding.
        expectPage(Color.rgb(38, 92, 188))
        settings { slider("saturation", 0) }
        expectPage(Color.rgb(88, 88, 88))
        settings { invert.performScrollTo().performClick() }
        val negative = Color.rgb(167, 167, 167)
        expectPage(negative)
        expectSameIcon(icon)
        if (!offline) {
            ui.onNodeWithText("连续").performClick()
            pageTag = "manga_pages"
            expectPage(negative)
        }
        reopen()
        expectPage(negative)
        settings {
            expectSettings(150, 0, true)
            ui.onNodeWithText("恢复对比度").performScrollTo().performClick()
            expectSettings(100, 0, true)
            slider("contrast", 150)
            ui.onNodeWithText("恢复饱和度").performScrollTo().performClick()
            expectSettings(150, 100, true)
            slider("saturation", 0)
            ui.onNodeWithText("恢复反相").performScrollTo().performClick()
            expectSettings(150, 0, false)
            invert.performScrollTo().performClick()
            ui.onNodeWithText("一键恢复").performClick()
            expectSettings(100, 100, false)
        }
        expectPage(original)
        reopen()
        expectPage(original)
        settings { expectSettings(100, 100, false) }
    }

    @Test fun onlinePagedAndContinuousRenderAndRestoreImageSettings() {
        pageTag = "manga_pager"
        val ctx = isolated(ui.activity)
        ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(horizontalPaging = true, mangaPrefetchPages = 0))
        server = MangaPrefetchFixture { chart }
        gateway = EngineGateway(app)
        adjustAndReopen()
        assertTrue("在线目录经回环加载页图", 1 in server.imagePages("a"))
        assertTrue(server.manifests("a").any { it.getQueryParameter("catalog") != "local" })
    }

    private fun installOfflinePage(bytes: ByteArray): File {
        pageTag = "offline_manga_pages"
        val chapter = File(files, "runtime/manga/downloads/local_cbz/$id/chart")
        check(chapter.mkdirs())
        return File(chapter, "0000.jpg").apply { writeBytes(bytes) }
    }

    @Test fun combinedSettingsMatchTheWebCalibrationSwatch() {
        installOfflinePage(swatch(Color.RED))
        mount()
        expectPage(Color.RED)
        settings { slider("contrast", 200); slider("saturation", 0) }
        expectPage(Color.BLACK)
        settings { slider("contrast", 50); slider("saturation", 200) }
        expectPage(Color.rgb(255, 37, 37))
    }

    @Test fun offlineFilesRenderAndRestoreImageSettings() {
        val page = installOfflinePage(chart)
        adjustAndReopen()
        assertTrue("重置后离线源图应逐字节一致", chart.contentEquals(page.readBytes()))
    }
}
