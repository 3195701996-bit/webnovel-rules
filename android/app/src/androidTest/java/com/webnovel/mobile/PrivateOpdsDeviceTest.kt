package com.webnovel.mobile

import android.graphics.Bitmap
import android.os.Process
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import com.chaquo.python.Python
import com.chaquo.python.PyObject
import java.io.File
import java.security.MessageDigest
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test

/** Actual independent HTTPS OPDS producer, then a new process with that producer stopped.
 * Only disposable QA-package files are used; no trust roots or daily reader data are changed. */
class PrivateOpdsDeviceTest {
    @get:Rule val ui = createEmptyComposeRule()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val phase get() = InstrumentationRegistry.getArguments().getString("privateOpds")
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private lateinit var fixture: JSONObject
    private var tlsScope: PyObject? = null
    private lateinit var host: MainActivity
    private val marker get() = File(ctx.filesDir, "private-opds-proof.json")

    @Before fun dedicated() {
        assumeTrue(phase in setOf("seed", "cold", "reconnect"))
        check(ctx.packageName == "com.webnovel.mobile.inboxqa")
        val file = File(ctx.cacheDir, "private-opds-fixture.json")
        check(file.isFile) { "Provision the isolated producer fixture first" }
        fixture = JSONObject(file.readText())
        val launch=inst.uiAutomation.executeShellCommand("am start -W -n ${ctx.packageName}/com.webnovel.mobile.MainActivity")
        val output=android.os.ParcelFileDescriptor.AutoCloseInputStream(launch).bufferedReader().use { it.readText() }
        check(!output.contains("Error:")) { output }
        resumedHost()
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        if (phase != "cold") {
            val ca = File(ctx.cacheDir, "private-opds-authority.pem")
            check(ca.isFile)
            val py=Python.getInstance()
            val scope=py.getModule("types").callAttr("ModuleType","opds084_trust")!!
            tlsScope=scope
            scope.put("ca",ca.absolutePath)
            scope.put("url",fixture.getString("url"))
            py.getModule("builtins").callAttr("exec", """
                import ssl, socket
                from urllib.parse import urlsplit
                original_factory = ssl.create_default_context
                def fixture_context(*args, **kwargs):
                    context = original_factory(*args, **kwargs)
                    context.load_verify_locations(cafile=ca)
                    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
                    return context
                ssl.create_default_context = fixture_context
                endpoint = urlsplit(url)
                with socket.create_connection((endpoint.hostname, endpoint.port), timeout=5) as raw:
                    if endpoint.hostname.replace('.', '').isdigit():
                        assert raw.getpeername()[0] == endpoint.hostname
                    with fixture_context().wrap_socket(raw, server_hostname=endpoint.hostname) as tls:
                        assert tls.getpeercert()
            """.trimIndent(),scope["__dict__"])
        }
        wait(hasTestTag("nav_shelf") or hasTestTag("manga_pages") or hasTestTag("manga_pager"))
        if(ui.onAllNodesWithTag("nav_shelf").fetchSemanticsNodes().isEmpty()) {
            ui.tapReaderCenterAndShowControls()
            wait(hasContentDescription("返回") and hasClickAction()).performClick()
            wait(hasTestTag("nav_shelf") or hasTestTag("manga_detail_list"))
        }
        root()
        println("OPDS084 ready phase=$phase")
    }

    @After fun close() {
        tlsScope?.let { Python.getInstance().getModule("ssl").put("create_default_context",it["original_factory"]) }
        if(::host.isInitialized) ui.runOnUiThread { host.finishAndRemoveTask() }
        gateway.close()
    }

    private fun resumedHost(previous: MainActivity? = null) {
        ui.waitUntil("Owned OPDS activity resumed",30_000) {
            ui.runOnUiThread {
                ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
                    .filterIsInstance<MainActivity>().firstOrNull { it !== previous }?.also { host=it } != null
            }
        }
    }

