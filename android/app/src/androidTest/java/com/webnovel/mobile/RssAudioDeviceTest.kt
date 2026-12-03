package com.webnovel.mobile

import android.os.Process
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import java.io.File
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test

@OptIn(ExperimentalTestApi::class)
class RssAudioDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun dedicatedDevice() {
            check(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".rssenclosureqa"))
            check(Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderRssEnclosure")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private lateinit var engine: EngineGateway
    private lateinit var endpoint: EngineEndpoint
    private lateinit var origin: PyObject
    private val api get() = RssApi(engine, endpoint.port)
    private val checkpoint get() = File(ui.activity.filesDir, "rss168-checkpoint.json")

    @Before fun start() {
        engine = EngineGateway(ui.activity.applicationContext)
        endpoint = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        val py = Python.getInstance()
        val assets = InstrumentationRegistry.getInstrumentation().context.assets
        val module = py.getModule("types").callAttr("ModuleType", "acoustics")
        val script = assets.open("rss_audio/publisher.py").bufferedReader().use { it.readText() }
        py.getModule("builtins").callAttr("exec", script, module["__dict__"])
        fun sample(name: String): PyObject {
            val bytes = assets.open(name).use { it.readBytes() }
            return py.getModule("base64").callAttr("b64decode", Base64.encodeToString(bytes, Base64.NO_WRAP))
        }
        origin = module.callAttr("Publisher", sample("harbour.mp3"), sample("harbour.m4b"))
    }

    @After fun close() {
        ui.activityRule.scenario.close()
        if (::origin.isInitialized) origin.callAttr("close")
        if (::engine.isInitialized) engine.close()
    }

    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(m)
    }
    private fun tag(s: String) = node(hasTestTag(s))
    private fun click(s: String) = node(hasText(s) and hasClickAction() and isEnabled()).performClick()
    private fun openSubscriptions() {
        ui.setContent { MaterialTheme { AppShell(engine, EngineState.Ready(endpoint), "", {}) } }
        click("浏览")
        ui.onNode(hasScrollAction()).performScrollToNode(hasText("发现订阅"))
        click("发现订阅")
        tag("rss_open").performClick()
        tag("rss_feeds")
    }
    private fun openFeed(fid: String) {
        val row = hasTestTag("rss_feed_$fid") and isEnabled()
        tag("rss_feeds").performScrollToNode(row)
        node(row).performClick()
        tag("rss_entries")
    }
    private fun hits() = origin["hits"]!!.asList().map { it.toString() }
    private fun versions(fid: String, eid: String) = runBlocking { api.audio(fid, eid).editions }
    private fun book(id: String) = runBlocking { loadAudiobooks(engine, endpoint).single { it.id == id } }
    private fun playing(): Boolean {
        val uid = ui.activity.applicationInfo.uid
        return Shell.run("dumpsys audio").lineSequence().any {
            it.trimStart().startsWith("AudioPlaybackConfiguration") && "u/pid:$uid/" in it &&
                "state:started" in it && "USAGE_MEDIA" in it
        }
    }
    private fun listen(id: String, start: Long): Long {
        node(hasTestTag("audio_play") and isEnabled())
        node(hasTestTag("audio_clock") and hasText(audioTime(start), substring = true))
        assertFalse(playing())
        click("播放")
        ui.waitUntil(6_000) { playing() }
        SystemClock.sleep(1200)
        click("暂停")
        ui.waitUntil(6_000) { !playing() && book(id).position > start + 750 }
        return book(id).position
    }

    @Test fun subscribeSelectAndListen() {
        val path = "/field.rss"
        runBlocking { api.feeds().singleOrNull { it.url == "https://acoustics.example$path" }?.let { api.delete(it.id) } }
        openSubscriptions()
        tag("rss_url").performTextReplacement("https://acoustics.example$path")
        tag("rss_add").performClick()
        node(hasText("已添加订阅"))
        val feed = runBlocking { api.feeds().single { it.url.endsWith(path) } }
        openFeed(feed.id)
        val rows = runBlocking { api.entries(feed.id, 0, false).second.items }
        assertEquals(3, rows.size)
        assertFalse(rows.single { it.title == "仪器记录" }.hasAudio)
        val eid = rows.single { it.title == "港口声样" }.id
        click("港口声样")
        node(hasText("预计 48384 字节", substring = true))
        node(hasText("标为未读"))
        assertEquals(listOf(path), hits())
        tag("rss_audio_save").performClick()
        tag("rss_audio_copy_1").performClick()
        val id = versions(feed.id, eid).single().id
        assertEquals(0L, book(id).position)
        val saved = listen(id, 0)
        assertEquals(listOf(path, "/take1.mp3"), hits())
        checkpoint.writeText(JSONObject().put("fid", feed.id).put("eid", eid).put("book", id).put("stop", saved)
            .put("pid", Process.myPid()).toString())
        Log.i("RssAudioQA", "first pid=${Process.myPid()} stop=$saved media_requests=1")
    }

    @Test fun coldOfflineSameEpisode() {
        check(NetState.header(ui.activity) == "offline_confirmed")
        origin.put("offline", true)
        val prior = JSONObject(checkpoint.readText())
        assertNotEquals(prior.getInt("pid"), Process.myPid())
        openSubscriptions()
        openFeed(prior.getString("fid"))
        click("港口声样")
        tag("rss_audio_copy_1").performClick()
        val id = prior.getString("book")
        val saved = prior.getLong("stop")
        assertEquals(saved, book(id).position)
        val resumed = listen(id, saved)
        assertTrue(hits().isEmpty())
        checkpoint.writeText(prior.put("resumed", resumed).toString())
        Log.i("RssAudioQA", "cold pid=${Process.myPid()} restored=$saved resumed=$resumed publisher_requests=0")
    }

    @Test fun refreshedEditionsAndFailedDownload() {
        val prior = JSONObject(checkpoint.readText())
        val fid = prior.getString("fid")
        val eid = prior.getString("eid")
        openSubscriptions()
        openFeed(fid)
        click("刷新订阅")
        ui.waitUntil(8_000) { hits().size == 1 }
        node(hasText("刷新订阅") and isEnabled())
        assertEquals(3, runBlocking { api.entries(fid, 0, false).second.items.size })
        assertEquals(1, versions(fid, eid).size)
        origin.put("replaced", true)
        click("刷新订阅")
        ui.waitUntil(8_000) { runBlocking { api.audio(fid, eid).changed } }
        click("港口声样")
        node(hasText("出版方已更改附件", substring = true))
        node(hasText("大小未知", substring = true))
        tag("rss_audio_budget").performTextReplacement("1")
        tag("rss_audio_save").performClick()
        node(hasText("超过本集下载上限", substring = true))
        assertEquals(1, versions(fid, eid).size)
        tag("rss_audio_budget").performTextReplacement("64")
        tag("rss_audio_save").performClick()
        tag("rss_audio_copy_2")
        val copies = versions(fid, eid)
        assertEquals("m4b", copies[0].format)
        assertEquals(0L, copies[0].position)
        assertEquals(prior.getString("book"), copies[1].id)
        assertEquals(prior.getLong("resumed"), copies[1].position)
        tag("rss_back").performClick()
        click("失效录音")
        tag("rss_audio_save").performClick()
        node(hasText("无法获取出版方音频", substring = true))
        node(hasText("原始测量摘要。"))
        Log.i("RssAudioQA", "copies=2 old=${prior.getLong("resumed")} new=0 hits=${hits()}")
    }
}
