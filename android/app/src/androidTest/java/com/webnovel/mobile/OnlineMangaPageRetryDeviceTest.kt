package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.os.SystemClock
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import kotlin.math.abs
import java.io.ByteArrayOutputStream
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean

/** Full online catalog and real HTTP through EngineGateway and Coil, with only loopback artwork. */
class OnlineMangaPageRetryDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".jmretryqa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderOnlinePageRetry")
        }
    }
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    private val prefs = ReaderPrefs.load(ctx)
    private val colors = listOf(Color.rgb(37, 140, 121), Color.rgb(202, 97, 62))
    private fun chart(color: Int): ByteArray {
        val bitmap = Bitmap.createBitmap(480, 160, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bitmap)
        canvas.drawColor(color)
        canvas.drawCircle(40f, 40f, 20f, Paint().apply { this.color = Color.WHITE })
        return ByteArrayOutputStream().use { out ->
            bitmap.compress(Bitmap.CompressFormat.JPEG, 96, out)
            bitmap.recycle()
            out.toByteArray()
        }
    }
    private val pages = colors.map(::chart)
    private val source = MangaPrefetchFixture("jm", UUID.randomUUID().toString(), 2, true) { pages[it] }
    private val gateway = EngineGateway(ctx)
    private val loader = engineImageLoader(ctx, source.endpoint)

    @After fun close() {
        ui.activityRule.scenario.close()
        releaseEngineImageLoader(loader)
        gateway.close()
        source.close()
        ReaderPrefs.save(ctx, prefs)
    }

    private fun open(paged: Boolean) {
        ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = paged, wideSpreads = false, mangaPrefetchPages = 0))
        ui.setContent {
            MaterialTheme {
                var target by remember { mutableStateOf<Triple<Int, Int, String>?>(null) }
                val entry = target
                if (entry == null) {
                    MangaDetailScreen(gateway, source.endpoint, source.source, source.book, loader, {},
                        onRead = { index, page, _, _, chapter, _ -> target = Triple(index, page, chapter) },
                        onSearchTag = {})
                } else MangaReaderScreen(gateway, source.endpoint, source.source, source.book,
                    entry.first, entry.second, loader, {}, startChapterId = entry.third)
            }
        }
        waitFor(hasTestTag("manga_read_primary")).performScrollTo().performClick()
    }

    private fun waitFor(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 20_000) {
            ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty()
        }
        return ui.onNode(matcher)
    }

    private fun rendered(page: Int) {
        val image = hasContentDescription("第 $page 页")
        ui.waitUntil("第 $page 页实际显示自绘图颜色", 15_000) {
            val node = ui.onAllNodes(image, useUnmergedTree = true).fetchSemanticsNodes().singleOrNull()
            if (node == null) false else {
                val pixels = ui.onNode(image, useUnmergedTree = true).captureToImage().toPixelMap()
                val actual = pixels[pixels.width / 2, pixels.height / 2].toArgb()
                val wanted = colors[page - 1]
                abs(Color.red(actual) - Color.red(wanted)) < 4 && abs(Color.green(actual) - Color.green(wanted)) < 4 &&
                    abs(Color.blue(actual) - Color.blue(wanted)) < 4
            }
        }
    }

    @Test fun manifestFailureRetriesManifestBeforeFetchingAnyPage() {
        source.failManifests.set(100)
        open(paged = true)
        waitFor(hasText("本话暂时取不到图片：HTTP 503", substring = true))
        assertTrue(source.imagePages("a").isEmpty())
        val requests = source.requests.size
        source.failManifests.set(0)
        waitFor(hasText("重试") and hasClickAction()).performClick()
        rendered(1)
        val after = source.requests.drop(requests)
        assertEquals(1, after.count { it.path == source.root + "/chapter/a/urls" })
        assertFalse(after.any { it.path == source.root })
        assertTrue(source.manifests("a").all { it.getQueryParameter("catalog") != "local" })
    }

    @Test fun scrollingRetriesOnlyFailedPageAndDisplaysRecoveredPixels() {
        val fail = AtomicBoolean(true)
        source.imageStatus = { if (it.path!!.endsWith("/1") && fail.get()) 503 else 200 }
        open(paged = false)
        rendered(1)
        waitFor(hasText("第 2 页加载失败", substring = true))
        val requests = source.requests.size
        fail.set(false)
        waitFor(hasTestTag("manga_page_retry_1")).performClick()
        rendered(2)
        rendered(1)
        assertEquals(listOf(2), source.imagePages("a", requests))
        val after = source.requests.drop(requests)
        assertFalse(after.any { it.path == source.root || it.path!!.endsWith("/urls") })
        assertTrue(after.any { it.path!!.endsWith("/img/1") && it.getQueryParameter("r") != null })
    }

    @Test fun persistentImageFailureStopsAfterTwoAutomaticRetriesThenManualRetryRecovers() {
        val fail = AtomicBoolean(true)
        source.imageStatus = { uri ->
            if (uri.path!!.endsWith("/0") && fail.get()) {
                SystemClock.sleep(180) // Allow the next HTTP request's loading state to be rendered.
                503
            } else 200
        }
        open(paged = true)
        waitFor(hasTestTag("manga_page_retry_0"))
        val path = source.root + "/chapter/a/img/0"
        fun attempts() = source.requests.filter { it.path == path }
        fun retries() = attempts().mapNotNull { it.getQueryParameter("r") }
        // Older readers may prefetch the initial URL as well. Only r=N comes from a retry.
        ui.waitUntil("结束自动重试或检测到额外请求", 25_000) {
            retries().contains("3") || retries().contains("2") &&
                ui.onAllNodesWithText("第 1 页加载失败").fetchSemanticsNodes().isNotEmpty()
        }
        SystemClock.sleep(3500) // A remounted error slot would schedule another 3 s retry.
        assertEquals("自动重试应止于 r=2，已请求 ${attempts()}", listOf("1", "2"), retries())
        fail.set(false)
        waitFor(hasTestTag("manga_page_retry_0")).performClick()
        rendered(1)
        assertEquals(listOf("1", "2", "3"), retries())
    }
}
