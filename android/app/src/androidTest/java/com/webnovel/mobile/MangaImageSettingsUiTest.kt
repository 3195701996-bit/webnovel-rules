package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.graphics.Bitmap
import android.graphics.Color
import android.view.KeyEvent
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
import androidx.compose.ui.unit.dp
import androidx.core.graphics.ColorUtils
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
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
    private var bookId = id
    private var privateVisit = false
    private var entryPage = 1
    private val imageName get() = if (offline) "%04d.jpg".format(entryPage - 1) else "第 ${entryPage} 页"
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
                CompositionLocalProvider(LocalContext provides context, LocalPrivateReading provides privateVisit) {
                    MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                        var reading by remember { mutableStateOf(true) }
                        if (!reading) Text("校准图已关闭")
                        else if (offline) OfflineMangaReaderScreen("local_cbz", bookId, loader, startChapterId = "chart", startPage = entryPage) { reading = false }
                        else MangaReaderScreen(gateway, server.endpoint, server.source, server.book, 0, entryPage,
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
        try {
            ui.tapReaderCenterAndShowControls()
        } catch (error: ComposeTimeoutException) {
            val shot = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
            try {
                File(ui.activity.getExternalFilesDir(null), "reader-tools-controls-failure.png").outputStream().use {
                    shot.compress(Bitmap.CompressFormat.PNG, 100, it)
                }
            } finally { shot.recycle() }
            throw AssertionError("$pageTag 中央点击未显示操作栏\n${ui.onRoot().printToString()}", error)
        }
        ui.waitUntil(5_000) {
            ui.mainClock.advanceTimeBy(32)
            back.isDisplayed()
        }
        back.assertIsDisplayed()
    }

    private fun settings(change: () -> Unit) {
        showControls()
        ui.openMangaReaderTools()
        ui.onNodeWithTag("manga_image_settings").performScrollTo().assertIsDisplayed().performClick()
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

    private fun toolbarIcons(): Map<Boolean, PixelMap> {
        showControls()
        val touch = back.assertIsEnabled().assertHasClickAction().fetchSemanticsNode().touchBoundsInRoot
        val minimum = with(ui.density) { 48.dp.roundToPx() }
        assertTrue("返回键触摸范围 $touch", touch.width >= minimum && touch.height >= minimum)
        InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(KeyEvent.KEYCODE_TAB)
        return listOf(false, true).associateWith { focused ->
            // 关闭系统弹窗可将键盘焦点移到返回键。分别在同一焦点状态下比较整幅图标。
            val target = if (focused) back else ui.onNodeWithTag("manga_reader_tools")
            target.performSemanticsAction(SemanticsActions.RequestFocus)
            ui.mainClock.advanceTimeBy(250)
            target.assertIsFocused()
            if (!focused) back.assertIsNotFocused()
            val pixels = ui.onNodeWithContentDescription("返回", useUnmergedTree = true).captureToImage().toPixelMap()
            val shaft = pixels[pixels.width / 2, pixels.height / 2].toArgb()
            val background = pixels[0, 0].toArgb()
            val contrast = ColorUtils.calculateContrast(shaft, background)
            android.util.Log.i("ReaderIconContrast", "focused=$focused ink=%08x bg=%08x ratio=%.2f".format(shaft, background, contrast))
            assertTrue("返回箭头与实际底色的对比度 $contrast（焦点 $focused）", contrast >= 3.0)
            pixels
        }
    }

    private fun expectSameIcons(before: Map<Boolean, PixelMap>) {
        for ((focused, actual) in toolbarIcons()) {
            val expected = before.getValue(focused)
            assertEquals(expected.width, actual.width)
            assertEquals(expected.height, actual.height)
            var maxDifference = 0
            for (y in 0 until expected.height) for (x in 0 until expected.width) {
                maxDifference = maxOf(maxDifference, rgbDistance(expected[x, y].toArgb(), actual[x, y].toArgb()))
            }
            assertTrue("返回图标最大通道差 $maxDifference（焦点 $focused）", maxDifference <= 3)
        }
    }

    private fun reopen() {
        showControls()
        back.performTouchInput { click(center) }
        ui.mainClock.autoAdvance = true
        ui.waitUntil(10_000) { ui.onAllNodesWithText("校准图已关闭").fetchSemanticsNodes().isNotEmpty() }
        ui.activityRule.scenario.recreate()
        mount()
    }

    private fun adjustAndReopen() {
        mount()
        expectPage(original)
        val icons = toolbarIcons()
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
        expectSameIcons(icons)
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
    // Flat vertical patches keep the same sampled column in a fitted page or a long scrolling strip.
    private val samples = listOf(0, 32, 64, 96, 128, 160, 192, 224, 255).map { Color.rgb(it, it, it) } +
        listOf(Color.RED, Color.GREEN, Color.BLUE, Color.argb(128, 255, 255, 255), Color.TRANSPARENT)
    private val inks = mapOf(
        "蓝晒" to listOf(0x08172f, 0x163962, 0x337b9f, 0x8dbcca, 0xf6f1df),
        "琥珀" to listOf(0x211526, 0x60334b, 0xa3584a, 0xe0a261, 0xfff2cb),
        "青玉" to listOf(0x10252c, 0x255549, 0x59916b, 0xadca9d, 0xf5f1da),
    )

    private fun chartPng(height: Int): ByteArray {
        val image = Bitmap.createBitmap(samples.size * 40, height, Bitmap.Config.ARGB_8888)
        val canvas = android.graphics.Canvas(image)
        val brush = android.graphics.Paint()
        for ((i, sample) in samples.withIndex()) {
            brush.color = sample
            canvas.drawRect(i * 40f, 0f, (i + 1) * 40f, height.toFloat(), brush)
        }
        return ByteArrayOutputStream().use {
            check(image.compress(Bitmap.CompressFormat.PNG, 100, it))
            image.recycle()
            it.toByteArray()
        }
    }

    private fun colors(): List<Int> {
        val bounds = ui.onNodeWithContentDescription(imageName, useUnmergedTree = true).fetchSemanticsNode().boundsInWindow
        val screenshot = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
        return try {
            samples.indices.map { i ->
                val x = bounds.left + (i + .5f) * bounds.width / samples.size
                screenshot.getPixel(x.toInt(), bounds.center.y.toInt())
            }
        } finally {
            screenshot.recycle()
        }
    }

    private fun awaitChart() {
        var last = ""
        try {
            ui.waitUntil(15000) {
                ui.mainClock.advanceTimeBy(50)
                val sample = runCatching { colors()[8] }.onFailure { last = it.message.orEmpty() }.getOrNull()
                if (sample != null) last = "%08x".format(sample)
                sample != null && rgbDistance(sample, Color.WHITE) <= 2
            }
        } catch (e: ComposeTimeoutException) {
            throw AssertionError("$imageName 等待白色样块：$last\n" + ui.onRoot().printToString(), e)
        }
    }

    private fun expectPalette(label: String, matte: Int, negative: Boolean = false) {
        val stops = inks[label]
        ui.waitUntil(15000) {
            ui.mainClock.advanceTimeBy(32)
            ui.onAllNodesWithContentDescription(imageName, useUnmergedTree = true)
                .fetchSemanticsNodes().any { it.boundsInRoot.height > 0 }
        }
        val expected = samples.map { sample ->
            val t = (2126 * Color.red(sample) + 7152 * Color.green(sample) + 722 * Color.blue(sample)) * 4 / 2550000.0
            val k = t.toInt().coerceAtMost(3)
            fun channel(shift: Int): Int {
                fun component(argb: Int) = (argb ushr shift) and 255
                val rgb = if (stops == null) component(sample).toDouble() else
                    component(stops[k]) * (1 - (t - k)) + component(stops[k + 1]) * (t - k)
                val alpha = Color.alpha(sample) / 255.0
                return kotlin.math.round((if (negative) 255 - rgb else rgb) * alpha + component(matte) * (1 - alpha)).toInt()
            }
            Color.rgb(channel(16), channel(8), channel(0))
        }
        var measured = emptyList<Int>()
        // Read the system compositor after the settings window and its dim layer have left.
        try {
            ui.waitUntil(7000) {
                ui.mainClock.advanceTimeBy(32)
                measured = colors()
                expected.indices.all { rgbDistance(expected[it], measured[it]) <= 4 }
            }
        } catch (e: ComposeTimeoutException) {
            throw AssertionError("$label expected ${expected.map { it.toUInt().toString(16) }} " +
                "measured ${measured.map { it.toUInt().toString(16) }}", e)
        }
        android.util.Log.i("ReaderPigment041", "$pageTag $imageName $label invert=$negative " +
            measured.joinToString(" ") { "%06x".format(it and 0xffffff) })
    }

    private fun choosePigment(label: String) = settings {
        val row = ui.onNodeWithText(label).performScrollTo()
        val bounds = row.fetchSemanticsNode().touchBoundsInRoot
        val minimum = with(ui.density) { 48.dp.roundToPx() }
        assertTrue("色阶触摸范围 $bounds", bounds.width >= minimum && bounds.height >= minimum)
        if (label == "蓝晒" && InstrumentationRegistry.getArguments().getString("pigmentEvidence") == "1")
            Shell.run("screencap -p /data/local/tmp/reader041-picker.png")
        row.performTouchInput { click(center) }
        ui.mainClock.advanceTimeBy(300)
    }

    private fun checkBluePanel() {
        // Crop wholly inside the pure-red strip (column 9 of 14).
        server.panelResponse = { uri, _, _ ->
            val direction = uri.getQueryParameter("direction")
            """{"ok":true,"direction":"$direction","panels":[{"x":0.66,"y":0.25,"w":0.04,"h":0.5}]}"""
        }
        showControls()
        ui.openMangaReaderTools()
        ui.onNodeWithTag("panel_guide_open").performScrollTo().performClick()
        ui.waitUntil(10000) {
            ui.mainClock.advanceTimeBy(50)
            ui.onAllNodesWithText("第 3 页 · 第 1/1 格").fetchSemanticsNodes().isNotEmpty()
        }
        ui.waitUntil(5000) {
            ui.mainClock.advanceTimeBy(32)
            val center = ui.onNodeWithTag("panel_pixels").fetchSemanticsNode().boundsInWindow.center
            val image = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
            try { rgbDistance(image.getPixel(center.x.toInt(), center.y.toInt()), Color.rgb(20,52,90)) <= 4 }
            finally { image.recycle() }
        }
        ui.onNodeWithText("返回整页").performClick()
        ui.mainClock.advanceTimeBy(300)
    }

    @Test fun onlinePigmentsUseFiveStopsAndKeepOriginalPageAndRequest() {
        pageTag = "manga_pager"
        entryPage = 3
        val ctx = isolated(ui.activity)
        ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(horizontalPaging = true, mangaPrefetchPages = 0))
        chart = chartPng(200)
        server = MangaPrefetchFixture { chart }
        gateway = EngineGateway(app)
        mount()
        awaitChart()
        val matte = colors().last()
        val reads = server.imagePages("a").count { it == entryPage }
        assertTrue(reads > 0)
        for (label in inks.keys) {
            choosePigment(label)
            expectPalette(label, matte)
            if (InstrumentationRegistry.getArguments().getString("pigmentEvidence") == "1")
                Shell.run("screencap -p /data/local/tmp/reader041-${inks.keys.indexOf(label)}.png")
            if (label == "蓝晒") checkBluePanel()
        }
        settings { invert.performScrollTo().performClick() }
        expectPalette("青玉", matte, negative = true)
        choosePigment("原图")
        expectPalette("原图", matte, negative = true)
        assertEquals(reads, server.imagePages("a").count { it == entryPage })
    }

    @Test fun offlineLongPageRemembersOnlyItsWorkAndPrivateVisitIsTransient() {
        chart = chartPng(4800)
        val originalFile = installOfflinePage(chart)
        entryPage = 2
        val page2 = File(originalFile.parentFile, "0001.jpg").apply { writeBytes(chart) }
        val other = "$id-other"
        val peer = File(files, "runtime/manga/downloads/local_cbz/$other/chart")
        check(peer.mkdirs())
        originalFile.copyTo(File(peer, originalFile.name))
        page2.copyTo(File(peer, page2.name))
        mount()
        awaitChart()
        val matte = colors().last()
        choosePigment("蓝晒")
        expectPalette("蓝晒", matte)
        bookId = other
        reopen()
        expectPalette("原图", matte)
        bookId = id
        reopen()
        expectPalette("蓝晒", matte)
        privateVisit = true
        reopen()
        expectPalette("原图", matte)
        choosePigment("琥珀")
        expectPalette("琥珀", matte)
        reopen()
        expectPalette("原图", matte)
        privateVisit = false
        reopen()
        expectPalette("蓝晒", matte)
        choosePigment("原图")
        expectPalette("原图", matte)
        assertTrue(chart.contentEquals(page2.readBytes()))
    }
}
