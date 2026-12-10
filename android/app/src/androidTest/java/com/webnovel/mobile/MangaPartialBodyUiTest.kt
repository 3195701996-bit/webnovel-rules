package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import coil.decode.DataSource
import coil.disk.DiskCache
import coil.request.CachePolicy
import coil.request.ImageRequest
import coil.request.SuccessResult
import kotlinx.coroutines.runBlocking
import java.io.ByteArrayOutputStream
import java.util.concurrent.TimeUnit
import okhttp3.OkHttpClient
import org.junit.After
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class MangaPartialBodyUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val context get() = ui.activity.applicationContext
    private val fixture = MangaPrefetchFixture(onlineOnly = true)
    private var loader: ImageLoader? = null
    private var previous: ReaderPrefs? = null

    private fun plate(color: Int): ByteArray {
        val bitmap = Bitmap.createBitmap(800, 1200, Bitmap.Config.ARGB_8888)
        return try {
            bitmap.eraseColor(color)
            ByteArrayOutputStream().use { bytes ->
                check(bitmap.compress(Bitmap.CompressFormat.JPEG, 95, bytes))
                bytes.toByteArray()
            }
        } finally { bitmap.recycle() }
    }

    private fun mount(paged: Boolean) {
        check(context.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        previous = ReaderPrefs.load(context)
        context.getSharedPreferences("reader_prefs", Context.MODE_PRIVATE).edit()
            .putInt("manga_prefetch_pages", 0).putBoolean("manga_paged", paged)
            .putBoolean("manga_wide_spreads", false).commit()
        fixture.holdBodyPage = 9
        fixture.jpeg = plate(Color.RED)
        val images = ImageLoader.Builder(context).diskCache(null).networkObserverEnabled(false)
            .okHttpClient(OkHttpClient.Builder().addInterceptor(MangaImageBodyCancellation)
                .readTimeout(0, TimeUnit.SECONDS).build()).build()
        loader = images
        ui.setContent {
            MaterialTheme {
                MangaReaderScreen(EngineGateway(context), fixture.endpoint, fixture.source, fixture.book, 0, 1,
                    images, {}, localCatalog = false)
            }
        }
        ui.waitUntil(8_000) { ui.onAllNodesWithTag(if (paged) "manga_pager" else "manga_pages").fetchSemanticsNodes().isNotEmpty() }
    }

    private fun seek(page: Int, paged: Boolean) {
        if (ui.onAllNodesWithTag("reader_progress_slider").fetchSemanticsNodes().isEmpty())
            ui.onNodeWithTag(if (paged) "manga_pager" else "manga_pages").performTouchInput { click(center) }
        ui.waitUntil(5_000) { ui.onAllNodesWithTag("reader_progress_slider").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag("reader_progress_slider").performSemanticsAction(SemanticsActions.SetProgress) { assertTrue(it((page - 1).toFloat())) }
    }

    private fun decodedPixel(page: Int, channel: Int) {
        ui.waitUntil(8_000) {
            val node = ui.onAllNodesWithContentDescription("第 $page 页", useUnmergedTree = true).fetchSemanticsNodes().firstOrNull()
                ?: return@waitUntil false
            val bounds = node.boundsInRoot
            if (bounds.width <= 0 || bounds.height <= 0) return@waitUntil false
            val bitmap = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot() ?: return@waitUntil false
            try {
                val pixel = bitmap.getPixel(bounds.center.x.toInt().coerceIn(0, bitmap.width - 1), bounds.center.y.toInt().coerceIn(0, bitmap.height - 1))
                val channels = listOf(Color.red(pixel), Color.green(pixel), Color.blue(pixel))
                channels[channel] > 220 && channels.filterIndexed { index, _ -> index != channel }.all { it < 40 }
            } finally { bitmap.recycle() }
        }
    }

    private fun verify(paged: Boolean) {
        mount(paged)
        seek(9, paged)
        ui.waitUntil("partial body received; requests=${fixture.requests}", 8_000) { fixture.bodyPrefixSent.count == 0L }
        fixture.bodyEvent("seek away requested")
        fixture.jpeg = plate(Color.GREEN)
        seek(19, paged)
        ui.waitUntil("Coil closes old socket before tail release", 8_000) { fixture.bodyPeerClosed.count == 0L }
        decodedPixel(19, 1)
        fixture.bodyEvent("new page 19 decoded green")
        fixture.jpeg = plate(Color.BLUE)
        seek(9, paged)
        decodedPixel(9, 2)
        fixture.bodyEvent("returned page 9 decoded blue")
        fixture.releaseBody.countDown()
        assertTrue(fixture.bodyFinished.await(5, TimeUnit.SECONDS))
        ui.waitForIdle()
        decodedPixel(9, 2)
        assertEquals(2, fixture.imagePages("a").count { it == 9 })
        assertTrue(fixture.imagePages("b").isEmpty())
        assertEquals("0", fixture.manifests("a").single().getQueryParameter("prefetch"))
        println("PARTIAL_BODY $paged ${fixture.bodyEvents}")
    }

    @Test fun pagedSeekAwayAndBackKeepsTheFreshDecodedPage() = verify(true)
    @Test fun scrollSeekAwayAndBackKeepsTheFreshDecodedPage() = verify(false)

    @OptIn(coil.annotation.ExperimentalCoilApi::class)
    @Test fun decodedDiskCacheRemainsReadableWithoutTheServer() = runBlocking {
        check(context.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val directory = java.io.File(context.cacheDir, "body-cache-" + java.util.UUID.randomUUID()).apply { mkdirs() }
        val cache = DiskCache.Builder().directory(directory).maxSizeBytes(8L * 1024 * 1024).build()
        fixture.jpeg = plate(Color.BLUE)
        val images = ImageLoader.Builder(context).diskCache(cache).networkObserverEnabled(false)
            .okHttpClient(OkHttpClient.Builder().addInterceptor(MangaImageBodyCancellation).build()).build()
        loader = images
        try {
            val url = "http://127.0.0.1:${fixture.endpoint.port}${fixture.root}/chapter/a/img/0"
            val request = ImageRequest.Builder(context).data(url).allowHardware(false)
                .fetcherFactory(MangaImageBodyFetcher).memoryCachePolicy(CachePolicy.DISABLED).build()
            val first = images.execute(request)
            assertTrue(first.toString(), first is SuccessResult)
            assertEquals(1, fixture.imagePages("a").size)
            fixture.close()
            val offline = images.execute(request.newBuilder().networkCachePolicy(CachePolicy.DISABLED).build())
            assertTrue(offline.toString(), offline is SuccessResult)
            assertEquals(DataSource.DISK, (offline as SuccessResult).dataSource)
            val bitmap = (offline.drawable as android.graphics.drawable.BitmapDrawable).bitmap
            assertTrue(Color.blue(bitmap.getPixel(20, 20)) > 220)
            assertEquals(1, fixture.imagePages("a").size)
        } finally {
            images.shutdown()
            cache.clear()
            directory.deleteRecursively()
        }
    }

    @After fun close() {
        fixture.releaseBody.countDown()
        loader?.shutdown()
        fixture.close()
        previous?.let { ReaderPrefs.save(context, it) }
    }
}
