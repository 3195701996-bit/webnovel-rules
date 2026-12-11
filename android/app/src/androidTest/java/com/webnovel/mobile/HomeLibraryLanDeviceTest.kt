package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.os.Process
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import java.io.File
import java.net.URI
import java.security.MessageDigest
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test

/** A real independent HTTPS Komga over the phone's LAN, never a USB reverse. */
class HomeLibraryLanDeviceTest {
    @get:Rule val ui = createEmptyComposeRule()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val phase get() = InstrumentationRegistry.getArguments().getString("homeLan")
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private lateinit var fixture: JSONObject
    private var tls: PyObject? = null
    private lateinit var host: MainActivity
    private val marker get() = File(ctx.filesDir,"home086-lan-proof.json")

    @Before fun dedicated() {
        assumeTrue(phase in setOf("seed","cold","reconnect"))
        check(ctx.packageName == "com.webnovel.mobile.inboxqa")
        fixture=JSONObject(File(ctx.cacheDir,"private-opds-fixture.json").readText())
        check(fixture.getString("transport")=="physical-lan")
        val uri=URI(fixture.getString("base_url"))
        check(uri.scheme=="https" && uri.host!="127.0.0.1" && uri.host!="localhost")
        // Launch only this disposable app. ActivityScenario's EmptyActivity
        // is intercepted by Vivo and is unrelated to the LAN reading scenario.
        val launch=inst.uiAutomation.executeShellCommand("am start -W -n ${ctx.packageName}/com.webnovel.mobile.MainActivity")
        val output=android.os.ParcelFileDescriptor.AutoCloseInputStream(launch).bufferedReader().use { it.readText() }
        check(!output.contains("Error:")) { output }
        ui.waitUntil("Owned QA activity resumed",30_000) {
            ui.runOnUiThread {
                ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
                    .filterIsInstance<MainActivity>().firstOrNull()?.also { host=it } != null
            }
        }
        ep=runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        if(phase!="cold") {
            val py=Python.getInstance()
            tls=py.getModule("types").callAttr("ModuleType","home086_lan_trust")!!
            tls!!.put("ca",File(ctx.cacheDir,"private-opds-authority.pem").absolutePath)
            tls!!.put("url",fixture.getString("base_url"))
            py.getModule("builtins").callAttr("exec","""
                import ssl, socket
                from urllib.parse import urlsplit
                original_factory = ssl.create_default_context
                original_https_factory = ssl._create_default_https_context
                def fixture_context(*args, **kwargs):
                    context = original_factory(*args, **kwargs)
                    context.load_verify_locations(cafile=ca)
                    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
                    return context
                ssl.create_default_context = fixture_context
                ssl._create_default_https_context = fixture_context
                endpoint=urlsplit(url)
                with socket.create_connection((endpoint.hostname, endpoint.port), timeout=5) as raw:
                    assert raw.getpeername()[0] == endpoint.hostname
                    with fixture_context().wrap_socket(raw,server_hostname=endpoint.hostname) as secure:
                        assert secure.getpeercert()
                print('HOME086 LAN TLS peer verified; certificate and hostname required')
            """.trimIndent(),tls!!["__dict__"])
        }
        // The previous phase intentionally ends inside the restored reader. Wait
        // for its actual content before Back: sending Back during startup can
        // instead finish the activity and send the test to the launcher.
        wait(hasTestTag("nav_shelf") or hasTestTag("manga_pages") or hasTestTag("manga_pager"))
        if(ui.onAllNodesWithTag("nav_shelf").fetchSemanticsNodes().isEmpty()) {
            if(phase=="reconnect") {
                actualPage(Triple(0f,0f,.502f));controls()
                wait(hasTestTag("reader_progress_label") and hasText("3/3页",substring=true))
            }
            controls()
            wait(hasContentDescription("返回") and hasClickAction()).performClick()
            wait(hasTestTag("manga_detail_list") or hasTestTag("nav_shelf"))
        }
        root()
    }
    @After fun close() {
        tls?.let {
            Python.getInstance().getModule("ssl").put("create_default_context",it["original_factory"])
            Python.getInstance().getModule("ssl").put("_create_default_https_context",it["original_https_factory"])
        }
        if(::host.isInitialized) ui.runOnUiThread { host.finishAndRemoveTask() }
        gateway.close()
    }
    private fun wait(m:SemanticsMatcher):SemanticsNodeInteraction {
        ui.waitUntil(m.description,40_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun click(text:String)=wait(hasText(text) and hasClickAction() and isEnabled()).performClick()
    private fun back() { pressDetailBack();ui.waitForIdle() }
    private fun root() {
        repeat(10) {
            if(ui.onAllNodesWithTag("nav_shelf").fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty()) return
            back()
        }
        wait(hasTestTag("nav_shelf"))
    }
    private fun home() {
        root();wait(hasTestTag("nav_browse")).performClick()
        wait(hasTestTag("browse_list")).performScrollToNode(hasTestTag("home_library_open"))
        wait(hasTestTag("home_library_open")).performClick()
        wait(hasTestTag("home_library_list"))
    }
    private fun get(path:String)=runBlocking { gateway.httpText(ep.port,path).catalogData() }
    private fun api()=HomeLibraryApi(gateway,ep.port)
    private fun screenshot(name:String) {
        val image=inst.uiAutomation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null),"home086-$phase-$name.png").outputStream().use {
            assertTrue(image.compress(Bitmap.CompressFormat.PNG,100,it))
        } } finally { image.recycle() }
    }
    private fun actualPage(rgb:Triple<Float,Float,Float>) {
        val pages=wait(hasTestTag("manga_pages") or hasTestTag("manga_pager"))
        ui.waitUntil("Actual original page at viewport center",30_000) {
            val p=pages.captureToImage().toPixelMap();var hits=0;var samples=0
            for(y in p.height/3 until p.height*2/3 step 22) for(x in p.width/3 until p.width*2/3 step 22) {
                val c=p[x,y];samples++
                if(kotlin.math.abs(c.red-rgb.first)<.035f && kotlin.math.abs(c.green-rgb.second)<.035f && kotlin.math.abs(c.blue-rgb.third)<.035f) hits++
            }
            samples>0 && hits.toDouble()/samples>.9
        }
    }
    private fun controls() {
        val canvas=wait(hasTestTag("manga_pages") or hasTestTag("manga_pager"))
        val before=canvas.fetchSemanticsNode().boundsInRoot
        ui.tapReaderCenterAndShowControls()
        assertEquals("Reader chrome must overlay, never resize the canvas",before,canvas.fetchSemanticsNode().boundsInRoot)
    }
    private fun setPage(value:Float) {
        wait(hasTestTag("reader_progress_slider")).performSemanticsAction(SemanticsActions.SetProgress) { assertTrue(it(value)) }
    }
    private fun originals(work:String):JSONObject {
        val expected=listOf(Color.rgb(0,128,128),Color.rgb(255,165,0),Color.rgb(0,0,128))
        val rows=OfflineStore.mangaChapters(ctx,"komga",work)
        assertEquals(listOf(3,3),rows.map{it.second.size})
        val proof=JSONObject()
        for((chapter,pages) in rows) for((index,file) in pages.withIndex()) {
            val image=requireNotNull(BitmapFactory.decodeFile(file.absolutePath))
            try { assertEquals(386,image.width);assertEquals(570,image.height);assertEquals(expected[index],image.getPixel(16,16)) }
            finally { image.recycle() }
            proof.put("$chapter:$index",MessageDigest.getInstance("SHA-256").digest(file.readBytes()).joinToString(""){"%02x".format(it)})
        }
        return proof
    }
    private fun cached(saved:JSONObject) {
        root();ui.openCachedShelf()
        val tag=hasTestTag("manga_cached:komga:${saved.getString("work")}")
        wait(hasTestTag("shelf_cached_list")).performScrollToNode(tag);wait(tag).performClick()
        wait(hasTestTag("manga_read_primary")).performClick()
    }
    private fun pending(connection:String):Int {
        val py=Python.getInstance()
        return py.getModule("engine.komga_progress").callAttr("pending_count",
            py.getModule("engine.config")["MANGA_STATE_DIR"],connection).toInt()
    }
    private fun pendingPage(connection:String, page:Int):Boolean {
        val py=Python.getInstance()
        val scope=py.getModule("types").callAttr("ModuleType","home086_pending_probe")!!
        scope.put("directory",py.getModule("engine.config")["MANGA_STATE_DIR"])
        scope.put("connection",connection);scope.put("page",page)
        py.getModule("builtins").callAttr("exec","""
            from engine.komga_progress import _positions
            with _positions(directory) as db:
                rows = db.execute('SELECT page, pending FROM positions WHERE connection=?', (connection,)).fetchall()
                matched = len(rows) == 1 and rows[0]['page'] == page and rows[0]['pending'] == 1
        """.trimIndent(),scope["__dict__"])
        return requireNotNull(scope["matched"]).toBoolean()
    }

    @Test fun directHttpsImportOfflineProcessAndReconnect() {
        if(phase=="seed") {
            assertEquals(0,get("/api/home-libraries/connections").getJSONArray("items").length())
            home();click("连接 Komga 服务器")
            ui.onNodeWithTag("home_connection_name").performTextReplacement("局域网测绘书库")
            ui.onNodeWithTag("home_connection_url").performTextReplacement(fixture.getString("base_url"))
            ui.onNodeWithTag("home_connection_key").performTextReplacement("incorrect-key")
            click("验证并连接");wait(hasText("账号或密钥无权访问",substring=true))
            ui.onNodeWithTag("home_connection_key").performTextReplacement(fixture.getString("first"))
            click("验证并连接");click("海岸图册");click("海岸交班簿")
            val connection=get("/api/home-libraries/connections").getJSONArray("items").getJSONObject(0).getString("id")
            val library=runBlocking { api().load(Dest.HomeLibraries(connection),1,"") }.items.single{it.title=="海岸图册"}
            val series=runBlocking { api().load(Dest.HomeLibraries(connection,library=library.id),1,"") }.items.single{it.title=="海岸交班簿"}
            wait(hasTestTag("manga_read_primary")).performClick()
            actualPage(Triple(0f,.502f,.502f));controls();setPage(1f)
            actualPage(Triple(1f,.647f,0f));wait(hasTestTag("reader_progress_label") and hasText("2/3页",substring=true))
            screenshot("remote-page2");wait(hasContentDescription("返回") and hasClickAction()).performClick()
            wait(hasTestTag("manga_detail_list")).performScrollToNode(hasText("下载") and hasClickAction())
            click("下载")
            wait(hasTestTag("manga_detail_list")).performScrollToNode(hasText("补齐下载"))
            click("补齐下载")
            ui.waitUntil("Two complete downloaded volumes",60_000) { OfflineStore.manga(ctx).any{it.source=="komga" && it.comicId==series.id && it.imageCount==6} }
            val saved=JSONObject().put("connection",connection).put("work",series.id).put("pid",Process.myPid())
                .put("hashes",originals(series.id))
            marker.writeText(saved.toString())
            println("HOME086 seed directLAN=true TLSverified=true volumes=2 decodedPages=6 activePage=2/3 pid=${Process.myPid()}")
        } else {
            val saved=JSONObject(marker.readText());assertNotEquals(saved.getInt("pid"),Process.myPid())
            assertEquals(saved.getJSONObject("hashes").toString(),originals(saved.getString("work")).toString())
            val connection=saved.getString("connection")
            if(phase=="cold") {
                cached(saved);actualPage(Triple(1f,.647f,0f));controls()
                wait(hasTestTag("reader_progress_label") and hasText("2/3页",substring=true));setPage(2f)
                actualPage(Triple(0f,0f,.502f));wait(hasTestTag("reader_progress_label") and hasText("3/3页",substring=true))
                ui.waitUntil("Actual page 3 persisted for reconnect",30_000){pendingPage(connection,3)}
                ui.waitUntil("Reading-page route persisted at page 3",20_000) {
                    (ReadingPages(ctx).active?.dest as? Dest.Manga)?.page==3
                }
                screenshot("offline-page3");saved.put("pid",Process.myPid());marker.writeText(saved.toString())
                println("HOME086 cold newProcess=true stoppedProducer=true activePage=3/3 pending=${pending(connection)} originalSHA=6")
            } else {
                runBlocking { api().sync(connection) }
                ui.waitUntil("Progress acknowledged after reconnect",40_000) {
                    runBlocking { api().sync(connection) };pending(connection)==0
                }
                home();click("局域网测绘书库");click("海岸图册");click("服务器进度")
                wait(hasText("第 3 / 3 页 · 已读完")).assertIsDisplayed()
                screenshot("server-progress")
                root();home();click("更新密钥")
                ui.onNodeWithTag("home_connection_key").performTextReplacement(fixture.getString("second"))
                click("验证并更新");click("返回")
                click("移除连接");click("取消");click("移除连接");click("确认移除")
                wait(hasText("还没有连接家庭书库。"))
                cached(saved);actualPage(Triple(0f,0f,.502f));controls()
                wait(hasTestTag("reader_progress_label") and hasText("3/3页",substring=true));screenshot("removed-local-page3")
                assertEquals(saved.getJSONObject("hashes").toString(),originals(saved.getString("work")).toString())
                println("HOME086 reconnect progress=acknowledged/3/3 rotatedKey=true removedConnection=true localRead=true originalSHA=6")
            }
        }
    }
}