    private fun wait(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 40_000) {
            ui.onAllNodes(matcher).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onAllNodes(matcher).onFirst()
    }
    private fun click(text: String) = wait(hasText(text) and hasClickAction() and isEnabled()).performClick()
    private fun root() {
        repeat(8) {
            when {
                ui.onAllNodesWithTag("opds_catalog_list").fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty() -> click("← 返回")
                ui.onAllNodesWithTag("opds_private_name").fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty() -> click("返回在线书目")
                ui.onAllNodesWithTag("nav_shelf").fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty() -> return
                else -> pressDetailBack()
            }
            ui.waitForIdle()
        }
        wait(hasTestTag("nav_shelf"))
    }
    private fun book(kind: String, suffix: String = ""): JSONObject = runBlocking {
        gateway.httpText(ep.port, bookPath(kind, suffix)).catalogData()
    }
    private fun connections() = runBlocking { gateway.httpText(ep.port, "/api/opds/connections").catalogData().getJSONArray("items") }
    private fun screenshot(name: String) {
        val image = inst.uiAutomation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null), "opds084-$phase-$name.png").outputStream().use {
            check(image.compress(Bitmap.CompressFormat.PNG,100,it))
        } } finally { image.recycle() }
    }
    private fun catalog() {
        root(); wait(hasTestTag("nav_shelf")).performClick()
        // An empty shelf has its import/catalog actions directly, without cache tabs.
        ui.waitUntil("Shelf data ready before choosing its pane",30_000) {
            ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty() ||
                ui.onAllNodesWithText("书架还是空的").fetchSemanticsNodes().isNotEmpty()
        }
        if (ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty()) {
            click("已缓存")
            wait(hasTestTag("shelf_cached_list")).performScrollToNode(hasText("在线书目"))
        }
        click("在线书目")
        // Returning to the shelf may restore the previous catalog location.
        // Navigate its visible back stack instead of clicking a background shelf action.
        repeat(5) {
            wait(hasText("私人书目") or hasText("Komga OPDS catalog") or hasText("Latest books"))
            if(ui.onAllNodesWithText("私人书目").fetchSemanticsNodes().isNotEmpty()) return
            click("← 返回")
        }
        error("Private catalog home was not reached")
    }
    private fun latest() {
        catalog(); click("HTTPS 测绘资料")
        enterLatest()
    }
    private fun enterLatest() {
        // The first network frame is empty; later rows may be outside the lazy viewport.
        try {
            ui.waitUntil("Actual latest-books navigation",40_000) {
                runCatching { ui.onNodeWithTag("opds_catalog_list").performScrollToNode(hasText("Latest books")) }.isSuccess
            }
        } catch(failure:Throwable) {
            screenshot("navigation-failed")
            val text=ui.onAllNodes(SemanticsMatcher.keyIsDefined(SemanticsProperties.Text),useUnmergedTree=true).fetchSemanticsNodes()
                .flatMap { it.config[SemanticsProperties.Text] }.joinToString("\n") { it.text }
            val row=connections().getJSONObject(0)
            val reply=runBlocking { gateway.httpPost(ep.port,"/api/opds/browse",JSONObject().put("connection",row.getString("id"))
                .put("revision",row.getInt("revision")).put("url",row.getString("url")).toString()) }
            File(ctx.cacheDir,"opds-navigation-diagnostic.json").writeText(JSONObject().put("text",text).put("code",reply.code)
                .put("body",reply.body).toString())
            throw failure
        }
        click("Latest books")
    }
    private fun acquire(title: String) {
        val item = hasTestTag("opds_book:$title")
        ui.waitUntil("Publication loaded from actual producer",30_000) {
            runCatching { ui.onNodeWithTag("opds_catalog_list").performScrollToNode(item) }.isSuccess
        }
        wait(hasClickAction() and isEnabled() and hasAnyAncestor(item) and hasText("加入书架", substring = true)).performClick()
    }
    private fun page(color: Triple<Float,Float,Float>) {
        val pages = wait(hasTestTag("manga_pager") or hasTestTag("manga_pages"))
        ui.waitUntil("Actual source pixels",30_000) {
            val p = pages.captureToImage().toPixelMap()
            var hits=0; var samples=0
            // An adjacent page at the bottom is not evidence of the active page.
            for(y in p.height/3 until p.height*2/3 step 22) for(x in p.width/3 until p.width*2/3 step 22) {
                val c=p[x,y]
                samples++
                if(kotlin.math.abs(c.red-color.first)<.035f && kotlin.math.abs(c.green-color.second)<.035f && kotlin.math.abs(c.blue-color.third)<.035f) hits++
            }
            samples>0 && hits.toDouble()/samples>.9
        }
    }
    private fun readComic(second: Boolean) {
        wait(hasTestTag("manga_read_primary")).performClick()
        if(second) page(Triple(1f,.647f,0f))
        ui.tapReaderCenterAndShowControls()
        if(!second) {
            // Material returns false for an already-selected value. Actual
            // first-page pixels below prove the position in either case.
            wait(hasTestTag("reader_progress_slider")).performSemanticsAction(SemanticsActions.SetProgress) { it(0f) }
            page(Triple(0f,.502f,.502f))
            wait(hasTestTag("reader_progress_slider")).performSemanticsAction(SemanticsActions.SetProgress) { assertTrue(it(1f)) }
            page(Triple(1f,.647f,0f))
        }
        wait(hasTestTag("reader_progress_label") and hasText("2/3页",substring=true)).assertIsDisplayed()
        screenshot("comic-page2")
        root()
    }
    private fun readNovel(resume: Boolean) {
        if(resume) ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        else {
            wait(hasTestTag("book_detail_list")).performScrollToNode(hasText("第2章 水深"))
            wait(hasText("第2章 水深") and hasAnyAncestor(hasTestTag("book_detail_list"))).performClick()
        }
        wait(hasText("水深数据逐项核对",substring=true)).assertIsDisplayed()
        screenshot("novel-chapter2"); root()
    }
    private fun sha(file: File) = MessageDigest.getInstance("SHA-256").digest(file.readBytes()).joinToString("") { "%02x".format(it) }
    private fun originals(saved: JSONObject) {
        val runtime = OfflineStore.runtimeDir(ctx)
        assertEquals(fixture.getJSONObject("files").getString("第1卷.cbz"),sha(File(runtime,"manga/downloads/local_cbz/${saved.getString("comic")}/original.cbz")))
        assertEquals(fixture.getJSONObject("files").getString("航道测量手记.epub"),sha(File(runtime,"books/${saved.getString("novel")}/original.epub")))
    }

    @Test fun realProviderImportRotationAndOfflineProcessRestart() {
        if(phase=="seed") {
            val leftovers=connections()
            for(i in 0 until leftovers.length()) {
                val row=leftovers.getJSONObject(i)
                check(row.getString("name")=="HTTPS 测绘资料" && row.getString("url")==fixture.getString("url"))
                runBlocking { gateway.httpDelete(ep.port,"/api/opds/connections/${row.getString("id")}?revision=${row.getInt("revision")}").catalogData() }
            }
            assertEquals(0,connections().length())
            catalog(); click("添加私人书目")
            ui.onNodeWithTag("opds_private_name").performTextReplacement("HTTPS 测绘资料")
            ui.onNodeWithTag("opds_private_url").performTextReplacement(fixture.getString("url"))
            ui.onNodeWithTag("opds_private_username").performTextReplacement(fixture.getString("username"))
            ui.onNodeWithTag("opds_private_secret").performTextReplacement("incorrect-fixture-password")
            ui.onNodeWithTag("opds_private_secret").performImeAction()
            wait(hasTestTag("opds_private_save") and isEnabled()).performScrollTo().performClick()
            wait(hasText("拒绝访问",substring=true))
            ui.onNodeWithTag("opds_private_secret").performScrollTo().performTextReplacement(fixture.getString("secret"))
            ui.onNodeWithTag("opds_private_secret").performImeAction()
            wait(hasTestTag("opds_private_save") and isEnabled()).performScrollTo().performClick()
            enterLatest()
            println("OPDS084 Basic saved; real catalog opened")
            acquire("海岸交班簿 1: 海岸交班簿 第1卷")
            wait(hasTestTag("manga_read_primary"))
            val comic=OfflineStore.manga(ctx).single { it.source=="local_cbz" && it.imageCount==3 }
            readComic(false)
            println("OPDS084 comic imported and actual second page rendered")
            latest(); acquire("航道测量手记 1: 航道测量手记")
            wait(hasTestTag("book_detail_list"))
            val novel=OfflineStore.novels(ctx).single { it.name.contains("航道测量手记") }
            readNovel(false)
            val connection=connections().getJSONObject(0)
            val saved=JSONObject().put("pid",Process.myPid()).put("comic",comic.comicId).put("novel",novel.key)
                .put("novelTitle",novel.name).put("connection",connection.getString("id"))
            originals(saved); marker.writeText(saved.toString())
            println("OPDS084 seed HTTPS Basic UI=CBZ+EPUB originalSHA=2 actualPage2+chapter2 pid=${Process.myPid()}")
        } else {
            val saved=JSONObject(marker.readText()); assertNotEquals(saved.getInt("pid"),Process.myPid()); originals(saved)
            if(phase=="cold") {
                ui.openCachedShelf()
                val item=hasTestTag("manga_cached:local_cbz:${saved.getString("comic")}")
                wait(hasTestTag("shelf_cached_list")).performScrollToNode(item); wait(item).performClick()
                readComic(true)
                ui.openCachedNovel(saved.getString("novelTitle")); readNovel(true)
                println("OPDS084 cold producerStopped=true pid=${Process.myPid()} originalSHA=2 comic=orange/page2 novel=chapter2")
            } else {
                catalog(); click("修改连接"); click("API 密钥")
                ui.onNodeWithTag("opds_private_secret").performTextReplacement("not-saved-across-rotation")
                val previous=host
                ui.runOnUiThread { previous.recreate() }
                resumedHost(previous)
                wait(hasTestTag("opds_private_secret")).assert(SemanticsMatcher.expectValue(SemanticsProperties.EditableText, androidx.compose.ui.text.AnnotatedString("")))
                ui.onNodeWithTag("opds_private_secret").performScrollTo().performTextReplacement(fixture.getString("first"))
                ui.onNodeWithTag("opds_private_secret").performImeAction()
                wait(hasTestTag("opds_private_save") and isEnabled()).performScrollTo().performClick()
                enterLatest()
                wait(hasText("航道测量手记 1: 航道测量手记"))
                val row=connections().getJSONObject(0)
                assertEquals(saved.getString("connection"),row.getString("id")); assertEquals(2,row.getInt("revision")); assertEquals("api_key",row.getString("auth"))
                click("← 返回"); click("← 返回"); click("移除连接"); click("取消"); click("移除连接"); click("确认移除")
                ui.waitUntil("Connection removal acknowledged",30_000) { connections().length()==0 }
                assertEquals(0,connections().length())
                root(); ui.openCachedNovel(saved.getString("novelTitle")); readNovel(true)
                originals(saved)
                println("OPDS084 reconnect X-API-Key rotation=edit-preserved/secret-cleared revision=2 removed=connection-only localEPUB=chapter2")
            }
        }
    }
}
