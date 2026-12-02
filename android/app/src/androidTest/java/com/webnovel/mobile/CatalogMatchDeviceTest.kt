package com.webnovel.mobile

import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import java.io.File
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import org.junit.Assume.assumeTrue

class CatalogMatchDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = ui.activity.applicationContext
    private lateinit var gw: EngineGateway
    private lateinit var ep: EngineEndpoint
    private val ns by lazy { Python.getInstance().getModule("builtins").callAttr("dict") }
    private fun python(code: String) = Python.getInstance().getModule("builtins").callAttr("exec",code.trimIndent(),ns)
    private var replay = false

    @Before fun init() {
        assumeTrue(ctx.packageName.endsWith(".catalog091qa") && Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderCatalog091")
        gw = EngineGateway(ctx)
        ep = (runBlocking { gw.connect() } as EngineState.Ready).endpoint
        if (InstrumentationRegistry.getArguments().getString("live") != "true") {
            val dir = File(ctx.cacheDir, "catalog091")
            assumeTrue("需要公开书目的 QA 回读样本", File(dir, "OL3700132M.json").isFile)
            ns.callAttr("__setitem__", "root", dir.absolutePath)
            python("""
                from pathlib import Path
                from urllib.parse import urlsplit, parse_qs
                from engine import open_library as ol
                original = ol._get
                def fetch(url, limit):
                    u = urlsplit(url)
                    if u.path == '/search.json':
                        assert parse_qs(u.query)['isbn'] == ['9780141439518']
                        name = 'search.json'
                    elif u.path == '/books/OL3700132M.json': name = 'OL3700132M.json'
                    elif u.path == '/b/id/15261362-M.jpg': name = '15261362-M.jpg'
                    else: raise AssertionError('unexpected catalog request')
                    return (Path(root)/name).read_bytes()
                ol._json.cache_clear()
                ol.cover.cache_clear()
                ol._get = fetch
            """)
            replay = true
        }
    }
    @After fun cleanup() {
        if (replay) python("""
            ol._get = original
            ol._json.cache_clear()
            ol.cover.cache_clear()
        """)
        if (::gw.isInitialized) gw.close()
    }
    private fun find(m: SemanticsMatcher): SemanticsNodeInteraction {
        try { ui.waitUntil(55_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() } }
        catch (e: ComposeTimeoutException) {
            val roots = ui.onAllNodes(isRoot())
            val tree = roots.fetchSemanticsNodes().indices.joinToString("\n") { roots[it].printToString(14) }
            throw AssertionError("等候 ${m.description}\n$tree",e)
        }
        return ui.onAllNodes(m)[0]
    }
    private fun click(t: String) {
        val n = find(hasText(t) and isEnabled() and hasClickAction())
        if (!n.isDisplayed()) n.performScrollTo()
        n.performClick()
    }
    private fun read(path: String): JSONObject = runBlocking {
        val r = gw.httpText(ep.port,path); check(r.ok) { r.body }; JSONObject(r.body)
    }

    private fun match(base: String, open: () -> Unit) {
        open()
        find(hasTestTag("catalog_isbn") and isEnabled()).performTextInput("1")
        click("搜索书目")
        find(hasText("校验失败",substring=true))
        ui.onNodeWithTag("catalog_isbn").performTextReplacement("9780141439518")
        click("搜索书目")
        find(hasText("OL3700132M",substring=true))
        click("预览此版")
        find(hasText("应用选中字段")).assertIsNotEnabled()
        find(hasText("Pride and Prejudice",substring=true))
        val capture = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
        val name = if (base.startsWith("/api/books/")) "novel" else "manga"
        File(ctx.cacheDir,"catalog091-$name.png").outputStream().use {
            capture.compress(android.graphics.Bitmap.CompressFormat.PNG,100,it)
        }
        capture.recycle()
        click("采用简介")
        find(hasTestTag("catalog_cover_pixels")).performScrollTo().assertIsDisplayed()
        click("采用封面")
        ui.onNodeWithText("应用选中字段").performClick()
        find(hasText("已应用选中字段。"))
        assertTrue(read(base+"/catalog-match").getString("matched").contains("OL3700132M"))
        click("关闭")
        open()
        click("恢复匹配前资料")
        click("确认恢复")
        find(hasText("已恢复匹配前资料。"))
        assertFalse(read(base+"/catalog-match").getBoolean("restorable"))
        click("关闭")
    }
    @Test fun novelDetailSelectEditionAndRestore() {
        val b = SelfTestBook("catalog091-novel", "港口抄本")
        b.create()
        try {
            val base = bookPath(b.bookKey)
            val original = read(base)
            ui.activityRule.scenario.onActivity { it.setContent { MaterialTheme {
                BookDetailScreen(gw,ep,b.bookKey,{}, { _,_,_ -> },localCatalog=true)
            } } }
            var opened = false
            match(base) {
                if (opened) {
                    val result = read(base)
                    assertEquals(original.getString("name"),result.getString("name"))
                    assertEquals(original.getString("author"),result.getString("author"))
                    assertTrue(result.getString("intro").contains("Elizabeth"))
                    val file = File(ctx.filesDir,"runtime/books/${b.bookKey}/assets/"+result.getString("cover_asset"))
                    assertTrue(file.isFile && file.length()>1000)
                }
                ui.novelTool(hasText("匹配外部书目")).performClick()
                opened = true
            }
            assertEquals(original.getString("intro"),read(base).getString("intro"))
        } finally { b.cleanup() }
    }
    @Test fun mangaDetailSelectEditionAndRestore() {
        val b = SelfTestComic()
        b.create()
        val loader = engineImageLoader(ctx,ep)
        try {
            val base = mangaPath(b.sourceKey,b.comicIdValue)
            val personal = base+"/personal-metadata"
            ui.activityRule.scenario.onActivity { it.setContent { MaterialTheme {
                MangaDetailScreen(gw,ep,b.sourceKey,b.comicIdValue,loader,{}, { _,_,_,_,_,_ -> },{},localCatalog=true)
            } } }
            var opened = false
            match(base) {
                if (opened) {
                    val record = read(personal)
                    assertEquals("",record.getString("title"))
                    assertTrue(record.getString("description").contains("Elizabeth"))
                    assertTrue(record.getString("cover").startsWith(base))
                }
                ui.openMangaDetailTools()
                click("匹配外部书目")
                opened = true
            }
            assertEquals("",read(personal).getString("cover"))
        } finally { b.cleanup(); releaseEngineImageLoader(loader) }
    }
}
