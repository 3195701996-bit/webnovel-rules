package com.webnovel.mobile

import android.os.SystemClock
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.performClick
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.LargeTest
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.TimeUnit

/** End-to-end scale regression for opening a large local-only comic catalog. */
@RunWith(AndroidJUnit4::class)
@LargeTest
class MangaDetailScaleTest {
    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()

    private val arguments = InstrumentationRegistry.getArguments()
    private val chapterCount = arguments.getString("scaleChapters")?.toInt() ?: 5_000
    private val warmSamples = arguments.getString("scaleWarmSamples")?.toInt() ?: 1
    private lateinit var comic: SelfTestComic

    @Before
    fun setUp() {
        require(chapterCount in 3..10_000 && warmSamples in 1..100)
        comic = SelfTestComic(chapterCount = chapterCount)
        comic.create()
        // The shelf may already have loaded before the new disk fixture was written.
        rule.activityRule.scenario.recreate()
    }

    @After
    fun tearDown() {
        comic.cleanup()
        assertTrue("长目录自检漫画未清理", !comic.exists())
        assertTrue("长目录自检条目仍留在书库", comic.libraryEntryCount() == 0)
        assertTrue("长目录自检历史仍留存", comic.historyEntryCount() == 0)
    }

    private fun waitForDetail() {
        rule.waitUntil(60_000) {
            rule.onAllNodesWithText("共 $chapterCount 单元", substring = true)
                .fetchSemanticsNodes().isNotEmpty()
        }
        rule.onNodeWithTag("manga_detail_list").assertExists()
        rule.onNodeWithTag("manga_read_primary").assertIsEnabled().assertIsDisplayed()
    }

    private fun openFromCachedShelf(): Long {
        rule.openCachedShelf()
        val tag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
        rule.waitUntil(60_000) {
            rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty()
        }
        val startedAt = SystemClock.elapsedRealtime()
        rule.onNodeWithTag(tag).performClick()
        waitForDetail()
        return SystemClock.elapsedRealtime() - startedAt
    }

    private fun measureCatalogApi() {
        val gateway = EngineGateway(rule.activity.applicationContext)
        val ready = runBlocking { gateway.connect() } as? EngineState.Ready
            ?: error("本机引擎未就绪，无法测量本地目录接口")
        val endpointStarted = SystemClock.elapsedRealtime()
        val response = runBlocking {
            gateway.httpText(ready.endpoint.port, comic.detailUrl)
        }
        val endpointMs = SystemClock.elapsedRealtime() - endpointStarted
        check(response.ok) { "本地目录接口失败：HTTP ${response.code}" }
        val parseStarted = SystemClock.elapsedRealtime()
        val detail = EngineData.mangaDetail(response.body)
            ?: error("本地目录响应无法解析")
        val parseMs = SystemClock.elapsedRealtime() - parseStarted
        check(detail.readingChapters.size == chapterCount) {
            "本地目录解析数量异常：${detail.readingChapters.size}"
        }
        println("MANGA_DETAIL_SCALE chapters=$chapterCount warm_api_ms=$endpointMs " +
            "json_parse_ms=$parseMs response_bytes=${response.body.toByteArray().size}")
    }

    @Test
    fun fiveThousandChapterLocalCatalogOpensAndCanBeReopened() {
        // The first tap must include catalog discovery and rendering. Calling
        // the detail API before this point would warm the very path we measure.
        val firstMs = openFromCachedShelf()
        val device = "device=${android.os.Build.MODEL} api=${android.os.Build.VERSION.SDK_INT}"
        println("MANGA_DETAIL_SCALE chapters=$chapterCount first_tap_to_ready_ms=$firstMs $device")
        assertTrue("长目录首次打开超过 15 秒：${TimeUnit.MILLISECONDS.toSeconds(firstMs)}s", firstMs < 15_000)
        measureCatalogApi()

        val samples = List(warmSamples) {
            rule.onNodeWithContentDescription("返回").performClick()
            rule.waitUntil(30_000) {
                rule.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty()
            }
            openFromCachedShelf()
        }
        println("MANGA_DETAIL_SCALE chapters=$chapterCount repeated_tap_to_ready_ms=$samples $device")
        assertTrue("长目录重复打开超过 15 秒：$samples", samples.all { it < 15_000 })
    }
}
