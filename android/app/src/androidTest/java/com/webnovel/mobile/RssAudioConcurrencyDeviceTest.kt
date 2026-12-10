package com.webnovel.mobile

import android.util.Base64
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import java.net.HttpURLConnection
import java.net.URL
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

/** Actual embedded sqlite and HTTP requests; never use the daily phone library. */
class RssAudioConcurrencyDeviceTest {
    @Test fun simultaneousEpisodeSavesKeepOneCopyAndItsPlayhead() = runBlocking {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        check(context.packageName.endsWith(".inboxqa"))
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val engine = EngineGateway(context)
        var origin: PyObject? = null
        try {
            val endpoint = (engine.connect() as EngineState.Ready).endpoint
            val py = Python.getInstance()
            val assets = instrumentation.context.assets
            val mp3 = assets.open("harbour.mp3").use { it.readBytes() }
            val m4b = assets.open("harbour.m4b").use { it.readBytes() }
            val module = py.getModule("types").callAttr("ModuleType", "concurrent_publisher")
            val script = assets.open("rss_audio/publisher.py").bufferedReader().use { it.readText() }
            py.getModule("builtins").callAttr("exec", script, module["__dict__"])
            fun bytes(value: ByteArray) = py.getModule("base64")
                .callAttr("b64decode", Base64.encodeToString(value, Base64.NO_WRAP))
            origin = module.callAttr("Publisher", bytes(mp3), bytes(m4b))
            val api = RssApi(engine, endpoint.port)
            val feed = api.add("https://acoustics.example/concurrent.rss").first
            val episode = api.entries(feed.id, 0, false).second.items.single { it.title == "港口声样" }
            val path = "/api/rss/${feed.id}/entries/${episode.id}/audio"
            val revision = api.audio(feed.id, episode.id).current!!.revision
            val payload = JSONObject().put("revision", revision).put("budget_bytes", mp3.size).toString()
            suspend fun downloadWave() = coroutineScope {
                List(4) {
                    async(Dispatchers.IO) {
                        val response = engine.httpPost(endpoint.port, path, payload)
                        assertEquals(response.body, 200, response.code)
                        JSONObject(response.body)
                    }
                }.awaitAll()
            }
            val first = downloadWave()
            assertEquals(1, first.count { it.getBoolean("created") })
            val id = first.first().getString("id")
            assertTrue(first.all { it.getString("id") == id })
            assertEquals(1, api.audio(feed.id, episode.id).editions.size)
            val saved = engine.httpPost(endpoint.port, "/api/audiobooks/$id/progress",
                JSONObject().put("position_ms", 1234).put("speed", 1).put("revision", 0).toString())
            assertEquals(saved.body, 200, saved.code)
            val second = downloadWave()
            assertTrue(second.all { !it.getBoolean("created") && it.getString("id") == id })
            val copy = api.audio(feed.id, episode.id).editions.single()
            assertEquals(id, copy.id)
            assertEquals(1234L, copy.position)
            val connection = URL(endpoint.origin + "/api/audiobooks/$id/audio").openConnection() as HttpURLConnection
            try {
                connection.connectTimeout = 5000
                connection.readTimeout = 5000
                connection.setRequestProperty("Cookie", "${EngineGateway.COOKIE_NAME}=${endpoint.token}")
                assertEquals(200, connection.responseCode)
                assertArrayEquals(mp3, connection.inputStream.use { it.readBytes() })
            } finally { connection.disconnect() }
            println("RSS_CONCURRENT first=4 second=4 copies=1 created=1 position=${copy.position} bytes=${mp3.size}")
        } finally {
            origin?.callAttr("close")
            engine.stopEngine()
            engine.close()
        }
    }
}
