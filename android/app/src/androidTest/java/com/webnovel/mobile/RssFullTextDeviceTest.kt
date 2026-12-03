package com.webnovel.mobile

import android.os.Process
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import java.io.File
import java.util.UUID
import java.util.zip.ZipInputStream
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
@OptIn(ExperimentalTestApi::class)
class RssFullTextDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun dedicatedDevice() {
            val ctx = InstrumentationRegistry.getInstrumentation().targetContext
            check(ctx.packageName.endsWith(".inboxqa"))
            check(Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderRss159")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private lateinit var engine: EngineGateway
    private lateinit var endpoint: EngineEndpoint
    private lateinit var origin: PyObject
    private val api get() = RssApi(engine, endpoint.port)
    private val checkpoint get() = File(ui.activity.filesDir, "qa-rss159-checkpoint.json")

    @Before fun start() {
        engine = EngineGateway(ui.activity.applicationContext)
        endpoint = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        val scope = Python.getInstance().getModule("types").callAttr("ModuleType", "survey")
        val script = InstrumentationRegistry.getInstrumentation().context.assets
            .open("rss_fulltext/survey.py").bufferedReader().use { it.readText() }
        Python.getInstance().getModule("builtins").callAttr("exec", script, scope["__dict__"])
        origin = scope.callAttr("Publisher")
    }

    @After fun stop() {
        ui.activityRule.scenario.close()
        if (::origin.isInitialized) origin.callAttr("close")
        if (::engine.isInitialized) engine.close()
    }

    private fun waitFor(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil("出现 ${matcher.description}", 30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }

    private fun tag(name: String) = waitFor(hasTestTag(name))

    private fun openSubscriptions() {
        ui.setContent { MaterialTheme { AppShell(engine, EngineState.Ready(endpoint), "", {}) } }
        waitFor(hasText("浏览") and hasClickAction()).performClick()
        ui.onNode(hasScrollAction()).performScrollToNode(hasText("发现订阅"))
        waitFor(hasText("发现订阅") and hasClickAction()).performClick()
        tag("rss_open").performClick()
        tag("rss_feeds")
    }

    private fun hits() = origin["hits"]!!.asList().map { it.toString() }

    @Test fun chooseOneFeedAndPreserveReadMarks() {
        val path = "/survey-${UUID.randomUUID()}.rss"
        val otherPath = "/other-${UUID.randomUUID()}.rss"
        val other = runBlocking { api.add("https://bulletins.example$otherPath").first }
        openSubscriptions()
        tag("rss_url").performTextReplacement("https://bulletins.example$path")
        tag("rss_add").performClick()
        waitFor(hasText("已添加订阅"))
        val row = hasText("https://bulletins.example$path") and hasClickAction()
        tag("rss_feeds").performScrollToNode(row)
        waitFor(row).performClick()
        waitFor(hasTestTag("rss_full_text") and isEnabled()).assertIsOff().performClick()
        waitFor(hasTestTag("rss_full_text") and isOn()).assertIsOn()
        val feed = runBlocking { api.feeds().single { it.url.endsWith(path) } }
        assertEquals(3, feed.unread)
        assertTrue(feed.fullText)
        assertFalse(runBlocking { api.feeds().single { it.id == other.id }.fullText })
        assertEquals(listOf(otherPath, path, "/gauge", "/seal"), hits())
        checkpoint.writeText(JSONObject().put("feed", feed.id).put("pid", Process.myPid()).toString())
    }

    @Test fun coldOfflineReaderAndIssueAgree() {
        check(NetState.header(ui.activity) == "offline_confirmed")
        val previous = JSONObject(checkpoint.readText())
        assertNotEquals(previous.getInt("pid"), Process.myPid())
        val fid = previous.getString("feed")
        origin.put("offline", true)
        openSubscriptions()
        val feedRow = hasTestTag("rss_feed_$fid") and hasClickAction()
        tag("rss_feeds").performScrollToNode(feedRow)
        waitFor(feedRow).performClick()
        tag("rss_full_text").assertIsOn()
        val records = listOf(
            Triple("水尺复核", "现场三组测量结果一致，工程师签认了复测记录。", "原站全文"),
            Triple("基准校准", "检定证书和基准偏差均已归档。", "订阅正文"),
            Triple("封存记录", "封存记录仅公布摘要。", "订阅摘要")
        )
        assertEquals(3, runBlocking { api.feeds().single { it.id == fid }.unread })
        for ((title, text, label) in records) {
            waitFor(hasText(title)).performClick()
            waitFor(hasTestTag("rss_article_text") and hasText(text)).assertIsDisplayed()
            waitFor(hasText(label, substring = true)).assertIsDisplayed()
            waitFor(hasText("标为未读")).assertExists()
            tag("rss_back").performClick()
        }
        val draft = RssIssueDraft(title = "河口周刊", feeds = listOf(fid))
        val issue = runBlocking { previewRssIssue(endpoint, draft) }
        assertEquals(3, issue.total)
        val connection = Export.openLocalGet(endpoint.port, endpoint.token, draft.exportPath(issue.revision), 30_000)
        val chapters = try {
            assertEquals(200, connection.responseCode)
            ZipInputStream(connection.inputStream).use { zip ->
                buildList {
                    while (true) {
                        val member = zip.nextEntry ?: break
                        if (member.name.startsWith("EPUB/chapter-") && member.name.endsWith(".xhtml"))
                            add(zip.readBytes().toString(Charsets.UTF_8))
                    }
                }
            }
        } finally { connection.disconnect() }
        assertEquals(3, chapters.size)
        for ((title, text, label) in records) assertTrue(chapters.any { title in it && text in it && label in it })
        assertTrue(hits().isEmpty())
    }
}
