package com.webnovel.mobile

import android.os.Build
import android.os.ParcelFileDescriptor
import android.util.Log
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipFile
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
@OptIn(ExperimentalTestApi::class)
class RssIssueExportUiTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedEmulatorOnly() {
            val app = InstrumentationRegistry.getInstrumentation().targetContext
            assumeTrue(app.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private lateinit var engine: EngineGateway
    private lateinit var feeds: RssIssueFeeds
    private lateinit var originalFlags: Map<String, Map<String, Boolean>>
    private val title = "Metrology-" + UUID.randomUUID().toString().take(12)
    private val path = "/sdcard/Documents/$title.epub"

    @Before fun connect() {
        engine = EngineGateway(ui.activity.applicationContext)
        val endpoint = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        feeds = RssIssueFeeds(engine, endpoint.port)
    }

    @After fun cleanup() {
        try {
            if (::feeds.isInitialized) {
                try {
                    feeds.assertNoRefresh()
                    if (::originalFlags.isInitialized) assertEquals("Read marks changed", originalFlags, feeds.readFlags())
                } finally {
                    feeds.close()
                }
            }
        } finally {
            Shell.run("rm -f $path")
            if (::engine.isInitialized) engine.close()
        }
    }

    private fun waitFor(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil("find $matcher", 45_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }

    private fun openIssue() {
        originalFlags = feeds.readFlags()
        waitFor(hasText("浏览") and hasClickAction()).performClick()
        waitFor(hasTestTag("rss_open")).performClick()
        waitFor(hasTestTag("rss_feeds")).performScrollToNode(hasTestTag("rss_issue_open"))
        ui.onNodeWithTag("rss_issue_open").assertIsDisplayed().performClick()
        waitFor(hasTestTag("rss_issue_form"))
        field("title").performTextReplacement("  $title  ")
    }

    private fun field(name: String) = show(hasTestTag("rss_issue_$name"))

    private fun show(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        if (ui.onAllNodes(matcher).fetchSemanticsNodes().isEmpty()) {
            ui.onNodeWithTag("rss_issue_form").performScrollToNode(matcher)
        }
        val node = ui.onNode(matcher)
        if (ui.onAllNodes(matcher and hasAnyAncestor(hasScrollAction())).fetchSemanticsNodes().isNotEmpty()) {
            node.performScrollTo()
        }
        return node
    }

    private fun choose(feed: IssueFeed) = field("feed_${feed.id}").performClick()

    private fun preview(vararg counts: Pair<IssueFeed, Int>) {
        field("preview").assertIsEnabled().performClick()
        val total = counts.sumOf { it.second }
        waitFor(hasTestTag("rss_issue_total") and hasText("共 $total 篇")).assertIsDisplayed()
        for ((feed, count) in counts) {
            show(hasText("${feed.title} · $count 篇", substring = true)).assertIsDisplayed()
        }
    }

    private fun saveToDocuments() {
        field("save").assertIsEnabled().performClick()
        ui.pickDocumentNode {
            it.className == "android.widget.ImageButton" && it.contentDescription?.toString() in
                setOf("Show roots", "显示根目录", "显示根文件夹")
        }
        ui.pickDocumentNode { it.text?.toString() in setOf(Build.MODEL, "Internal storage", "内部存储空间") }
        ui.pickDocumentNode { it.text?.toString() == "Documents" }
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
            it.text?.toString()?.lowercase() in setOf("save", "保存") }
    }

    private fun verifyDocument(grouped: Boolean, vararg expected: Pair<IssueFeed, IssueArticle>) {
        saveToDocuments()
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val copy = File.createTempFile("rss-issue-", ".epub", ui.activity.cacheDir)
        try {
            ui.waitUntil("Complete EPUB at $path", 30_000) {
                val fd = automation.executeShellCommand("cat $path")
                ParcelFileDescriptor.AutoCloseInputStream(fd).use { input ->
                    copy.outputStream().use { input.copyTo(it) }
                }
                try { ZipFile(copy).use { true } } catch (_: IOException) { false }
            }
            ZipFile(copy).use { it.verifyRssIssue(title, grouped, expected.toList()) }
            val sha = MessageDigest.getInstance("SHA-256").digest(copy.readBytes()).joinToString("") { "%02x".format(it) }
            Log.i("RssIssueQA", "$path ${copy.length()} bytes sha256=$sha; spine=${expected.map { it.second.title }}")
        } finally {
            copy.delete()
        }
        field("back").performClick()
        waitFor(hasTestTag("rss_feeds")).assertIsDisplayed()
    }

    @Test fun groupedExportFollowsTapOrderAndIncludesBothUtcBoundaries() {
        val lower = IssueArticle("Reference zero", "2026-01-09T19:00:00-05:00")
        val read = IssueArticle("Archived calibration", "2026-01-13T10:20:00Z")
        val first = feeds.subscribe("Force standards", lower, read,
            IssueArticle("Earlier sample", "2026-01-09T23:59:59Z"),
            IssueArticle("Undated sample"), IssueArticle("Index only", "2026-01-13T20:00:00Z", hasText = false))
        feeds.markRead(first, read)
        val upper = IssueArticle("Peak pressure", "2026-01-14T07:59:59+08:00")
        val next = IssueArticle("Pressure baseline", "2026-01-12T08:00:00Z")
        val second = feeds.subscribe("Pressure standards", next, upper,
            IssueArticle("Overflow sample", "2026-01-11T16:00:00Z"),
            IssueArticle("Following sample", "2026-01-14T00:00:00Z"))
        feeds.subscribe("Thermal standards", IssueArticle("Unselected channel", "2026-01-13T04:00:00Z"))
        openIssue()
        // Subscriptions list the most recently added feed first. Tap in the opposite order.
        choose(first)
        choose(second)
        field("unread").performClick()
        field("since").performTextReplacement("2026-01-10")
        field("until").performTextReplacement("2026-01-13")
        field("limit").performTextReplacement("2")
        field("order_feed").performClick()
        preview(first to 1, second to 2)
        verifyDocument(true, first to lower, second to upper, second to next)
    }

    @Test fun oldestAcrossFeedsLimitsMostRecentFirstAndPlacesUndatedLast() {
        val early = IssueArticle("Torque transfer", "2026-02-03T12:00:00Z")
        val undated = IssueArticle("Torque addendum")
        val first = feeds.subscribe("Torque standards", undated, early)
        val late = IssueArticle("Load cell trim", "2026-02-05T12:00:00Z")
        val interleaved = IssueArticle("Load cell bridge", "2026-02-02T12:00:00Z")
        val second = feeds.subscribe("Load cells", late, interleaved,
            IssueArticle("Removed by cap", "2026-02-01T12:00:00Z"))
        openIssue()
        choose(first)
        choose(second)
        field("limit").performTextReplacement("2")
        field("order_oldest").performClick()
        preview(first to 2, second to 2)
        verifyDocument(false, second to interleaved, first to early, second to late, first to undated)
    }

    @Test fun newestAcrossFeedsInterleavesArticlesDespiteAnUnrelatedReadMark() {
        val high = IssueArticle("Bridge balance", "2026-03-04T12:00:00Z")
        val low = IssueArticle("Bridge span", "2026-03-02T12:00:00Z")
        val undated = IssueArticle("Bridge addendum")
        val first = feeds.subscribe("Bridge standards", low, undated, high)
        val mid = IssueArticle("Thermal gradient", "2026-03-03T12:00:00Z")
        val second = feeds.subscribe("Thermal standards", mid)
        val excluded = IssueArticle("Flow survey", "2026-03-05T12:00:00Z")
        val other = feeds.subscribe("Flow laboratory", excluded)
        openIssue()
        choose(first)
        choose(second)
        field("order_newest").performClick()
        preview(first to 3, second to 1)
        markBetweenPreviewAndSave(other, excluded)
        verifyDocument(false, first to high, second to mid, first to low, first to undated)
    }

    private fun markBetweenPreviewAndSave(feed: IssueFeed, article: IssueArticle) {
        assertEquals(originalFlags, feeds.readFlags())
        feeds.markRead(feed, article)
        originalFlags = feeds.readFlags()
    }

    @Test fun selectedArticleChangeRequiresAnotherPreviewBeforeSaving() {
        val article = IssueArticle("Probe repeatability", "2026-03-02T00:00:00Z")
        val feed = feeds.subscribe("Gauge laboratory", article)
        openIssue()
        choose(feed)
        field("unread").performClick()
        preview(feed to 1)
        markBetweenPreviewAndSave(feed, article)
        saveToDocuments()
        waitFor(hasText("本期内容已变化", substring = true)).assertExists()
        field("save").assertIsNotEnabled()
        if ("$title.epub" in Shell.run("ls -1 /sdcard/Documents").lines()) {
            assertEquals("A rejected export must not write EPUB bytes", "0", Shell.run("stat -c %s $path").trim())
        }
        preview(feed to 0)
    }

    @Test fun singleSourceNewestIncludesReadTextAndCanRecoverFromEmptyPreview() {
        val recent = IssueArticle("Optical peak", "2026-03-02T00:00:00Z")
        val earlier = IssueArticle("Optical offset", "2026-03-01T00:00:00Z")
        val undated = IssueArticle("Optical addendum")
        val feed = feeds.subscribe("Optics", earlier, undated, recent, IssueArticle("Optical index", hasText = false))
        feeds.markRead(feed, recent)
        openIssue()
        choose(feed)
        field("limit").assert(hasText("20"))
        field("order_newest").performClick()
        field("since").performTextReplacement("2026-04-01")
        preview(feed to 0)
        field("save").assertIsNotEnabled()
        field("since").performTextClearance()
        preview(feed to 3)
        verifyDocument(false, feed to recent, feed to earlier, feed to undated)
    }
}
