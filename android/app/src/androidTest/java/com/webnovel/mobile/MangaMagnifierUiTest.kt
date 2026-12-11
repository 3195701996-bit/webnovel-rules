package com.webnovel.mobile

import android.app.Instrumentation
import android.content.Context
import android.content.ContextWrapper
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.net.ConnectivityManager
import android.os.Bundle
import android.graphics.drawable.BitmapDrawable
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.*
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.PixelMap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.toSize
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import coil.disk.DiskCache
import coil.intercept.Interceptor
import coil.decode.DataSource
import coil.request.CachePolicy
import coil.request.ErrorResult
import coil.request.ImageRequest
import coil.request.SuccessResult
import coil.size.Size
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.abs
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test

@OptIn(ExperimentalTestApi::class)
class MangaMagnifierUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val id = "lens-survey-${UUID.randomUUID()}"
    private val water = Color.rgb(24, 108, 172)
    private val land = Color.rgb(205, 143, 47)
    private val ridge = Color.rgb(144, 64, 124)
    private lateinit var fixture: MangaPrefetchFixture
    private lateinit var gateway: EngineGateway
    private lateinit var loader: ImageLoader
    private lateinit var ctx: Context
    private lateinit var folder: File
    @Volatile private var decodedWidth = 0
    private var loaderTemplate: ImageLoader? = null
    private var realSurveyCreated = false
    @Volatile private var imageFailure: Throwable? = null
    private var tag = ""
    private val pages get() = ui.onNodeWithTag(tag)
    private val lens get() = ui.onNodeWithTag("manga_magnifier_lens")

    // Each quadrant and the narrow staff graduations have known source coordinates.
    private fun surveySheet(sheet: Int): ByteArray {
        val bitmap = Bitmap.createBitmap(2048, 2048, Bitmap.Config.ARGB_8888)
        val c = Canvas(bitmap)
        val pen = Paint()
        c.drawColor(if (sheet == 0) water else ridge)
        pen.color = land
        c.drawRect(1024f, 0f, 2048f, 2048f, pen)
        pen.color = Color.WHITE
        c.drawRect(0f, 1392f, 2048f, 1824f, pen)
        pen.color = Color.rgb(180, 25, 0)
        for (x in 0 until 2048 step 8) c.drawRect(x.toFloat(), 1392f, x + 4f, 1824f, pen)
        pen.textSize = 62f
        c.drawText("Survey ${sheet + 1} / shoreline and staff", 80f, 180f, pen)
        return ByteArrayOutputStream().use {
            check(bitmap.compress(Bitmap.CompressFormat.JPEG, 100, it))
            bitmap.recycle()
            it.toByteArray()
        }
    }

    @Before fun setUp() {
        assertEquals("专用模拟器", "1", ProcessBuilder("getprop", "ro.kernel.qemu").start()
            .inputStream.bufferedReader().use { it.readText().trim() })
        val app = ui.activity
        folder = File(app.cacheDir, id)
        ctx = object : ContextWrapper(app) {
            override fun getFilesDir(): File = folder
            override fun getSharedPreferences(name: String, mode: Int) =
                app.getSharedPreferences("$id-$name", mode)
        }
        val charts = listOf(surveySheet(0), surveySheet(1))
        fixture = MangaPrefetchFixture { charts[it % 2] }
        val chapter = File(folder, "runtime/manga/downloads/local_cbz/survey/stations")
        check(chapter.mkdirs())
        charts.forEachIndexed { index, bytes -> File(chapter, "000$index.jpg").writeBytes(bytes) }
        gateway = EngineGateway(ctx)
    }

    @After fun tearDown() {
        if (::fixture.isInitialized) fixture.releasePage.countDown()
        ui.activityRule.scenario.close()
        if (::loader.isInitialized) releaseEngineImageLoader(loader)
        loaderTemplate?.let(::releaseEngineImageLoader)
        if (::gateway.isInitialized) gateway.close()
        if (::fixture.isInitialized) fixture.close()
        if (realSurveyCreated) {
            MangaReadCache.invalidate("mangadex", id)
            SelfTestComic("mangadex", id).cleanupFixtureOnly()
        }
        if (::folder.isInitialized) folder.deleteRecursively()
        // Only the isolated reader_prefs file is written by mount().
        if (::ctx.isInitialized) ctx.applicationContext.deleteSharedPreferences("$id-reader_prefs")
    }

    private fun mount(paged: Boolean, wide: Boolean = false, offline: Boolean = false, cacheOriginal: Boolean = false,
                      decodeEdge: Int = 128) {
        tag = if (offline) "offline_manga_pages" else if (paged) "manga_pager" else "manga_pages"
        ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(horizontalPaging = paged, wideSpreads = wide,
            mangaPrefetchPages = 0))
        ReaderPrefs.setBookDirection(ctx, fixture.source, fixture.book, if (wide) "rtl" else "ltr")
        // Control the real decode dimensions independently of the emulator resolution.
        val disk = if (cacheOriginal) DiskCache.Builder().directory(File(folder, "coil")).build() else null
        val template = engineImageLoader(ctx, fixture.endpoint)
        loaderTemplate = template
        loader = template.newBuilder().diskCache(disk).allowHardware(false).components {
            add(Interceptor { chain ->
                val result = chain.withSize(Size(decodeEdge, decodeEdge)).proceed(chain.request)
                if (result is SuccessResult) decodedWidth = (result.drawable as BitmapDrawable).bitmap.width
                if (result is ErrorResult) imageFailure = result.throwable
                result
            })
        }.build()
        ui.setContent {
            BoxWithConstraints(Modifier.fillMaxSize()) {
                val widthDp = if (wide) 800 else 360
                // Exercise the actual layout constraints as well as the configuration breakpoint.
                val heightDp = if (wide) 480 else 680
                val density = Density(minOf(constraints.maxWidth.toFloat() / widthDp,
                    constraints.maxHeight.toFloat() / heightDp))
                val config = Configuration(LocalConfiguration.current).apply { screenWidthDp = widthDp }
                CompositionLocalProvider(LocalDensity provides density, LocalConfiguration provides config,
                    LocalContext provides ctx) {
                    Box(Modifier.size(widthDp.dp, heightDp.dp)
                        .consumeWindowInsets(WindowInsets.safeDrawing)) {
                        MaterialTheme {
                            if (offline) OfflineMangaReaderScreen("local_cbz", "survey", loader, onBack = {})
                            else MangaReaderScreen(gateway, fixture.endpoint, fixture.source, fixture.book, 0, 1,
                                loader, {}, localCatalog = true)
                        }
                    }
                }
            }
        }
        try {
            ui.waitUntil(15_000) { decodedWidth > 0 && ui.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty() }
        } catch (timeout: ComposeTimeoutException) {
            throw AssertionError("等待测绘图幅超时：已解码宽度=$decodedWidth，回环收到的页码=${fixture.imagePages("a")}，Coil=$imageFailure", timeout)
        }
        assertEquals("Coil 实际解码的图幅宽度", decodeEdge, decodedWidth)
        ui.mainClock.autoAdvance = false
        advance(64)
    }

    private fun advance(ms: Long) { ui.mainClock.advanceTimeBy(ms); ui.waitForIdle() }

    private fun controls() {
        pages.performTouchInput { click(center) }
        advance(450)
        ui.onNodeWithTag("reader_progress_label").assertExists()
    }

    private fun enable(offline: Boolean = false) {
        ui.openMangaReaderTools()
        ui.onNodeWithText("长按放大镜 · 关").performScrollTo().performClick()
        advance(64)
    }

    // Report coordinates relative to the reader, including clipped-off parts of a scrolling page.
    private fun image(page: Int, paged: Boolean, offline: Boolean = false): Rect {
        val desc = if (offline) "000${page - 1}.jpg" else "第 $page 页"
        val node = ui.onNodeWithContentDescription(desc, useUnmergedTree = true).fetchSemanticsNode()
        val slot = Rect(node.positionInRoot - pages.fetchSemanticsNode().positionInRoot, node.size.toSize())
        if (!paged) return slot
        val side = minOf(slot.width, slot.height)
        return Rect(slot.center - Offset(side, side) / 2f, androidx.compose.ui.geometry.Size(side, side))
    }

    private fun begin(at: Offset) {
        pages.performTouchInput { down(at) }
        advance(android.view.ViewConfiguration.getLongPressTimeout().toLong() + 100)
        lens.assertExists()
    }

    private fun move(at: Offset) { pages.performTouchInput { moveTo(at) }; advance(48) }
    private fun release() {
        pages.performTouchInput { up() }
        advance(450)
        lens.assertDoesNotExist()
        ui.onNodeWithTag("reader_progress_label").assertDoesNotExist()
    }

    private fun colorAt(map: PixelMap, x: Float, y: Float) =
        map[x.toInt().coerceIn(0, map.width - 1), y.toInt().coerceIn(0, map.height - 1)].toArgb()

    private fun closeColor(expected: Int, actual: Int) =
        listOf(0, 8, 16).all { abs((expected shr it and 255) - (actual shr it and 255)) < 12 }

    private fun assertColor(expected: Int, actual: Int) {
        assertTrue("expected %08x, saw %08x".format(expected, actual), closeColor(expected, actual))
    }

    private fun centerColor(): Int {
        val p = lens.captureToImage().toPixelMap()
        return colorAt(p, p.width / 2f, p.height / 2f)
    }

    @Test fun phonePagerMagnifiesPixelsAndReleasesOnCentralHotZoneWithoutTurning() {
        mount(paged = true)
        // Default edge tap still turns a page; an ordinary center tap still opens controls.
        pages.performTouchInput { click(Offset(width * .85f, height / 2f)) }
        advance(600)
        controls()
        ui.onNodeWithTag("reader_progress_label").assertTextContains("2/24页", substring = true)
        ui.openMangaReaderTools()
        ui.onNodeWithText("长按放大镜 · 关").performScrollTo().performClick()
        advance(64)
        val page = image(2, paged = true)
        val delta = page.width * .025f
        val at = page.center - Offset(delta, 0f)
        val before = pages.captureToImage().toPixelMap()
        assertColor(land, colorAt(before, at.x + 1.6f * delta, at.y))
        begin(at)
        val enlarged = lens.captureToImage().toPixelMap()
        val outside = Offset(page.left + page.width * .1f, page.bottom - 4f)
        assertEquals(colorAt(before, outside.x, outside.y),
            colorAt(pages.captureToImage().toPixelMap(), outside.x, outside.y))
        assertColor(ridge, colorAt(enlarged, enlarged.width / 2f + 1.6f * delta, enlarged.height / 2f))
        assertColor(land, colorAt(enlarged, enlarged.width / 2f + 3.6f * delta, enlarged.height / 2f))
        move(Offset(page.right - 2, page.top + 3))
        assertColor(land, centerColor())
        move(page.center)
        release()
        assertColor(land, colorAt(pages.captureToImage().toPixelMap(), at.x + 1.6f * delta, at.y))
        controls()
        ui.onNodeWithTag("reader_progress_label").assertTextContains("2/24页", substring = true)
    }

    @Test fun nativeSizePageRejectsLetterboxAndStationaryCenterReleaseKeepsControlsHidden() {
        mount(paged = true, decodeEdge = 2048)
        enable()
        val sheet = image(1, paged = true)
        assertTrue(sheet.top > 4f)
        pages.performTouchInput { down(Offset(sheet.center.x, sheet.top / 2f)) }
        advance(android.view.ViewConfiguration.getLongPressTimeout().toLong() + 100)
        lens.assertDoesNotExist()
        pages.performTouchInput { up() }
        advance(450)
        val at = sheet.center - Offset(sheet.width * .025f, 0f)
        begin(at)
        assertColor(water, centerColor())
        release()
        assertEquals(sheet, image(1, paged = true))
    }

    @Test fun quickDoubleTapKeepsWholePageZoomWhenLensIsEnabled() {
        mount(paged = false)
        enable()
        pages.performTouchInput { doubleClick(center) }
        advance(450)
        lens.assertDoesNotExist()
        controls()
        ui.onNodeWithText("复位").assertExists()
        ui.openMangaReaderTools()
        ui.onNodeWithText("长按放大镜 · 开").performScrollTo().performClick()
        advance(64)
        pages.performTouchInput { doubleClick(center) }
        advance(450)
        controls()
        ui.onNodeWithText("放大").assertExists()
        ui.openMangaReaderTools()
        ui.onNodeWithText("长按放大镜 · 关").assertExists()
    }

    @Test fun wideRightOpeningSpreadSwitchesSourceWhileHeldAndKeepsBothPages() {
        mount(paged = true, wide = true)
        enable()
        val right = image(1, paged = true)
        val left = image(2, paged = true)
        assertTrue(left.center.x < right.center.x)
        begin(Offset(right.left + right.width * .25f, right.center.y))
        assertColor(water, centerColor())
        move(Offset(left.left + left.width * .25f, left.center.y))
        assertColor(ridge, centerColor())
        move(Offset(left.left + 2f, left.bottom - 2f))
        assertColor(ridge, centerColor())
        release()
        assertEquals(right, image(1, paged = true))
        assertEquals(left, image(2, paged = true))
    }

    @Test fun continuousDragStaysAtScrolledOffsetAndQuickSwipeStillScrolls() {
        mount(paged = false)
        enable()
        val axis = pages.fetchSemanticsNode().config[SemanticsProperties.VerticalScrollAxisRange]
        pages.performTouchInput { swipeUp() }
        advance(1500)
        val view = pages.fetchSemanticsNode().size
        // The fling can leave several HTTP decodes pending. Locate a real survey station in a
        // visible page using its unclipped bounds and check its pixels before pressing it.
        var at = Offset.Zero
        var expected = 0
        ui.waitUntil(10_000) {
            advance(32)
            val origin = pages.fetchSemanticsNode().positionInRoot
            val sheets = ui.onAllNodes(hasContentDescription("第 ", substring = true), useUnmergedTree = true)
                .fetchSemanticsNodes()
            val snapshot = pages.captureToImage().toPixelMap()
            sheets.any { sheet ->
                val number = sheet.config[SemanticsProperties.ContentDescription].single()
                    .removePrefix("第 ").removeSuffix(" 页").toInt()
                val left = if (number % 2 == 1) water else ridge
                val top = sheet.positionInRoot.y - origin.y
                val station = listOf(.25f, .5f, .63f, .94f).map { top + it * sheet.size.height }
                    .firstOrNull { it in 5f..(view.height - 5f) } ?: return@any false
                at = Offset(view.width * .22f, station)
                expected = left
                closeColor(left, colorAt(snapshot, at.x, at.y)) &&
                    closeColor(land, colorAt(snapshot, view.width * .78f, at.y))
            }
        }
        val saved = ui.runOnIdle { axis.value() }
        assertTrue(saved > 0)
        begin(at)
        assertColor(expected, centerColor())
        move(Offset(view.width * .78f, at.y))
        assertColor(land, centerColor())
        move(Offset(view.width / 2f, view.height / 2f))
        release()
        assertEquals(saved, ui.runOnIdle { axis.value() }, 0f)
        controls()
    }

    @Test fun pressStartingOnPlaceholderUsesPageDecodedBeforeLongPressTimeout() {
        fixture.holdPage = 1
        mount(paged = false)
        enable()
        val view = pages.fetchSemanticsNode().size
        val at = Offset(view.width * .23f, view.width * .25f)
        val before = pages.captureToImage().toPixelMap()
        assertFalse(closeColor(water, colorAt(before, at.x, at.y)))
        pages.performTouchInput { down(at) }
        fixture.releasePage.countDown()
        ui.waitUntil(5_000) {
            advance(16)
            closeColor(water, colorAt(pages.captureToImage().toPixelMap(), at.x, at.y))
        }
        advance(android.view.ViewConfiguration.getLongPressTimeout().toLong() + 100)
        lens.assertExists()
        assertColor(water, centerColor())
        release()
    }

    @Test fun downloadedSurveyUsesProductionLoaderAndAuthenticatedImagePort() {
        val app = ctx.applicationContext
        val dir = File(app.filesDir, "runtime/manga/downloads/mangadex/$id")
        val chapter = File(dir, "stations")
        check(chapter.mkdirs())
        realSurveyCreated = true
        File(folder, "runtime/manga/downloads/local_cbz/survey/stations/0000.jpg").copyTo(File(chapter, "0000.jpg"))
        val chapters = JSONArray().put(JSONObject().put("id", "stations").put("name", "岸线复测").put("download_page_count", 1))
        File(dir, "_info.json").writeText(JSONObject().put("title", "岸线测绘工作手记").put("source", "mangadex")
            .put("comic_id", id).put("chapters", chapters).toString())
        val ready = runBlocking { gateway.connect() } as? EngineState.Ready ?: error("本机引擎未就绪")
        val ep = ready.endpoint
        loader = engineImageLoader(app, ep)
        // Even a stale remote manifest entry must use the downloaded-only engine route.
        val remote = MangaPageEntry("https://survey.invalid/stations.jpg", local = false, lazy = false)
        val url = resolveMangaPageUrl(ep.imagePort, "mangadex", id, "stations", remote, 0, 0, localCatalog = true)
        assertEquals("${ep.imageOrigin}/api/manga/mangadex/$id/chapter/stations/img/0?catalog=local", url)
        val request = ImageRequest.Builder(app).data(url).size(128).allowHardware(false)
            .memoryCachePolicy(CachePolicy.DISABLED).diskCachePolicy(CachePolicy.DISABLED).build()
        val offline = app.getSystemService(ConnectivityManager::class.java).activeNetwork == null
        // Change just the observer. Both requests use the same HTTP client, engine credentials,
        // original file, cache policies and image port. Neither request can prime the reader.
        if (offline) {
            val control = loader.newBuilder().networkObserverEnabled(true).build()
            try {
                val result = runBlocking { control.execute(request) } as? ErrorResult
                assertTrue("Coil 观察器在断网时应拒绝冷缓存请求: ${result?.throwable}",
                    (result?.throwable as? coil.network.HttpException)?.response?.code == 504)
            } finally {
                control.shutdown()
            }
        }
        val actual = runBlocking { loader.execute(request) }
        assertTrue("正式加载器取图失败: ${(actual as? ErrorResult)?.throwable}", actual is SuccessResult)
        assertEquals(DataSource.NETWORK, (actual as SuccessResult).dataSource)
        assertColor(water, (actual.drawable as BitmapDrawable).bitmap.getPixel(32, 32))

        val cacheOnly = request.newBuilder().data(remote.url).networkCachePolicy(CachePolicy.DISABLED).build()
        val remoteMiss = runBlocking { loader.execute(cacheOnly) } as? ErrorResult
        assertEquals("外部地址的显式离线策略必须阻止冷缓存请求", 504,
            (remoteMiss?.throwable as? coil.network.HttpException)?.response?.code)

        // Mount the reader with the unchanged production loader. Sample both survey colors from
        // the rendered page, then inspect one with the lens (no test decoder or file:// shortcut).
        ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(horizontalPaging = true, wideSpreads = false))
        tag = "manga_pager"
        ui.setContent {
            CompositionLocalProvider(LocalContext provides ctx) {
                MaterialTheme {
                    MangaReaderScreen(gateway, ep, "mangadex", id, 0, 1, loader, {},
                        startChapterId = "stations", localCatalog = true)
                }
            }
        }
        ui.waitUntil(30_000) {
            ui.onAllNodesWithContentDescription("第 1 页", useUnmergedTree = true).fetchSemanticsNodes().isNotEmpty()
        }
        ui.mainClock.autoAdvance = false
        enable()
        val page = image(1, paged = true)
        val station = Offset(page.left + page.width * .25f, page.center.y)
        val pixels = pages.captureToImage().toPixelMap()
        assertColor(water, colorAt(pixels, station.x, station.y))
        assertColor(land, colorAt(pixels, page.right - page.width * .25f, station.y))
        begin(station)
        assertColor(water, centerColor())
        release()
        InstrumentationRegistry.getInstrumentation().sendStatus(2, Bundle().apply {
            putString(Instrumentation.REPORT_KEY_STREAMRESULT,
                "Survey: defaultNetwork=${if (offline) "none" else "present"}; observerControl=${if (offline) "504" else "skipped"}; " +
                    "production=${actual.dataSource}; localCatalog=loopback; externalCacheOnly=504; reader/lens pixels verified\n")
        })
    }

    @Test fun offlineLensRestoresFineSurveyGraduationsAbsentFromCoilPreview() = verifyOriginal(offline = true)

    @Test fun httpDiskSnapshotRestoresFineGraduationsWithoutAnotherRequest() = verifyOriginal(offline = false)

    @Test fun invertedLensPreservesColorThroughOriginalTileDecode() = verifyOriginal(offline = true, invert = true)

    @Test fun bluePigmentCoversFineMarksFromOriginalRegion() {
        mount(paged = false, offline = true)
        ui.openMangaReaderTools()
        ui.onNodeWithTag("manga_image_settings").performScrollTo().performClick()
        advance(300)
        ui.onNodeWithText("蓝晒").performScrollTo().performClick()
        ui.onNodeWithText("完成").performClick()
        advance(300)
        enable(offline = true)
        val sheet = image(1, paged = false, offline = true)
        begin(Offset(sheet.center.x, sheet.top + .78f * sheet.height))
        ui.waitUntil(10000) {
            advance(32)
            val tile = lens.captureToImage().toPixelMap()
            val marks = (-18..18).map { colorAt(tile, tile.width / 2f + it, tile.height / 2f) }
            marks.any { closeColor(Color.rgb(20,53,92), it) } && marks.any { closeColor(Color.rgb(246,241,223), it) }
        }
        release()
    }

    private fun verifyOriginal(offline: Boolean, invert: Boolean = false) {
        ReaderPrefs.setMangaImageSettings(ctx, MangaImageSettings(inverted = invert))
        mount(paged = false, offline = offline, cacheOriginal = !offline)
        enable(offline)
        val requestsBefore = fixture.imagePages("a").count { it == 1 }
        val sheet = image(1, paged = false, offline = offline)
        val at = Offset(sheet.center.x, sheet.top + .78f * sheet.height)
        if (invert) {
            val solid = Offset(sheet.left + .25f * sheet.width, sheet.top + .45f * sheet.height)
            val invertedWater = Color.rgb(255 - Color.red(water), 255 - Color.green(water), 255 - Color.blue(water))
            assertColor(invertedWater, colorAt(pages.captureToImage().toPixelMap(), solid.x, solid.y))
            begin(solid)
            assertColor(invertedWater, centerColor())
            release()
        }
        val preview = pages.captureToImage().toPixelMap()
        assertTrue("刻度带应在视口内", at.y in 0f..(preview.height - 1f))
        fun contrast(map: PixelMap, x: Float, y: Float): Int {
            val values = (-18..18).map { colorAt(map, x + it, y) and 255 }
            return values.max() - values.min()
        }
        assertTrue("低分辨率预览中的细刻度应已消失", contrast(preview, at.x, at.y) < 40)
        begin(at)
        ui.waitUntil(10_000) {
            advance(32)
            val detail = lens.captureToImage().toPixelMap()
            contrast(detail, detail.width / 2f, detail.height / 2f) > 150
        }
        if (invert) {
            val tile = lens.captureToImage().toPixelMap()
            // The fine red marks disappear in Coil's low-resolution preview. A cyan
            // mark here proves the original-resolution bitmap is filtered too.
            val cyan = Color.rgb(75, 230, 255)
            assertTrue("高清刻度应显示为负片色", (-18..18).any { dx ->
                closeColor(cyan, colorAt(tile, tile.width / 2f + dx, tile.height / 2f))
            })
        }
        release()
        assertTrue(contrast(pages.captureToImage().toPixelMap(), at.x, at.y) < 40)
        assertEquals(requestsBefore, fixture.imagePages("a").count { it == 1 })
    }
}
