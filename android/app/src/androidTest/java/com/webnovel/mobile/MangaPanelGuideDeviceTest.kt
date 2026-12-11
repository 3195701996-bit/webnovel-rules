package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.view.KeyEvent
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import org.junit.*
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import kotlinx.coroutines.runBlocking
import kotlin.math.abs

class MangaPanelGuideDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".panels029qa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderPanels029")
        }
    }
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = ui.activity.applicationContext
    private lateinit var fixture: MangaPrefetchFixture
    private lateinit var loader: ImageLoader
    private val held = CountDownLatch(1)
    private val captures = CopyOnWriteArrayList<Triple<String,String,ByteArray>>()
    private val red = Color.rgb(156, 35, 37)
    private val blue = Color.rgb(31, 65, 151)
    private fun spread(flat: Boolean): ByteArray {
        val b = Bitmap.createBitmap(1440, 960, Bitmap.Config.ARGB_8888)
        b.eraseColor(if (flat) Color.DKGRAY else Color.WHITE)
        if (!flat) {
            val c = Canvas(b)
            c.drawRect(48f,48f,692f,912f,Paint().apply { color = red })
            c.drawRect(748f,48f,1392f,912f,Paint().apply { color = blue })
        }
        return ByteArrayOutputStream().use { out ->
            b.compress(Bitmap.CompressFormat.JPEG,95,out); b.recycle(); out.toByteArray()
        }
    }
    private fun waitFor(m: SemanticsMatcher): SemanticsNodeInteraction {
        try {
            ui.waitUntil(15_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        } catch (e: ComposeTimeoutException) {
            throw AssertionError("等候 $m\n" + ui.onAllNodes(isRoot()).printToString(), e)
        }
        return ui.onAllNodes(m)[0]
    }
    private fun visible(m: SemanticsMatcher): SemanticsNodeInteraction {
        val node = waitFor(m)
        try {
            ui.waitUntil(3000) { node.isDisplayed() }
        } catch (e: ComposeTimeoutException) {
            val n = node.fetchSemanticsNode()
            throw AssertionError("$m boundsRoot=${n.boundsInRoot} boundsWindow=${n.boundsInWindow}\n" +
                ui.onAllNodes(isRoot()).printToString(), e)
        }
        return node
    }
    private fun captureSynthetic(name: String) {
        if (InstrumentationRegistry.getArguments().getString("capture") != "true") return
        val shot = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
        File(ctx.cacheDir, "$name.png").outputStream().use { shot.compress(Bitmap.CompressFormat.PNG, 100, it) }
        shot.recycle()
    }
    private fun click(label: String) = waitFor(hasText(label) and hasClickAction() and isEnabled()).performClick()
    private fun guide() = waitFor(hasTestTag("panel_guide_open") and isEnabled()).performScrollTo().performClick()
    private fun position(p: Int, i: Int, n: Int = 2) = waitFor(hasText("第 ${p} 页 · 第 ${i}/${n} 格")).assertIsDisplayed()
    private fun centerPixel(color: Int) {
        val image = ui.onNodeWithTag("panel_pixels").captureToImage().toPixelMap()
        val value = image[image.width/2,image.height/2].toArgb()
        assertTrue("实际颜色 $value，期望 $color", listOf(0,8,16).all { s -> abs(((value ushr s) and 255)-((color ushr s) and 255)) < 8 })
    }
    private fun setup(rtl: Boolean, paged: Boolean, response: (Int, String) -> String) {
        val pages = listOf(spread(false),spread(true))
        fixture = MangaPrefetchFixture { pages[if (it == 0) 0 else 1] }
        fixture.sparse = true
        ReaderPrefs.setBookDirection(ctx, fixture.source, fixture.book, if (rtl) "rtl" else "ltr")
        ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(horizontalPaging = paged, wideSpreads = false, mangaPrefetchPages = 0))
        val counter = AtomicInteger()
        fixture.panelResponse = { uri, mime, bytes ->
            val direction = uri.getQueryParameter("direction")!!
            captures.add(Triple(direction,mime,bytes))
            val rows = response(counter.incrementAndGet(), direction)
            """{"ok":true,"direction":"$direction","panels":[$rows]}"""
        }
        loader = ImageLoader.Builder(ctx).networkObserverEnabled(false).diskCache(null).build()
        val gw = EngineGateway(ctx)
        ui.activityRule.scenario.onActivity { it.setContent { MaterialTheme {
            MangaReaderScreen(gw,fixture.endpoint,fixture.source,fixture.book,0,1,loader,{},localCatalog=true)
        } } }
        waitFor(hasContentDescription("第 1 页"))
        ui.tapReaderCenterAndShowControls()
        guide()
    }
    private val left = """{"x":0.05,"y":0.1,"w":0.4,"h":0.8}"""
    private val right = """{"x":0.55,"y":0.1,"w":0.4,"h":0.8}"""

    @After fun close() {
        held.countDown()
        ui.activityRule.scenario.onActivity { it.setContent {} }
        if (::loader.isInitialized) releaseEngineImageLoader(loader)
        if (::fixture.isInitialized) fixture.close()
    }

    @Test fun decodedThumbnailRtlCrossSparsePageAndReturn() {
        setup(true, true) { i,_ -> if (i == 2) "" else "$right,$left" }
        position(1,1); centerPixel(blue)
        val (dir,mime,raw) = captures.single()
        assertEquals("rtl",dir); assertEquals("image/jpeg",mime)
        assertTrue(raw.size in 1..2097152)
        val image = BitmapFactory.decodeByteArray(raw,0,raw.size)
        assertTrue(maxOf(image.width,image.height) <= 960)
        assertEquals(1.5, image.width.toDouble()/image.height, 0.01)
        assertTrue(Color.red(image.getPixel(image.width/4,image.height/2)) > 140)
        image.recycle()
        click("下一格"); position(1,2); centerPixel(red)
        assertEquals(1,captures.size)
        click("下一格")
        visible(hasText("未识别到画格，显示整页"))
        waitFor(hasText("第 3 页")).assertIsDisplayed()
        ui.waitUntil(5000) { fixture.historyWrites.any { it.optString("pos").endsWith("P3") } }
        click("上一格"); position(1,2); centerPixel(red)
        click("返回整页")
        ui.onNodeWithTag("panel_guide").assertDoesNotExist()
        assertEquals(listOf(1, 3), fixture.imagePages("a"))
    }

    @Test fun closingBeforePageDecodesKeepsLastDisplayedOriginal() {
        setup(false, true) { _,_ -> "$left,$right" }
        position(1,1)
        fixture.holdPage = 3
        ControllerInput.press(KeyEvent.KEYCODE_PAGE_DOWN)
        position(1,2)
        click("下一格")
        ui.waitUntil(5000) { 3 in fixture.imagePages("a") }
        waitFor(hasText("等候页图，可返回整页查看加载状态")).assertIsDisplayed()
        ControllerInput.press(KeyEvent.KEYCODE_BACK)
        ui.waitUntil(5000) { ui.onAllNodesWithTag("panel_guide").fetchSemanticsNodes().isEmpty() }
        fixture.releasePage.countDown()
        assertTrue(fixture.heldResponseFinished.await(5, TimeUnit.SECONDS))
        ui.tapReaderCenterAndShowControls()
        ui.onNodeWithTag("reader_progress_label").assertTextContains("· 1/24页", substring = true)
        assertTrue(fixture.historyWrites.none { it.optString("pos").endsWith("P3") })
        assertEquals(1, captures.size)
    }

    @Test fun lateResultAndSystemBackLeaveContinuousReaderOnOriginalPage() {
        setup(false, false) { i,_ ->
            if (i == 1) { held.await(10,TimeUnit.SECONDS); "$left,$right" } else ""
        }
        ui.waitUntil(6000) { captures.isNotEmpty() }
        click("下一格")
        visible(hasText("未识别到画格，显示整页"))
        held.countDown()
        waitFor(hasText("第 3 页")).assertIsDisplayed()
        ControllerInput.press(KeyEvent.KEYCODE_BACK)
        ui.waitUntil(5000) { ui.onAllNodesWithTag("panel_guide").fetchSemanticsNodes().isEmpty() }
        ui.tapReaderCenterAndShowControls()
        ui.onNodeWithTag("reader_progress_label").assertTextContains("原第3页", substring = true)
        assertTrue(captures.all { it.first == "ltr" })
    }

    @Test fun realEndpointRetainsPanelPixelsAndReversesOnlyWithinRows() {
        val qa = File(ctx.cacheDir,"panels029")
        val samples = listOf("python.png","mom.png","compiling.png").map { File(qa,it) }
        assumeTrue("需在 QA 私有缓存放入三张测试页", samples.all(File::isFile))
        val book = SelfTestComic()
        book.create()
        val gw = EngineGateway(ctx)
        try {
            val dir = File(ctx.filesDir,"runtime/manga/downloads/${book.sourceKey}/${book.comicIdValue}/${SelfTestComic.CH1_ID}")
            for ((i,file) in samples.withIndex()) {
                File(dir,"000${i}.jpg").delete()
                file.copyTo(File(dir,"000${i}.png"))
            }
            val ep = (runBlocking { gw.connect() } as EngineState.Ready).endpoint
            loader = engineImageLoader(ctx,ep)
            ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(horizontalPaging = true, wideSpreads = true, mangaPrefetchPages = 0))
            fun raster(): List<Int> {
                val image = ui.onNodeWithTag("panel_pixels").captureToImage().asAndroidBitmap()
                val small = Bitmap.createScaledBitmap(image,64,64,true)
                val pixels = IntArray(64*64)
                small.getPixels(pixels,0,64,0,0,64,64)
                return pixels.toList()
            }
            fun read(direction: String): List<List<Int>> {
                ReaderPrefs.setBookDirection(ctx,book.sourceKey,book.comicIdValue,direction)
                ui.activityRule.scenario.onActivity { it.setContent { MaterialTheme {
                    androidx.compose.runtime.key(direction) {
                        MangaReaderScreen(gw,ep,book.sourceKey,book.comicIdValue,0,1,loader,{},localCatalog=true)
                    }
                } } }
                waitFor(hasContentDescription("第 1 页"))
                ui.tapReaderCenterAndShowControls()
                guide()
                val crops = mutableListOf<List<Int>>()
                for (page in 1..2) for (i in 1..4) {
                    position(page,i,4)
                    crops.add(raster())
                    click("下一格")
                }
                visible(hasText("未识别到画格，显示整页"))
                waitFor(hasText("第 3 页")).assertIsDisplayed()
                crops.add(raster())
                click("返回整页")
                return crops
            }
            val leftFirst = read("ltr")
            assertEquals(9,leftFirst.distinct().size)
            val rightFirst = read("rtl")
            assertEquals(listOf(0,3,2,1,7,6,5,4,8).map(leftFirst::get),rightFirst)
        } finally { gw.close(); book.cleanup() }
    }

    @Test fun actualDiskPixelsAndSharedDetectorWithoutHttp() {
        val book = SelfTestComic()
        book.create()
        try {
            val dir = File(ctx.filesDir,"runtime/manga/downloads/${book.sourceKey}/${book.comicIdValue}/${SelfTestComic.CH1_ID}")
            File(dir,"0000.jpg").writeBytes(spread(false))
            File(dir,"0001.jpg").writeBytes(spread(true))
            loader = ImageLoader.Builder(ctx).build()
            val manifest = File(dir.parentFile!!, "_info.json")
            manifest.writeText(org.json.JSONObject(manifest.readText()).put("page_direction", "rtl").toString())
            ReaderPrefs.setBookDirection(ctx,book.sourceKey,book.comicIdValue,"auto")
            ui.activityRule.scenario.onActivity { it.setContent { MaterialTheme {
                OfflineMangaReaderScreen(book.sourceKey,book.comicIdValue,loader) {}
            } } }
            waitFor(hasContentDescription("0000.jpg"))
            ui.openMangaReaderTools(); guide()
            position(1,1); centerPixel(blue)
            visible(hasText("下一格") and hasClickAction())
            captureSynthetic("guide-rtl")
            ui.onNodeWithTag("panel_pixels").performTouchInput { swipeRight() }
            position(1,2); centerPixel(red)
            click("下一格")
            visible(hasText("未识别到画格，显示整页"))
            visible(hasText("上一格") and hasClickAction())
            captureSynthetic("guide-full-page")
            click("返回整页")
            visible(hasContentDescription("0001.jpg"))
            ui.waitUntil(5000) { WidgetDiskReading.latest(OfflineStore.runtimeDir(ctx))?.let {
                it.key == "${book.sourceKey}:${book.comicIdValue}" && it.record.optString("pos").endsWith("P2")
            } == true }
            ui.openMangaReaderTools(); guide()
            visible(hasText("未识别到画格，显示整页"))
            visible(hasText("第 2 页"))
            click("上一格"); position(1,2); centerPixel(red)
            click("返回整页")
        } finally { book.cleanup() }
    }
}
