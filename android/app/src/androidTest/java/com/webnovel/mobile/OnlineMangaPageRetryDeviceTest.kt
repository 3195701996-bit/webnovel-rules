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
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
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

    private fun open(paged: Boolean, prefetch: Int = 0) {
        ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = paged, wideSpreads = false, mangaPrefetchPages = prefetch))
        ui.setContent {
            MaterialTheme {
                var target by remember { mutableStateOf<Triple<Int, Int, String>?>(null) }
                val entry = target
                if (entry == null) {
                    MangaDetailScreen(gateway, source.endpoint, source.source, source.book, loader, {},
                        onRead = { index, page, _, _, chapter, _ -> target = Triple(index, page, chapter) },
                        onSearchTag = {})
                } else MangaReaderScreen(gateway, source.endpoint, source.source, source.book,
                    entry.first, entry.second, loader, { target = null }, startChapterId = entry.third)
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
        waitFor(hasText("图片服务暂时不可用，可稍后再试。")).assertIsDisplayed()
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
        val times = CopyOnWriteArrayList<Long>()
        source.imageStatus = { uri ->
            if (uri.path!!.endsWith("/0") && fail.get()) {
                times += SystemClock.elapsedRealtime()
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
        assertTrue("无响应头时首次退避 $times", times[1] - times[0] in 3000L..5500L)
        assertTrue("无响应头时第二次退避 $times", times[2] - times[1] in 8000L..10500L)
        fail.set(false)
        waitFor(hasTestTag("manga_page_retry_0")).performClick()
        rendered(1)
        assertEquals(listOf("1", "2", "3"), retries())
    }

    @Test fun fiveSecondCooldownBlocksEarlyTapWhileOtherPageCanRecover() {
        val firstPageHits = CopyOnWriteArrayList<Long>()
        source.imageRetryAfter = { uri -> if (uri.path!!.endsWith("/0")) "5" else null }
        source.imageStatus = { uri ->
            if (uri.path!!.endsWith("/0")) firstPageHits += SystemClock.elapsedRealtime()
            if (uri.getQueryParameter("r") == null) 503 else 200
        }
        open(paged = false)
        val first = waitFor(hasTestTag("manga_page_retry_0") and !isEnabled())
        first.assertTextContains("秒后可重试", substring = true)
        first.performTouchInput { click() }
        waitFor(hasTestTag("manga_page_retry_1") and isEnabled()).performClick()
        rendered(2)
        rendered(1)
        android.util.Log.i("MangaRetryQA", "5s cooldown, actual intervals (ms): ${firstPageHits.zipWithNext { a, b -> b - a }}")
        assertEquals(2, firstPageHits.size)
        assertTrue("第 1 页冷却内回源 $firstPageHits", firstPageHits[1] - firstPageHits[0] >= 5000)
        assertEquals(listOf(2, 1), source.requests.filter { it.getQueryParameter("r") != null }
            .map { it.path!!.substringAfterLast('/').toInt() + 1 })
    }

    @Test fun successiveFailuresUpdateCooldownWithoutExtendingTwoAutomaticRetries() {
        val times = CopyOnWriteArrayList<Long>()
        source.imageRetryAfter = { uri ->
            when (uri.getQueryParameter("r")) {
                null -> "1"
                "1" -> "9"
                else -> "2"
            }
        }
        source.imageStatus = { uri ->
            if (uri.path!!.endsWith("/0")) times += SystemClock.elapsedRealtime()
            if (uri.getQueryParameter("r") == "3") 200 else 503
        }
        open(paged = true)
        val button = hasTestTag("manga_page_retry_0")
        waitFor(button and !isEnabled())
        ui.waitUntil("第二次自动重试返回新的冷却", 25_000) {
            times.size >= 3 && ui.onAllNodes(button and !isEnabled()).fetchSemanticsNodes().isNotEmpty()
        }
        ui.onNode(button).performTouchInput { click() }
        waitFor(button and isEnabled())
        assertEquals(3, times.size)
        assertTrue("短响应头不能缩短原退避 $times", times[1] - times[0] >= 3000)
        assertTrue("第二个响应头应延长 8 秒退避 $times", times[2] - times[1] >= 9000)
        ui.onNode(button).performClick()
        rendered(1)
        android.util.Log.i("MangaRetryQA", "1s/9s/2s, actual intervals (ms): ${times.zipWithNext { a, b -> b - a }}")
        assertTrue("手动重试落在最后一次冷却内 $times", times[3] - times[2] >= 2000)
        assertEquals(listOf(null, "1", "2", "3"), source.requests.filter { it.path!!.endsWith("/img/0") }
            .map { it.getQueryParameter("r") })
    }

    @Test fun prefetchedFailureKeepsItsDeadlineAcrossPageTurnsAndCancelsHiddenRetry() {
        val times = CopyOnWriteArrayList<Long>()
        source.imageRetryAfter = { "5" }
        source.imageStatus = { uri ->
            if (uri.path!!.endsWith("/1")) {
                times += SystemClock.elapsedRealtime()
                if (times.size == 1) 503 else 200
            } else 200
        }
        open(paged = true, prefetch = DEFAULT_MANGA_PREFETCH)
        rendered(1)
        ui.waitUntil("预取第 2 页", 10_000) { times.isNotEmpty() }
        val pager = ui.onNodeWithTag("manga_pager")
        pager.performScrollToIndex(1)
        waitFor(hasTestTag("manga_page_retry_1") and !isEnabled())
        pager.performScrollToIndex(0)
        rendered(1)
        SystemClock.sleep(5200)
        assertEquals("离开失败页后仍在重试", 1, times.size)
        pager.performScrollToIndex(1)
        rendered(2)
        assertEquals(listOf(null, "1"), source.requests.filter { it.path!!.endsWith("/img/1") }
            .map { it.getQueryParameter("r") })
        assertTrue(times[1] - times[0] >= 5000)
    }

    @Test fun lateFailureOfCancelledRequestCannotPutReturnedPageOnCooldown() {
        val hits = AtomicInteger()
        source.holdPage = 1
        source.imageRetryAfter = { "5" }
        source.imageStatus = { uri ->
            if (uri.path!!.endsWith("/0") && hits.incrementAndGet() == 1) 503 else 200
        }
        open(paged = true)
        ui.waitUntil("第一页请求正在等待响应", 10_000) { hits.get() == 1 }
        val pager = ui.onNodeWithTag("manga_pager")
        pager.performScrollToIndex(1)
        rendered(2)
        source.releasePage.countDown()
        assertTrue(source.heldResponseFinished.await(5, TimeUnit.SECONDS))
        pager.performScrollToIndex(0)
        rendered(1)
        assertEquals(listOf(null, null), source.requests.filter { it.path!!.endsWith("/img/0") }
            .map { it.getQueryParameter("r") })
    }

    @Test fun leavingReaderCancelsPendingAutomaticRetry() {
        source.imageRetryAfter = { "5" }
        source.imageStatus = { 503 }
        open(paged = true)
        waitFor(hasTestTag("manga_page_retry_0") and !isEnabled())
        ui.runOnIdle { ui.activity.onBackPressedDispatcher.onBackPressed() }
        waitFor(hasTestTag("manga_read_primary"))
        SystemClock.sleep(5200)
        assertEquals(listOf(1), source.imagePages("a"))
    }

}
