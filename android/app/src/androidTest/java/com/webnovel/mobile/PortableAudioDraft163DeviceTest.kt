package com.webnovel.mobile

import android.content.ContentValues
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import android.provider.Settings
import android.util.Log
import android.view.View
import android.view.ViewGroup
import android.view.inputmethod.InputMethodManager
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

class PortableAudioDraft163DeviceTest {
    companion object {
        private const val BOOK = "测绘录音校对.txt"
        private const val DRAFT = "alignment.json"
        private const val AUDIO = "survey.mp3"
        private const val TRACK_ID = "780e4aab78d95c4e60a6784ec465fcafbdb515d241ec5357a9cd26e1575aae64"
        private val expectedDraftHash: String get() = requireNotNull(
            InstrumentationRegistry.getArguments().getString("desktopDraftSha256")
        ) { "请传入桌面原始导出文件的 SHA-256" }

        @BeforeClass @JvmStatic fun requireOfflineFixtureDevice() {
            val ctx = InstrumentationRegistry.getInstrumentation().targetContext
            assumeTrue("专用 #163 验收包", ctx.packageName == "com.webnovel.mobile.draftqa163")
            check(Build.VERSION.SDK_INT == 35 && Build.MODEL == "sdk_gphone64_arm64")
            check(Shell.run("getprop ro.boot.qemu.avd_name").trim() == "AudioDraft163")
            check(Settings.Global.getInt(ctx.contentResolver, Settings.Global.AIRPLANE_MODE_ON) == 1)
            check(ctx.getSystemService(ConnectivityManager::class.java).activeNetwork == null)
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val input get() = File(ctx.cacheDir, "qa163")
    private lateinit var web: WebView

    private fun digest(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
    private fun log(message: String) = Log.i("AudioDraft163", message)

    private fun publish(name: String, type: String, bytes: ByteArray): Uri {
        val resolver = ctx.contentResolver
        val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, type)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }))
        try {
            requireNotNull(resolver.openOutputStream(uri)).use { it.write(bytes) }
            check(resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null) == 1)
            return uri
        } catch (error: Throwable) {
            resolver.delete(uri, null, null)
            throw error
        }
    }

    private fun choose(name: String) {
        val system = inst.uiAutomation
        ui.waitUntil("系统 DocumentsUI 已打开", 20_000) {
            system.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true
        }
        system.waitForIdle(200, 5000)
        if (system.rootInActiveWindow?.findAccessibilityNodeInfosByText(name).orEmpty().none { it.text?.toString() == name }) {
            ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
            ui.pickDownloadsRoot()
        }
        ui.pickDocumentNode { it.text?.toString() == name }
        log("DocumentsUI selected $name")
    }

    private fun findPair(view: View): WebView? {
        if (view is WebView && Uri.parse(view.url.orEmpty()).path == "/novel-audio-pair") return view
        if (view is ViewGroup) for (i in 0 until view.childCount) findPair(view.getChildAt(i))?.let { return it }
        return null
    }

    private fun js(code: String): String {
        val result = ArrayBlockingQueue<String>(1)
        inst.runOnMainSync { web.evaluateJavascript(code) { result.offer(it) } }
        return requireNotNull(result.poll(8, TimeUnit.SECONDS)) { "WebView 无响应" }
    }

    private fun waitFor(condition: String) {
        try {
            ui.waitUntil(condition, 25_000) { js(condition) == "true" }
        } catch (error: androidx.compose.ui.test.ComposeTimeoutException) {
            throw AssertionError("$condition · 页面提示 " + js("document.querySelector('#message')?.textContent"), error)
        }
    }

    private fun enterPair() {
        ui.onNodeWithText("目录").performClick()
        ui.onNodeWithTag("audio_pair_entry").performClick()
        ui.waitUntil("阅读器内的配对页", 30_000) {
            var found: WebView? = null
            inst.runOnMainSync { found = WindowInspector.getGlobalWindowViews().firstNotNullOfOrNull(::findPair) }
            found?.also { web = it } != null
        }
        waitFor("document.querySelector('#workspace')?.hidden === false")
    }

    private fun tap(selector: String) {
        val target = JSONObject.quote(selector)
        js("""(() => { const e = document.querySelector($target);
            e.scrollIntoView({block:'center',behavior:'instant'});
            window.qaLayoutReady = false;
            requestAnimationFrame(() => requestAnimationFrame(() => {window.qaLayoutReady = true;})); })()""")
        waitFor("window.qaLayoutReady === true")
        val xy = JSONArray(js("""(() => {
            const e = document.querySelector($target);
            const r = e.getBoundingClientRect();
            return [(r.left+r.width/2)*devicePixelRatio,(r.top+r.height/2)*devicePixelRatio]
        })()"""))
        val location = IntArray(2)
        inst.runOnMainSync { web.getLocationOnScreen(location) }
        Shell.run("input tap ${location[0] + xy.getDouble(0).toInt()} ${location[1] + xy.getDouble(1).toInt()}")
    }

    private fun field(selector: String, value: String, event: String = "input") {
        js("""(() => {const e=document.querySelector(${JSONObject.quote(selector)});
            e.value=${JSONObject.quote(value)}; e.dispatchEvent(new Event('$event',{bubbles:true}));})()""")
    }

    private fun snapshot(engine: EngineGateway, ep: EngineEndpoint): JSONObject {
        val uri = Uri.parse(JSONTokener(js("location.href")).nextValue() as String)
        val path = bookPath(requireNotNull(uri.getQueryParameter("key")), "/audio-pair") +
            "?chapter_url=" + Uri.encode(requireNotNull(uri.getQueryParameter("chapter_url")))
        val response = runBlocking { engine.httpText(ep.port, path) }
        check(response.ok) { response.body }
        return JSONObject(response.body)
    }

    private fun checkMedia(ep: EngineEndpoint): String {
        val connection = URL("${ep.origin}/api/audiobooks/$TRACK_ID/audio").openConnection() as HttpURLConnection
        try {
            connection.setRequestProperty("X-Mobile-Token", ep.token)
            assertEquals(200, connection.responseCode)
            return connection.inputStream.use { digest(it.readBytes()) }
        } finally { connection.disconnect() }
    }

    @Test fun desktopDraftThroughDocumentsUiAndDurableUndo() {
        val audio = File(input, AUDIO).readBytes()
        val raw = File(input, DRAFT).readBytes()
        val draft = JSONObject(raw.decodeToString())
        val book = File(input, "book.txt").readBytes()
        val truth = JSONArray(File(input, "bounds.json").readText())
        assertEquals(expectedDraftHash, digest(raw))
        assertEquals(TRACK_ID, digest(audio))
        assertEquals(TRACK_ID, draft.getString("track_id"))
        assertEquals(digest(book), draft.getString("edition"))
        assertEquals("ec56dd7e15975d410c32bf3be3de75ad1a1450e5319249340048dbc31b1268a8",
            digest(File(input, "bounds.json").readBytes()))
        assertEquals(4, truth.length())
        val documents = mutableListOf<Uri>()
        val network = ctx.getSystemService(ConnectivityManager::class.java)
        val wentOnline = AtomicBoolean(false)
        val watcher = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) { wentOnline.set(true) }
        }
        network.registerDefaultNetworkCallback(watcher)
        val gateway = EngineGateway(ctx)
        try {
            val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
            documents += publish(BOOK, "text/plain", book)
            documents += publish(AUDIO, "audio/mpeg", audio)
            documents += publish(DRAFT, "application/json", raw)
            val previousAudio = inst.context.assets.open("harbour.mp3").use { it.readBytes() }
            val previousId = digest(previousAudio)
            assertNotEquals(TRACK_ID, previousId)
            documents += publish("prior-harbour.mp3", "audio/mpeg", previousAudio)
            ui.waitUntil("空书架的本地导入按钮", 45_000) {
                ui.onAllNodesWithText("导入 TXT、EPUB 或 CBZ / CBR、PDF").fetchSemanticsNodes().isNotEmpty()
            }
            ui.onNodeWithText("导入 TXT、EPUB 或 CBZ / CBR、PDF").performClick()
            choose(BOOK)
            ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
            ui.waitUntil(25_000) { ui.onAllNodesWithTag("novel_chapter_body").fetchSemanticsNodes().isNotEmpty() }
            enterPair()
            val initial = snapshot(gateway, ep)
            assertEquals("unpaired", initial.getString("status"))
            for (key in listOf("edition", "revision", "chapter_url")) assertEquals(draft.getString(key), initial.getString(key))

            fun importTrack(filename: String, id: String) {
                js("document.querySelector('#upload').closest('details').open=true")
                tap("#upload")
                choose(filename)
                waitFor("!document.querySelector('#confirm-track').disabled")
                tap("#confirm-track")
                waitFor("document.querySelector('#tracks').value === '$id' && document.querySelector('audio').readyState >= 1")
            }
            importTrack("prior-harbour.mp3", previousId)

            // Establish a distinguishable old pairing via the ordinary manual controls.
            js("document.querySelector('#edit').open=true")
            field("#paragraph", "0", "change")
            field("#start", "800")
            field("#end", "2400")
            tap("#mark")
            tap("#save")
            waitFor("document.querySelector('#message').textContent.includes('配对已保存')")
            val old = snapshot(gateway, ep)
            val oldPair = old.getJSONObject("pair")
            assertEquals(previousId, oldPair.getString("track_id"))
            assertEquals(1, oldPair.getJSONArray("cues").length())
            assertEquals(800, oldPair.getJSONArray("cues").getJSONObject(0).getInt("start_ms"))

            importTrack(AUDIO, TRACK_ID)
            assertEquals(TRACK_ID, checkMedia(ep))
            tap("#alignment > summary")
            tap("#draft-file")
            choose(DRAFT)
            waitFor("document.querySelector('#draft-review').hidden === false")
            js("""(async () => {
                const f = document.querySelector('#draft-file').files[0];
                window.qaDraftHash = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', await f.arrayBuffer())),
                    n => n.toString(16).padStart(2,'0')).join('');
            })()""")
            waitFor("window.qaDraftHash === '$expectedDraftHash'")
            log("WebView draft SHA-256 $expectedDraftHash")
            val rows = draft.getJSONArray("rows")
            assertEquals(rows.length().toString(), js("document.querySelectorAll('#draft-rows > li').length"))
            assertEquals("true", js("document.querySelector('#draft-apply').disabled"))
            val pending = js("Array.from(document.querySelectorAll('#draft-rows select'), e => e.value)")
            assertEquals(listOf("review", "review", "review", "review", "include"),
                JSONArray(pending).let { a -> (0 until a.length()).map(a::getString) })
            fun row(index: Int) = "#draft-rows > li:nth-child(${index + 1})"
            for (i in 0 until rows.length()) {
                val data = rows.getJSONObject(i)
                val text = JSONTokener(js("document.querySelector('${row(i)} p').textContent")).nextValue()
                assertEquals(data.getString("text"), text)
            }
            assertEquals("true", js("document.querySelector('${row(2)} small').textContent.includes('漏读')"))
            // Observe decoded audio and the actual player clock, including the automatic pause.
            for (i in listOf(1, 3)) {
                val candidate = rows.getJSONObject(i)
                assertEquals("true", js("document.querySelector('${row(i)} small').textContent.includes('重复')"))
                js("""(() => {const a=document.querySelector('audio'); window.qaClock={};
                    a.addEventListener('playing',() => {qaClock.start=a.currentTime; qaClock.bytes=a.webkitAudioDecodedByteCount;},{once:true});
                    a.addEventListener('pause',() => {qaClock.stop=a.currentTime; qaClock.endBytes=a.webkitAudioDecodedByteCount;},{once:true});})()""")
                tap("${row(i)} button")
                waitFor("qaClock.stop !== undefined")
                val clock = JSONObject(js("qaClock"))
                val start = candidate.getInt("start_ms") / 1000.0
                val end = candidate.getInt("end_ms") / 1000.0
                assertEquals(start, clock.getDouble("start"), .25)
                assertTrue(clock.toString(), clock.getDouble("stop") in end - .04..end + .45)
                assertTrue(clock.toString(), clock.getLong("endBytes") > clock.getLong("bytes"))
                log("preview paragraph ${i + 1} $clock")
            }
            fun assertOld() {
                val live = snapshot(gateway, ep)
                assertEquals(old.getString("version"), live.getString("version"))
                assertEquals(oldPair.toString(), live.getJSONObject("pair").toString())
                assertFalse(live.getBoolean("can_undo_draft"))
            }
            assertOld()
            val included = listOf(0, 1, 3, 4)
            for ((j, i) in included.withIndex()) {
                val bound = truth.getJSONArray(j)
                val startField = "${row(i)} .times label:first-child input"
                if (i == 3) {
                    tap(startField)
                    val start = bound.getInt(0)
                    Shell.run("input keycombination KEYCODE_CTRL_LEFT KEYCODE_A")
                    Shell.run("input text $start")
                    waitFor("document.querySelector('$startField').valueAsNumber === $start")
                    inst.runOnMainSync {
                        ctx.getSystemService(InputMethodManager::class.java).hideSoftInputFromWindow(web.windowToken, 0)
                    }
                } else {
                    field(startField, bound.getInt(0).toString())
                }
                field("${row(i)} .times label:nth-child(2) input", bound.getInt(1).toString())
                field("${row(i)} select", "include", "change")
            }
            assertEquals("true", js("document.querySelector('#draft-apply').disabled"))
            field("${row(2)} select", "skip", "change")
            assertOld()

            // Simulate a changed recording only in this disposable QA app's imported media.
            val media = File(OfflineStore.runtimeDir(ctx), "audiobooks/media")
            val imported = requireNotNull(media.listFiles()).single { it.isFile && digest(it.readBytes()) == TRACK_ID }
            val changed = audio.copyOf().also { it[it.lastIndex] = (it.last().toInt() xor 1).toByte() }
            try {
                imported.writeBytes(changed)
                tap("#draft-apply")
                waitFor("document.querySelector('#message').textContent.includes('录音内容已变化')")
                assertOld()
                log("changed stored MP3 rejected; previous pairing and version retained")
            } finally {
                imported.writeBytes(audio)
            }
            assertEquals(TRACK_ID, checkMedia(ep))
            tap("#draft-apply")
            waitFor("document.querySelector('#message').textContent.includes('已保存核对后的配对')")
            val saved = snapshot(gateway, ep)
            assertTrue(saved.getBoolean("can_undo_draft"))
            val pair = saved.getJSONObject("pair")
            assertEquals(TRACK_ID, pair.getString("track_id"))
            val cues = pair.getJSONArray("cues")
            assertEquals(4, cues.length())
            for ((j, i) in included.withIndex()) {
                val cue = cues.getJSONObject(j)
                assertEquals(i, cue.getInt("paragraph"))
                assertEquals(rows.getJSONObject(i).getString("text"), cue.getString("text"))
                assertEquals(truth.getJSONArray(j).getInt(0), cue.getInt("start_ms"))
                assertEquals(truth.getJSONArray(j).getInt(1), cue.getInt("end_ms"))
            }
            log("confirmed $cues")
            ui.onNodeWithText("返回本章").performClick()
            enterPair()
            assertEquals(pair.toString(), snapshot(gateway, ep).getJSONObject("pair").toString())
            waitFor("document.querySelector('#tracks').value === '$TRACK_ID' && document.querySelector('audio').readyState >= 1")
            tap("#lines li:nth-child(4) button")
            waitFor("Math.abs(document.querySelector('audio').currentTime - 10.717) < .04 && document.querySelector('#paragraph').value === '3'")
            tap("#play")
            waitFor("!document.querySelector('audio').paused && document.querySelector('audio').currentTime > 10.85 && document.querySelector('#lines li:nth-child(4) [aria-current]') !== null")
            log("formal playback paragraph 4 at " + js("document.querySelector('audio').currentTime"))
            tap("#play")
            tap("#alignment > summary")
            tap("#draft-undo")
            waitFor("document.querySelector('#message').textContent.includes('已恢复')")
            ui.onNodeWithText("返回本章").performClick()
            enterPair()
            val restored = snapshot(gateway, ep)
            assertEquals(oldPair.toString(), restored.getJSONObject("pair").toString())
            assertFalse(restored.getBoolean("can_undo_draft"))
            waitFor("document.querySelector('#tracks').value === '$previousId' && document.querySelector('audio').readyState >= 1")
            tap("#lines li:first-child button")
            waitFor("Math.abs(document.querySelector('audio').currentTime - .8) < .04")
            assertEquals(TRACK_ID, checkMedia(ep))
            val sourceHashes = listOf(digest(book), TRACK_ID, expectedDraftHash, previousId)
            for ((uri, expected) in documents.zip(sourceHashes)) {
                assertEquals(expected, ctx.contentResolver.openInputStream(uri)!!.use { digest(it.readBytes()) })
            }
            assertNull(network.activeNetwork)
            assertFalse("运行中出现默认网络", wentOnline.get())
            log("restored $oldPair; media and provider hashes verified offline")
        } finally {
            network.unregisterNetworkCallback(watcher)
            documents.forEach { ctx.contentResolver.delete(it, null, null) }
            gateway.close()
        }
    }
}
