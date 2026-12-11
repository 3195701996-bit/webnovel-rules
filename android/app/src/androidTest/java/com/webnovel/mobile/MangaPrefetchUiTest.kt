package com.webnovel.mobile

import android.app.Instrumentation
import android.content.Context
import android.content.res.Configuration
import android.os.Bundle
import android.os.Process
import android.os.SystemClock
import android.view.View
import android.view.ViewConfiguration
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.toSize
import androidx.test.filters.SdkSuppress
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import java.io.File
import java.util.concurrent.TimeUnit
import kotlin.math.ceil
import kotlin.math.roundToInt
import okhttp3.OkHttpClient
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test

@SdkSuppress(minSdkVersion = 36)
class MangaPrefetchUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()
    private lateinit var fixture: MangaPrefetchFixture
    private lateinit var original: ReaderPrefs
    private var restoreDepth: Int? = null
    private var preserveWrittenDepth = false
    private val readerHostId = View.generateViewId()
    private val loaders = mutableListOf<ImageLoader>()
    private val ctx get() = rule.activity.applicationContext
    private val store get() = ctx.getSharedPreferences("reader_prefs", Context.MODE_PRIVATE)

    @Before fun setUp() {
        assertEquals("仅限专用模拟器", "1", ProcessBuilder("getprop", "ro.kernel.qemu").start()
            .inputStream.bufferedReader().use { it.readText().trim() })
        original = ReaderPrefs.load(ctx)
        restoreDepth = store.all["manga_prefetch_pages"] as? Int
        fixture = MangaPrefetchFixture()
    }

    @After fun tearDown() {
        if (!::fixture.isInitialized) return
        fixture.releasePage.countDown()
        rule.activityRule.scenario.onActivity { it.setContent { } }
        loaders.forEach { it.shutdown() }
        fixture.close()
        val edit = store.edit().putBoolean("manga_paged", original.horizontalPaging)
            .putBoolean("manga_wide_spreads", original.wideSpreads)
        if (!preserveWrittenDepth) {
            val depth = restoreDepth
            if (depth == null) edit.remove("manga_prefetch_pages") else edit.putInt("manga_prefetch_pages", depth)
        }
        edit.commit()
    }

    private fun configure(depth: Int? = null, paged: Boolean = true, spreads: Boolean = false) {
        val edit = store.edit().putBoolean("manga_paged", paged).putBoolean("manga_wide_spreads", spreads)
        if (depth == null) edit.remove("manga_prefetch_pages") else edit.putInt("manga_prefetch_pages", depth)
        edit.commit()
    }

    private fun mount(local: Boolean = false, detail: Boolean = false, start: Int = 1,
                      wide: Boolean = false, viewport: DpSize? = null) {
        val gateway = EngineGateway(ctx)
        // A new loader with no disk cache makes requests after recreation observable.
        val loader = ImageLoader.Builder(ctx).networkObserverEnabled(false).diskCache(null).apply {
            // A held response must be released by the test, never by a client read timeout.
            if (fixture.holdPage > 0) okHttpClient { OkHttpClient.Builder().readTimeout(0, TimeUnit.SECONDS).build() }
        }.build().also(loaders::add)
        rule.activityRule.scenario.onActivity { activity ->
            // MainActivity also installs a Compose root on creation. Give the test reader
            // its own SavedStateRegistry key, stable across recreation of this Activity.
            val host = ComposeView(activity).apply { id = readerHostId }
            host.setContent {
                MaterialTheme {
                    val config = Configuration(LocalConfiguration.current)
                    if (wide) config.screenWidthDp = 800
                    CompositionLocalProvider(LocalConfiguration provides config) {
                        // ComposeView is measured EXACTLY at the window size. The outer Box
                        // consumes those minimum constraints so the fixture can size its child.
                        Box(Modifier.fillMaxSize()) {
                            Box(if (viewport == null) Modifier else Modifier.size(viewport.width, viewport.height).consumeWindowInsets(WindowInsets.safeDrawing)) {
                                var reading by remember { mutableStateOf(!detail) }
                                if (reading) {
                                    MangaReaderScreen(gateway, fixture.endpoint, fixture.source, fixture.book, 0, start,
                                        loader, {}, localCatalog = local)
                                } else {
                                    MangaDetailScreen(gateway, fixture.endpoint, fixture.source, fixture.book, loader,
                                        onBack = {}, onRead = { _, _, _, _, _, _ -> reading = true },
                                        onSearchTag = {}, localCatalog = local)
                                }
                            }
                        }
                    }
                }
            }
            activity.setContentView(host)
        }
    }

    private fun nodes(tag: String) = rule.onAllNodesWithTag(tag).fetchSemanticsNodes().size

    private fun expectPages(expected: Collection<Int>, chapter: String = "a", since: Int = 0) {
        fun actual() = fixture.imagePages(chapter, since).toSet()
        fun evidence() = "章节 $chapter 预期 $expected，实际请求 ${fixture.requests.drop(since)}"
        val wanted = expected.toSet()
        try {
            rule.waitUntil(12_000) { actual().containsAll(wanted) || (actual() - wanted).isNotEmpty() }
        } catch (timeout: ComposeTimeoutException) {
            throw AssertionError(evidence(), timeout)
        }
        assertEquals(evidence(), wanted, actual())
        // Give deferred work a chance to enter HTTP, including Compose frames when the
        // clock is advancing. Fail immediately on a request outside the exact set.
        val start = SystemClock.elapsedRealtime()
        rule.waitUntil(5_000) { actual() != wanted || SystemClock.elapsedRealtime() - start >= 650 }
        assertEquals(evidence(), wanted, actual())
    }

    private data class Frame(val viewport: Rect, val pages: Map<Int, Rect>) {
        val visible = pages.filterValues { page ->
            val intersection = viewport.intersect(page)
            intersection.width > 0f && intersection.height > 0f
        }.keys
    }

    // Unclipped bounds of the decoded image nodes and clipped bounds of the actual reader.
    // This oracle does not read LazyListState, the production visibility helper, or HTTP.
    private fun frame(tag: String): Frame {
        val matcher = hasTestTag(tag) or hasContentDescription("第 ", substring = true)
        val nodes = rule.onAllNodes(matcher, useUnmergedTree = true).fetchSemanticsNodes()
        val viewport = nodes.singleOrNull { it.config.getOrNull(SemanticsProperties.TestTag) == tag }
            ?.boundsInRoot ?: Rect.Zero
        val pages = nodes.mapNotNull { node ->
            val desc = node.config.getOrNull(SemanticsProperties.ContentDescription)?.singleOrNull()
            val page = desc?.removePrefix("第 ")?.removeSuffix(" 页")?.toIntOrNull()
            page?.let { it to Rect(node.positionInRoot, node.size.toSize()) }
        }.toMap()
        return Frame(viewport, pages)
    }

    private fun report(message: String) {
        val config = ctx.resources.configuration
        val evidence = "MangaPrefetchQA orientation=${config.orientation} " +
            "screen=${config.screenWidthDp}x${config.screenHeightDp}dp $message"
        InstrumentationRegistry.getInstrumentation().sendStatus(2, Bundle().apply {
            putString(Instrumentation.REPORT_KEY_STREAMRESULT, "\n$evidence\n")
        })
    }

    private fun awaitEvidence(description: String, condition: () -> Boolean, evidence: () -> String) {
        try {
            rule.waitUntil(5_000, condition)
        } catch (timeout: ComposeTimeoutException) {
            val details = evidence()
            report("$description $details")
            throw AssertionError("$description $details", timeout)
        }
    }

    private fun checkChartWindow(first: Int, depth: Int, since: Int) {
        val tag = "manga_pages"
        fun evidence() = "${frame(tag)}, HTTP=${fixture.imagePages("a", since)}"
        awaitEvidence("等待列表视口", { frame(tag).viewport.height > 0 }, ::evidence)
        val viewport = frame(tag).viewport
        val sidePx = with(rule.density) { 280.dp.roundToPx() }.toFloat()
        report("anchor=$first depth=$depth viewport=$viewport expectedSidePx=$sidePx")
        assertEquals("列表实际宽度 $viewport", sidePx, viewport.width, 0f)
        assertEquals("列表实际高度 $viewport", sidePx, viewport.height, 0f)
        val chartHeight = viewport.width * 120f / 270f
        val count = ceil(viewport.height / chartHeight).toInt()
        assertEquals("合成视口应包含两张完整及一张部分可见的图", 3, count)
        val expected = (first until first + count).toSet()
        awaitEvidence("等待解码图像占满视口 $expected", { frame(tag).visible == expected }, ::evidence)
        val layout = frame(tag)
        for (page in expected) {
            val bounds = layout.pages.getValue(page)
            assertEquals("图宽 $layout", viewport.width, bounds.width, 1f)
            assertEquals("图片应按原始比例显示 $layout", chartHeight, bounds.height, 1f)
            assertEquals("页首 $layout", viewport.top + (page - first) * chartHeight, bounds.top, 2f)
            val intersection = viewport.intersect(bounds)
            assertTrue("可见页必须有正面积 $layout", intersection.width > 0 && intersection.height > 0)
            if (page == expected.last()) {
                assertTrue("末张仅部分可见 $layout", intersection.height < bounds.height)
            } else {
                assertEquals("整张可见 $layout", bounds.height, intersection.height, 1f)
            }
        }
        val last = layout.visible.max()
        val budget = layout.visible + ((last + 1)..minOf(24, last + depth))
        report("anchor=$first depth=$depth $layout visible=${layout.visible} budget=$budget")
        expectPages(budget, since = since)
        assertTrue("仅本章", fixture.manifests("b").isEmpty() && fixture.imagePages("b").isEmpty())
    }

    private fun showControls() {
        rule.openMangaReaderTools()
        rule.waitUntil(5_000) { nodes("manga_prefetch") == 1 }
    }

    private fun choose(depth: Int) {
        showControls()
        rule.onNodeWithTag("manga_prefetch").performScrollTo().performClick()
        rule.onNodeWithTag("manga_prefetch_$depth").performClick()
        assertEquals(depth, ReaderPrefs.load(ctx).mangaPrefetchPages)
        rule.onNodeWithText("完成").performClick()
    }

    private fun detailAndRetry(local: Boolean) {
        configure(0)
        fixture.failManifests.set(2)
        mount(local = local, detail = true)
        rule.waitUntil(12_000) { fixture.manifests("a").size == 1 && nodes("manga_read_primary") == 1 }
        expectPages(emptySet())
        rule.onNodeWithTag("manga_read_primary").performClick()
        expectPages(listOf(1))
        val calls = fixture.manifests("a")
        assertEquals("详情预载、进入本话、失败重试", 3, calls.size)
        for (uri in calls) {
            assertEquals(listOf("0"), uri.getQueryParameters("prefetch"))
            assertEquals(if (local) listOf("local") else emptyList<String>(), uri.getQueryParameters("catalog"))
        }
        assertTrue(fixture.manifests("b").isEmpty())
    }

    @Test fun localPrestageAndRetryKeepBothQueryParameters() = detailAndRetry(true)
    @Test fun onlinePrestageAndRetryKeepServerWarmupDisabled() = detailAndRetry(false)

    private fun openTimeline(): SemanticsNodeInteraction {
        if (nodes("open_reading_timeline") == 0) rule.onNodeWithTag("manga_pager").performTouchInput { click(center) }
        rule.onNodeWithTag("open_reading_timeline").performClick()
        rule.waitUntil(10_000) { nodes("timeline_track") == 1 }
        return rule.onNodeWithTag("timeline_track").performScrollTo()
    }

    private fun waitForPosition(chapter: String, page: Int) {
        rule.waitUntil(10_000) {
            fixture.historyWrites.lastOrNull()?.let {
                it.getString("chapter_id") == chapter && it.getString("pos").endsWith(" P$page")
            } == true
        }
    }

    @Test fun timelineChecksOriginalPageOnlyOnReleaseAndUsesThatManifestToOpen() {
        configure(0)
        fixture.sparse = true
        mount(local = true, start = 5)
        waitForPosition("a", 5)
        val track = openTimeline()
        track.performTouchInput { down(center); moveTo(Offset(width - 2f, centerY)) }
        rule.onNodeWithTag("timeline_preview").assertTextEquals("B 校样")
        assertTrue(fixture.manifests("b").isEmpty())
        track.performTouchInput { up() }
        rule.waitUntil(10_000) {
            rule.onAllNodesWithText("已保留当前位置", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        assertEquals(1, fixture.manifests("b").size)
        assertTrue(fixture.imagePages("b").isEmpty())
        assertTrue(fixture.historyWrites.all { it.getString("chapter_id") == "a" && it.getString("pos").endsWith(" P5") })
        // The file is available again. One more explicit confirmation must fetch it only once.
        fixture.sparse = false
        track.performTouchInput { click(Offset(width - 2f, centerY)) }
        waitForPosition("b", 2)
        rule.waitUntil(10_000) { nodes("timeline_panel") == 0 && rule.onNodeWithContentDescription("第 2 页").isDisplayed() }
        expectPages(listOf(2), chapter = "b")
        assertEquals(listOf("0", "0"), fixture.manifests("b").map { it.getQueryParameter("prefetch") })
        assertTrue(fixture.manifests("b").all { it.getQueryParameter("catalog") == "local" })
        report("preview B manifests=0, missing B P2 retained A P5, retry B P2 manifests=2 total")
    }

    @Test fun dismissedTimelineIgnoresManifestArrivingAfterANewerPageWasSaved() {
        configure(0)
        fixture.holdManifest = "b"
        mount(start = 5)
        waitForPosition("a", 5)
        val track = openTimeline()
        track.performTouchInput { click(Offset(width - 2f, centerY)) }
        rule.waitUntil(10_000) { fixture.manifests("b").size == 1 }
        rule.onNodeWithText("返回正文").performClick()
        rule.waitUntil(10_000) { nodes("timeline_panel") == 0 }
        rule.onNodeWithContentDescription("第 5 页").assertIsDisplayed()
        waitForPosition("a", 5)
        rule.onNodeWithTag("manga_pager").performTouchInput { click(Offset(width * .15f, centerY)) }
        waitForPosition("a", 6)
        fixture.releaseManifest.countDown()
        assertTrue(fixture.manifestFinished.await(5, TimeUnit.SECONDS))
        expectPages(listOf(5, 6))
        rule.onNodeWithContentDescription("第 6 页").assertIsDisplayed()
        assertTrue(fixture.imagePages("b").isEmpty())
        assertTrue(fixture.historyWrites.none { it.getString("chapter_id") == "b" })
        assertEquals("A P6", fixture.historyWrites.last().getString("pos"))
        assertEquals(1, fixture.manifests("b").size)
        report("cancelled B manifest arrived after A P6 was saved; B images=0, B progress writes=0")
    }

    @Test fun successfulDetailPrestageFetchesOnlyTheManifestEvenAtDepthTen() {
        configure(10)
        mount(detail = true)
        rule.waitUntil(12_000) { MangaReadCache.getUrls(fixture.source, fixture.book, "a") != null }
        expectPages(emptyList())
        assertEquals("0", fixture.manifests("a").single().getQueryParameter("prefetch"))
        rule.onNodeWithTag("manga_read_primary").performClick()
        expectPages((1..11).toList())
        assertEquals(1, fixture.manifests("a").size)
    }

    @Test fun defaultWaitsForVisiblePageAndSettingsExtendTheCurrentWindowImmediately() {
        configure()
        fixture.holdPage = 1
        mount()
        expectPages(listOf(1))
        fixture.releasePage.countDown()
        expectPages((1..3).toList())
        choose(5)
        expectPages((1..6).toList())
        choose(10)
        expectPages((1..11).toList())
        assertEquals((1..11).toList(), fixture.imagePages("a").distinct())
    }

    @Test fun decreasingDepthCancelsTheOldQueueAndSliderJumpsWithinThisChapter() {
        configure(10)
        fixture.holdPage = 3
        mount()
        expectPages(listOf(1, 2, 3))
        showControls()
        rule.onNodeWithTag("manga_prefetch").performClick()
        rule.onNodeWithTag("manga_prefetch_0").assertExists()
        rule.mainClock.autoAdvance = false
        try {
            // Deliver the actual setting click, then release HTTP before the next frame
            // can cancel the old LaunchedEffect. The previous iterator must stop here.
            rule.onNodeWithTag("manga_prefetch_0").performSemanticsAction(SemanticsActions.OnClick)
            assertEquals(0, ReaderPrefs.load(ctx).mangaPrefetchPages)
            assertEquals(setOf(1, 2, 3), fixture.imagePages("a").toSet())
            fixture.releasePage.countDown()
            assertTrue("第 3 页仍未结束", fixture.heldResponseFinished.await(5, TimeUnit.SECONDS))
            expectPages(listOf(1, 2, 3))
        } finally {
            rule.mainClock.autoAdvance = true
        }
        expectPages(listOf(1, 2, 3))
        showControls()
        val slider = rule.onNodeWithTag("reader_progress_slider")
        val sliderBounds = slider.fetchSemanticsNode().boundsInRoot
        val slop = ViewConfiguration.get(ctx).scaledTouchSlop.toFloat()
        val rtlUi = ctx.resources.configuration.layoutDirection == View.LAYOUT_DIRECTION_RTL
        fun x(logical: Float) = if (rtlUi) sliderBounds.width - logical else logical
        fun selection() = rule.onAllNodesWithTag("reader_progress_slider").fetchSemanticsNodes()
            .singleOrNull()?.config?.getOrNull(SemanticsProperties.ProgressBarRangeInfo)?.current?.let { it.roundToInt() + 1 }
        fun evidence() = "slider=$sliderBounds slop=$slop selected=${selection()} " +
            "pager=${frame("manga_pager")} HTTP=${fixture.imagePages("a")}"
        assertTrue("拖动时阅读视口应有正面积", frame("manga_pager").viewport.let { it.width > 0 && it.height > 0 })
        report("before drag ${evidence()}")
        // Cross touch slop before delivering the midpoint. The MOVE which claims the
        // drag is a separate input event from the MOVE whose live value we inspect.
        val startX = sliderBounds.width * .04f
        slider.performTouchInput { down(Offset(x(startX), height / 2f)) }
        rule.mainClock.advanceTimeByFrame()
        slider.performTouchInput { moveTo(Offset(x(startX + 1.5f * slop), height / 2f), delayMillis = 32) }
        rule.mainClock.advanceTimeByFrame()
        slider.performTouchInput { moveTo(Offset(centerX, height / 2f), delayMillis = 64) }
        awaitEvidence("按住滑块时，选中的中间页必须实际可见", {
            val selected = selection()
            selected != null && selected in 10..14 && frame("manga_pager").visible == setOf(selected)
        }, ::evidence)
        val visited = listOf(1, 2, 3, requireNotNull(selection()))
        report("mid-drag ${evidence()}")
        expectPages(visited)
        slider.performTouchInput {
            moveTo(Offset(x(width + slop), height / 2f), delayMillis = 64)
            up()
        }
        awaitEvidence("拖到末端应显示第 24 页", {
            selection() == 24 && frame("manga_pager").visible == setOf(24)
        }, ::evidence)
        expectPages(visited + 24)
        choose(10)
        expectPages(visited + 24)
        assertTrue("章尾不得隐式读取下一章", fixture.manifests("b").isEmpty() && fixture.imagePages("b").isEmpty())
        showControls()
        rule.onNode(hasText("下一话") and hasAnyAncestor(hasTestTag("manga_reader_tools_panel"))).performClick()
        expectPages((1..11).toList(), "b")
        assertEquals("0", fixture.manifests("b").single().getQueryParameter("prefetch"))
    }

    @Test fun rtlSpreadIncludesSecondPageAndOnlyTheExposedHalfOfTheIncomingSpread() {
        configure(0, spreads = true)
        fixture.sparse = true
        mount(local = true, wide = true)
        expectPages(listOf(1, 3))
        val pager = rule.onNodeWithTag("manga_pager")
        pager.performTouchInput {
            down(Offset(width * .10f, height * .5f))
            moveTo(Offset(width * .38f, height * .5f), delayMillis = 180)
        }
        expectPages(listOf(1, 3, 5))
        pager.performTouchInput { moveTo(Offset(width * .10f, height * .5f), delayMillis = 300); up() }
        choose(2)
        expectPages(listOf(1, 3, 5, 7))
    }

    @Test fun continuousModeCountsPartiallyVisibleImagesAndExcludesPrecomposedItems() {
        configure(0, paged = false)
        fixture.jpeg = SelfTestComic.makeJpeg(2, 270, 120)
        mount(viewport = DpSize(280.dp, 280.dp))
        checkChartWindow(first = 1, depth = 0, since = 0)
        val checkpoint = fixture.requests.size
        rule.onNodeWithTag("manga_pages").performScrollToIndex(12)
        checkChartWindow(first = 13, depth = 0, since = checkpoint)
    }

    @Test fun continuousResumeAtLastTallPageLoadsThatPageAtDepthZero() {
        configure(0, paged = false)
        fixture.jpeg = SelfTestComic.makeJpeg(3, 240, 960)
        mount(start = 24, viewport = DpSize(180.dp, 420.dp))
        expectPages(listOf(24))
        rule.onNodeWithContentDescription("第 24 页").assertIsDisplayed()
        assertTrue(fixture.manifests("b").isEmpty())
    }

    @Test fun continuousModeBudgetsFromTheLastVisibleImage() {
        configure(2, paged = false)
        fixture.jpeg = SelfTestComic.makeJpeg(2, 270, 120)
        mount(viewport = DpSize(280.dp, 280.dp))
        checkChartWindow(first = 1, depth = 2, since = 0)
        val checkpoint = fixture.requests.size
        rule.onNodeWithTag("manga_pages").performScrollToIndex(12)
        checkChartWindow(first = 13, depth = 2, since = checkpoint)
    }

    @Test fun globalReadingSettingsAndReaderShareTheSameDepth() {
        configure(0)
        rule.activityRule.scenario.onActivity { it.setContent { MaterialTheme { ReaderPrefsScreen {} } } }
        rule.onNodeWithTag("manga_prefetch").performScrollTo().performClick()
        rule.onNodeWithTag("manga_prefetch_5").performClick()
        mount(start = 8)
        expectPages((8..13).toList())
        showControls()
        rule.onNodeWithText("预读 · 5 页").assertExists()
    }

    @Test fun recreatedActivityReadsTheSavedDepthBeforeRequestingImages() {
        configure(0)
        mount(start = 11)
        expectPages(listOf(11))
        // This fixture is RTL. Move to page 12 so restoring the original route (11)
        // would issue a different set of requests from restoring the reading session.
        rule.onNodeWithTag("manga_pager").performTouchInput { click(Offset(width * .15f, height / 2f)) }
        expectPages(listOf(11, 12))
        choose(5)
        expectPages((11..17).toList())
        showControls()
        rule.onNode(hasText("12/24页", substring = true) and hasAnyAncestor(hasTestTag("manga_reader_tools_panel"))).assertExists()
        rule.activityRule.scenario.recreate()
        val checkpoint = fixture.requests.size
        mount(start = 11)
        expectPages((12..17).toList(), since = checkpoint)
        assertEquals(12, fixture.imagePages("a", checkpoint).first())
        showControls()
        rule.onNode(hasText("12/24页", substring = true) and hasAnyAncestor(hasTestTag("manga_reader_tools_panel"))).assertExists()
        rule.onNodeWithText("预读 · 5 页").assertExists()
    }

    /** Run this method twice in separate instrumentation invocations with
     * -e prefetchRestartPhase write, then read. No test kills its own instrumentation. */
    @Test fun coldProcessRestartRetainsDepth() {
        val phase = InstrumentationRegistry.getArguments().getString("prefetchRestartPhase")
        assumeTrue("单独执行跨进程的写入和读取阶段", phase in listOf("write", "read"))
        val marker = File(ctx.cacheDir, "fixture-prefetch-restart.json")
        if (phase == "write") {
            check(!marker.exists()) { "上次写入阶段仍待运行 read 阶段" }
            configure(0)
            mount()
            expectPages(listOf(1))
            choose(5)
            expectPages((1..6).toList())
            marker.writeText(JSONObject().put("start", Process.getStartElapsedRealtime())
                .put("oldDepth", restoreDepth ?: JSONObject.NULL).toString())
            preserveWrittenDepth = true
        } else {
            val saved = JSONObject(marker.readText())
            restoreDepth = if (saved.isNull("oldDepth")) null else saved.getInt("oldDepth")
            try {
                assertNotEquals(saved.getLong("start"), Process.getStartElapsedRealtime())
                val loaded = ReaderPrefs.load(ctx)
                assertEquals(5, loaded.mangaPrefetchPages)
                store.edit().putBoolean("manga_paged", true).putBoolean("manga_wide_spreads", false).commit()
                mount()
                expectPages((1..6).toList())
            } finally {
                marker.delete()
            }
        }
    }
}
