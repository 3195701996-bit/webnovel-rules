package com.webnovel.mobile

import android.app.Instrumentation
import android.content.Intent
import android.content.IntentFilter
import android.view.ViewTreeObserver
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.semantics.SemanticsNode
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.intent.IntentCallback
import androidx.test.runner.intent.IntentMonitorRegistry
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.util.TimeZone
import java.util.concurrent.CopyOnWriteArrayList

@RunWith(AndroidJUnit4::class)
class RssSubscriptionsUiTest {
    companion object {
        @BeforeClass @JvmStatic fun emulatorOnly() {
            assumeTrue("RSS UI fixtures require an AVD", Shell.run("getprop ro.kernel.qemu").trim() == "1")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val endpoint = EngineEndpoint("rss-ui-fixture", 1, "")
    private lateinit var gateway: RssBulletinFixture
    private lateinit var externalLinks: Instrumentation.ActivityMonitor
    private var expectedExternalLaunches = 0

    private lateinit var drawListener: ViewTreeObserver.OnDrawListener
    @Volatile private var drawnBody: String? = null

    // Sampling on a real view draw distinguishes a visible article from one whose GET has only
    // just returned. The fake records this value at POST time, before sending its response.
    private fun SemanticsNode.visibleArticleBody(): String? {
        if (config.getOrNull(SemanticsProperties.TestTag) == "rss_article_text" && !boundsInRoot.isEmpty) {
            return config.getOrNull(SemanticsProperties.Text)?.singleOrNull()?.text
        }
        return children.firstNotNullOfOrNull { it.visibleArticleBody() }
    }

    private fun start(count: Int, blankText: Boolean = false) {
        val filter = IntentFilter(Intent.ACTION_VIEW).apply {
            addDataScheme("https")
            addDataScheme("http")
            addCategory(Intent.CATEGORY_DEFAULT)
            addCategory(Intent.CATEGORY_BROWSABLE)
        }
        externalLinks = instrumentation.addMonitor(filter, null, true)
        gateway = RssBulletinFixture(ui.activity.applicationContext, count, blankText) { it == drawnBody }
        ui.setContent { MaterialTheme { AppShell(gateway, EngineState.Ready(endpoint), "", {}) } }
        ui.onNode(hasText("浏览") and hasClickAction()).performClick()
        ui.onNode(hasScrollAction()).performScrollToNode(hasText("发现订阅"))
        ui.onNode(hasText("发现订阅") and hasClickAction()).performClick()
        ui.onNode(hasText("管理订阅") and hasClickAction()).assertIsDisplayed()
        tag("rss_open").assertIsDisplayed().performClick()
        tag("rss_feeds").assertIsDisplayed()
        ui.onNodeWithText("还没有 RSS 订阅").assertIsDisplayed()
        val root = ui.onRoot(useUnmergedTree = true).fetchSemanticsNode()
        drawListener = ViewTreeObserver.OnDrawListener { drawnBody = root.visibleArticleBody() }
        ui.activityRule.scenario.onActivity { it.window.decorView.viewTreeObserver.addOnDrawListener(drawListener) }
    }

    @After fun close() {
        try {
            if (::gateway.isInitialized) {
                gateway.holdsDetail.complete(Unit)
                if (::drawListener.isInitialized) ui.activityRule.scenario.onActivity {
                    it.window.decorView.viewTreeObserver.removeOnDrawListener(drawListener)
                }
                ui.activityRule.scenario.close()
                gateway.close()
            }
        } finally {
            MangaFavoriteStartupCheck.release(endpoint.instanceId)
            if (::externalLinks.isInitialized) {
                instrumentation.removeMonitor(externalLinks)
                assertEquals("Unexpected publisher URL launches", expectedExternalLaunches, externalLinks.hits)
            }
        }
    }

    private fun tag(name: String): SemanticsNodeInteraction {
        ui.waitUntil(10_000) { ui.onAllNodesWithTag(name).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNodeWithTag(name)
    }

    private fun toggle(label: String): SemanticsNodeInteraction {
        val match = hasTestTag("rss_toggle_read") and hasText(label) and isEnabled()
        ui.waitUntil(10_000) { ui.onAllNodes(match).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(match)
    }

    private fun systemBack() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }

    private fun addFeed() {
        ui.onNodeWithTag("rss_feed_${gateway.feedId}").assertDoesNotExist()
        tag("rss_url").performTextReplacement(gateway.url)
        tag("rss_add").performClick()
        tag("rss_feed_${gateway.feedId}").assertIsDisplayed().assertTextContains(gateway.title)
        assertEquals(listOf(gateway.url), gateway.additions.toList())
    }

    private fun openFeed() {
        tag("rss_feed_${gateway.feedId}").performClick()
        tag("rss_entries").assertIsDisplayed()
    }

    private fun row(number: Int) = "rss_entry_${gateway.entryId(number)}"

    private fun scrollToEntry(number: Int) {
        tag("rss_entries").performScrollToNode(hasTestTag(row(number)))
        tag(row(number)).assertIsDisplayed()
    }

    private fun waitForWrites(vararg expected: Pair<Int, Boolean>) {
        ui.waitUntil(10_000) { gateway.readWrites.size >= expected.size }
        assertEquals(expected.toList(), gateway.readWrites.map { it.number to it.read })
        assertTrue("Read written before the matching article was drawn: ${gateway.readWrites}",
            gateway.readWrites.filter { it.read }.all { it.bodyDrawn })
    }

    @Test fun addReadMarkUnreadRetainCacheOnRefreshFailureAndUnsubscribe() {
        start(1)
        addFeed()
        openFeed()
        tag("rss_filter_unread").performClick()
        tag(row(1)).performClick()
        ui.waitUntil(10_000) { gateway.detailRequested.isCompleted }
        ui.onNodeWithTag("rss_article_text").assertDoesNotExist()
        assertTrue("Read written while detail was pending", gateway.readWrites.isEmpty())
        gateway.holdsDetail.complete(Unit)
        tag("rss_article_text").assertIsDisplayed().assertTextEquals(gateway.body(1))
        waitForWrites(1 to true)
        toggle("标为未读")
        systemBack()
        tag("rss_entries")
        ui.onNodeWithText("没有未读文章").assertIsDisplayed()
        tag("rss_filter_unread").assertIsSelected()

        tag("rss_filter_all").performClick()
        tag(row(1)).assertTextContains("已读 ·", substring = true).performClick()
        toggle("标为未读").performClick()
        waitForWrites(1 to true, 1 to false)
        toggle("标为已读")
        tag("rss_back").performClick()
        tag("rss_filter_unread").performClick()
        tag(row(1)).assertIsDisplayed().assertTextContains("未读 ·", substring = true)
        systemBack()

        tag("rss_refresh_${gateway.feedId}").performClick()
        tag("rss_error").assertTextContains(gateway.failure, substring = true)
        assertEquals(1, gateway.refreshes.get())
        val dates = RssDates(ui.activity.resources.configuration.locales[0], TimeZone.getDefault())
        tag("rss_feed_${gateway.feedId}").assertTextContains("1 条未读 · 共 1 条")
            .assertTextContains("上次更新 ${dates.label(gateway.cachedAt)}")
            .assertTextContains("上次检查 ${dates.label(gateway.failedCheckAt)}")
        openFeed()
        tag(row(1)).performClick()
        tag("rss_article_text").assertIsDisplayed().assertTextEquals(gateway.body(1))
        waitForWrites(1 to true, 1 to false, 1 to true)
        toggle("标为未读")
        systemBack()
        tag("rss_entries")
        systemBack()

        tag("rss_delete_${gateway.feedId}").performClick()
        tag("rss_delete_cancel").assertTextContains("取消").performClick()
        assertEquals(0, gateway.deletes.get())
        tag("rss_feed_${gateway.feedId}").assertIsDisplayed().assertTextContains("0 条未读 · 共 1 条")
        tag("rss_delete_${gateway.feedId}").performClick()
        tag("rss_delete_confirm").performClick()
        ui.waitUntil(10_000) {
            gateway.deletes.get() == 1 && ui.onAllNodesWithTag("rss_feed_${gateway.feedId}").fetchSemanticsNodes().isEmpty()
        }
        tag("rss_back").performClick()
        ui.onNode(hasText("管理订阅") and hasClickAction()).assertIsDisplayed()
        tag("rss_open").assertIsDisplayed().performClick()
        tag("rss_feeds").assertIsDisplayed()
        ui.onNodeWithText("还没有 RSS 订阅").assertIsDisplayed()
        ui.onNodeWithTag("rss_feed_${gateway.feedId}").assertDoesNotExist()
    }

    @Test fun linkOnlyBulletinOpensOnlyOnTapAndReadStateChangesOnlyManually() {
        start(1, blankText = true)
        val launches = CopyOnWriteArrayList<Intent>()
        val capture = IntentCallback { launches.add(Intent(it)) }
        val monitor = IntentMonitorRegistry.getInstance()
        monitor.addIntentCallback(capture)
        try {
            gateway.holdsDetail.complete(Unit)
            addFeed()
            openFeed()
            tag(row(1)).assertTextContains("未读 ·", substring = true).performClick()
            tag("rss_article_text").assertIsDisplayed().assertTextEquals("此条目未提供正文")
            toggle("标为已读").assertIsDisplayed()
            assertTrue("Rendering a link-only bulletin changed its read state", gateway.readWrites.isEmpty())
            assertTrue("Rendering a link-only bulletin launched an activity", launches.isEmpty())
            assertEquals(0, externalLinks.hits)

            expectedExternalLaunches = 1
            tag("rss_open_original").assertIsDisplayed().performClick()
            ui.waitForIdle()
            val intent = launches.single()
            assertEquals(Intent.ACTION_VIEW, intent.action)
            assertTrue(intent.hasCategory(Intent.CATEGORY_BROWSABLE))
            assertEquals(gateway.entryLink(1), intent.dataString)
            assertEquals(1, externalLinks.hits)
            ui.onNodeWithTag("rss_original_error").assertDoesNotExist()
            assertTrue("Opening the original marked the bulletin read", gateway.readWrites.isEmpty())

            toggle("标为已读").performClick()
            toggle("标为未读").performClick()
            toggle("标为已读").assertIsDisplayed()
            systemBack()
            tag(row(1)).assertTextContains("未读 ·", substring = true)
            assertEquals(listOf(1 to true, 1 to false), gateway.readWrites.map { it.number to it.read })
            assertEquals(1, launches.size)
        } finally {
            monitor.removeIntentCallback(capture)
        }
    }

    @Test fun unreadPagingKeepsScrollAndIncludesFirstRowBeyondTheOriginalPage() {
        start(32)
        gateway.holdsDetail.complete(Unit)
        addFeed()
        openFeed()
        tag("rss_filter_unread").performClick()
        scrollToEntry(25)
        // Anchor in the middle of the first page; a return to row one cannot pass this check.
        val neighbors = (18..30).filter { it != 25 && ui.onNodeWithTag(row(it)).isDisplayed() }
        assertTrue("Expected another report in the scrolled viewport", neighbors.isNotEmpty())
        tag(row(25)).performClick()
        tag("rss_article_text").assertIsDisplayed()
        waitForWrites(25 to true)
        toggle("标为未读")
        systemBack()
        tag("rss_entries")
        ui.waitUntil(10_000) { neighbors.any { ui.onNodeWithTag(row(it)).isDisplayed() } }
        tag("rss_filter_unread").assertIsSelected()
        ui.onNodeWithTag(row(25)).assertDoesNotExist()

        tag("rss_entries").performScrollToNode(hasTestTag("rss_more"))
        tag("rss_more").performClick()
        // Row 31 moves from offset 30 to 29 when row 25 is removed from the unread set.
        // A stale offset can still return row 32, so checking only the last row misses the bug.
        scrollToEntry(31)
        scrollToEntry(32)
        ui.onNodeWithTag("rss_more").assertDoesNotExist()
        waitForWrites(25 to true)
    }
}
