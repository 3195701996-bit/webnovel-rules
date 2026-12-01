package com.webnovel.mobile

import android.graphics.Bitmap
import android.net.Uri
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.math.abs
import kotlin.math.roundToInt

class PublisherLayoutDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val engine by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private lateinit var web: WebView
    private var key = ""
    private val title = "海图校注 " + UUID.randomUUID().toString().take(8)
    private val folder get() = File(OfflineStore.runtimeDir(ctx), "books/$key")

    @Before fun setup() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
    }
    @After fun clean() {
        ui.activityRule.scenario.close()
        if (key.isNotEmpty()) runBlocking { engine.httpDelete(ep.port, bookPath(key)) }
        engine.close()
    }

    private fun importBook(epub: Boolean, openToc: Boolean = true) {
        val f = File.createTempFile("chart-", if (epub) ".epub" else ".txt", ctx.cacheDir)
        try {
            if (!epub) f.writeText("第一章 潮位\n潮位对照\n$title")
            else ZipOutputStream(f.outputStream()).use { zip ->
                fun member(name: String, data: ByteArray) {
                    zip.putNextEntry(ZipEntry(name)); zip.write(data); zip.closeEntry()
                }
                fun entry(name: String, data: String) = member(name, data.toByteArray())
                entry("mimetype", "application/epub+zip")
                entry("META-INF/container.xml", """<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
                    <rootfile full-path="OPS/book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>""")
                entry("OPS/book.opf", """<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
                    <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">$title</dc:identifier><dc:title>$title</dc:title><dc:language>zh</dc:language></metadata>
                    <manifest><item id="body" href="survey.xhtml" media-type="application/xhtml+xml"/>
                    <item id="notes" href="notes.xhtml" media-type="application/xhtml+xml"/>
                    <item id="style" href="chart.css" media-type="text/css"/>
                    <item id="pic" href="survey.jpg" media-type="image/jpeg"/></manifest>
                    <spine><itemref idref="body"/></spine></package>""")
                fun rows(from: Int, to: Int) = (from..to).joinToString("") { "<p>海岸测点 $it · 记录潮差与观测时间。</p>" }
                val head = """<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head>
                    <title>沿岸校勘</title><link rel="stylesheet" href="chart.css"/></head><body>"""
                entry("OPS/survey.xhtml", head + """<h1>沿岸校勘</h1><p class="tide">水位表</p>
                    <p class="apparatus">另章附记，不在正文展开</p>
                    <img src="survey.jpg" alt="岸标图" width="120" height="100"/>
                    ${rows(1, 24)}<p>南岸 <a id="south" epub:type="noteref" href="notes.xhtml#tide">南岸注号</a></p>
                    ${rows(25, 88)}<p>北岸 <a id="north" epub:type="noteref" href="notes.xhtml#tide">北岸注号</a></p>
                    ${rows(89, 120)}</body></html>""")
                entry("OPS/notes.xhtml", head + """<h1>资料注释</h1><section class="apparatus"><aside epub:type="footnote" id="tide" hidden="hidden">
                    <p>以黄海平均海平面为基准。</p><a epub:type="backlink" href="survey.xhtml#south">回到引用</a></aside>
                    <p class="unrelated" hidden="hidden">另一条旁注</p></section></body></html>""")
                entry("OPS/chart.css", ".tide { font-style: italic; text-align: center; } .apparatus { display: none; }")
                member("OPS/survey.jpg", SelfTestComic.makeJpeg(2, 120, 100))
            }
            key = runBlocking { uploadDocument(ctx, ep, Uri.fromFile(f),
                "/api/books/import?filename=" + Uri.encode(title + if (epub) ".epub" else ".txt")) }.getString("key")
        } finally { f.delete() }
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        wait(hasTestTag("novel_chapter_body"))
        if (openToc) click("目录")
    }
    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun click(s: String) = wait(hasText(s) and hasClickAction()).performClick()
    private fun findWeb(v: View): WebView? {
        if (v is WebView) return v
        if (v is ViewGroup) for (i in 0 until v.childCount) findWeb(v.getChildAt(i))?.let { return it }
        return null
    }
    private fun attach() {
        ui.waitUntil("独立出版文档", 15_000) {
            var current: WebView? = null
            inst.runOnMainSync { current = WindowInspector.getGlobalWindowViews().firstNotNullOfOrNull(::findWeb) }
            current?.let { web = it } != null
        }
    }
    private fun js(code: String): String {
        val q = ArrayBlockingQueue<String>(1)
        inst.runOnMainSync { web.evaluateJavascript(code) { q.offer(it) } }
        return requireNotNull(q.poll(4, TimeUnit.SECONDS)) { code }
    }
    private fun until(code: String) {
        try {
            ui.waitUntil(code, 15_000) { js(code) == "true" }
        } catch (e: ComposeTimeoutException) {
            throw AssertionError("等待 $code · " + js("document.querySelector('main').innerHTML.slice(0,600)") +
                " · " + ui.onNodeWithTag("publisher_layout").printToString(maxDepth = 4), e)
        }
    }
    private fun link(label: String) = "Array.from(document.querySelectorAll('a[data-document]')).find(a => a.textContent.trim() === " + JSONObject.quote(label) + ")"
    private fun top(node: String) = js("Math.round(($node).getBoundingClientRect().top)").toInt()
    private fun awaitPaint() {
        val painted = ArrayBlockingQueue<Boolean>(1)
        inst.runOnMainSync {
            web.postVisualStateCallback(1, object : WebView.VisualStateCallback() {
                override fun onComplete(requestId: Long) {
                    web.postOnAnimation { web.postOnAnimation { painted.offer(true) } }
                }
            })
        }
        check(painted.poll(4, TimeUnit.SECONDS) == true)
        ui.waitForIdle()
        inst.waitForIdleSync()
    }
    private fun tapLink(label: String): Int {
        val node = link(label)
        until("!!($node)")
        awaitPaint()
        js("($node).scrollIntoView({block:'center',behavior:'instant'})")
        awaitPaint()
        assertEquals("真实点击前链接应在屏内", "true", js("(()=>{const a=$node,r=a.getBoundingClientRect();return a.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2))})()"))
        val rect = JSONArray(js("(()=>{const r=($node).getBoundingClientRect();return [(r.left+r.width/2)*devicePixelRatio,(r.top+r.height/2)*devicePixelRatio,r.top]})()"))
        val origin = IntArray(2)
        inst.runOnMainSync { web.getLocationOnScreen(origin) }
        Shell.run("input tap ${origin[0]+rect.getDouble(0).roundToInt()} ${origin[1]+rect.getDouble(1).roundToInt()}")
        return rect.getDouble(2).roundToInt()
    }
    private fun restored(label: String, y: Int) {
        until("document.activeElement === (" + link(label) + ")")
        assertTrue("引用文本的屏内位置", abs(top(link(label)) - y) <= 2)
    }
    private fun shot(name: String) {
        awaitPaint()
        inst.uiAutomation.waitForIdle(250, 5_000)
        val image = inst.uiAutomation.takeScreenshot()
        val dir = File(ctx.getExternalFilesDir(null), "publisher-layout-057").apply { mkdirs() }
        try { File(dir, "${ctx.resources.configuration.screenWidthDp}dp-$name.png").outputStream().use {
            assertTrue(image.compress(Bitmap.CompressFormat.PNG, 100, it))
        } } finally { image.recycle() }
    }
    private fun back() = inst.sendKeyDownUpSync(KeyEvent.KEYCODE_BACK)
    @Test fun epubReferencesShareANoteAndRestoreTheActualPrintedReference() {
        importBook(true, openToc = false)
        val body = wait(hasTestTag("novel_chapter_body"))
        val paragraph = hasText("海岸测点 18 · 记录潮差与观测时间。")
        body.performScrollToNode(paragraph)
        val marker = wait(paragraph and hasAnyAncestor(hasTestTag("novel_chapter_body")))
        marker.assertIsDisplayed()
        val normalTop = marker.getUnclippedBoundsInRoot().top.value
        click("目录")
        wait(hasTestTag("publisher_layout_entry")).performClick()
        attach()
        until("!!(" + link("南岸注号") + ")")
        until("document.images.length === 1 && document.images[0].naturalWidth === 120")
        assertTrue(js("document.images[0].src").contains("/assets/"))
        assertEquals("true", js("document.querySelector('.apparatus').getClientRects().length === 0"))
        assertEquals("true", js("Array.from(document.querySelectorAll('p')).some(p => p.textContent.trim()==='水位表' && getComputedStyle(p).fontStyle === 'italic')"))
        assertEquals("true", js("document.documentElement.scrollWidth <= innerWidth+1"))
        wait(hasText("沿岸校勘") and hasAnyAncestor(hasTestTag("publisher_layout"))).assertIsDisplayed()
        shot("出版正文")
        val first = tapLink("南岸注号")
        until("!!(" + link("回到引用") + ")")
        assertTrue(js("document.body.innerText").contains("黄海平均海平面"))
        tapLink("回到引用")
        restored("南岸注号", first)
        assertEquals("true", js("document.querySelector('.apparatus').getClientRects().length === 0"))
        val second = tapLink("北岸注号")
        until("!!(" + link("回到引用") + ")")
        tapLink("回到引用")
        restored("北岸注号", second)
        inst.sendKeyDownUpSync(KeyEvent.KEYCODE_ENTER)
        until("document.activeElement.matches('aside') && document.activeElement.getBoundingClientRect().height > 0")
        assertEquals("true", js("document.querySelector('.unrelated').getClientRects().length === 0"))
        inst.sendKeyDownUpSync(KeyEvent.KEYCODE_TAB)
        until("document.activeElement === (" + link("回到引用") + ")")
        inst.sendKeyDownUpSync(KeyEvent.KEYCODE_ENTER)
        restored("北岸注号", second)
        inst.sendKeyDownUpSync(KeyEvent.KEYCODE_ENTER)
        until("!!(" + link("回到引用") + ")")
        wait(hasText("返回引用处") and hasClickAction()).assertIsDisplayed()
        shot("非目录脚注")
        back()
        restored("北岸注号", second)
        back()
        wait(hasTestTag("novel_chapter_body")).assertIsDisplayed()
        ui.onNodeWithTag("publisher_layout").assertDoesNotExist()
        assertEquals("常规正文保留原来的段落和偏移", normalTop, marker.getUnclippedBoundsInRoot().top.value, 1.5f)
    }
    @Test fun missingOriginalOnReturnLeavesTheNoteAndCanRetry() {
        importBook(true)
        val original = File(folder, "original.epub")
        val held = File(folder, "original.held")
        check(original.renameTo(held))
        try {
            wait(hasTestTag("publisher_layout_entry")).performClick()
            wait(hasText("重试") and hasClickAction()).assertIsDisplayed()
            attach()
            assertEquals("0", js("document.querySelector('main').childElementCount"))
            check(held.renameTo(original))
            click("重试")
            until("document.images.length === 1 && document.images[0].naturalWidth > 0")
            val y = tapLink("北岸注号")
            until("!!(" + link("回到引用") + ")")
            check(original.renameTo(held))
            original.writeText("本测试书的原件已替换")
            val before = js("scrollY")
            back()
            wait(hasText("重试") and hasClickAction()).assertIsDisplayed()
            assertEquals(before, js("scrollY"))
            assertTrue(js("document.body.innerText").contains("黄海平均海平面"))
            check(original.delete() && held.renameTo(original))
            click("重试")
            restored("北岸注号", y)
        } finally { if (held.exists()) check(held.renameTo(original)) }
    }
    @Test fun opaqueReferencesAndUnavailableAnchorKeepTheCurrentView() {
        val start = "urn:local:海图?entry=2#a"
        val main = "正文 @+%#"
        val note = "附录 &+=?"
        val anchor = "基准 +%&"
        val entry = """<p><a href="#" data-kind="note" data-document="附录 &amp;+=?" data-anchor="基准 +%&">基准注</a></p>"""
        val ordinary = """<p><a href="#" data-kind="link" data-document="附录 &amp;+=?" data-anchor="">附录开头</a></p>"""
        val calls = java.util.concurrent.CopyOnWriteArrayList<List<String?>>()
        var missing = true
        val gateway = object : EngineGateway(ctx) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                val query = Uri.parse(path)
                val doc = query.getQueryParameter("document")
                val at = query.getQueryParameter("anchor").orEmpty()
                calls += listOf(query.getQueryParameter("chapter_url"), doc, at)
                val html = if (doc == note && at == anchor && missing) "<p>注节已经移动</p>"
                    else if (doc == note) "<h1>水文资料</h1><p id='基准 +%&'>潮差说明</p>"
                    else (1..50).joinToString("") { "<p>基准观测表 $it</p>" } + entry + ordinary
                return HttpText(200, JSONObject().put("document", doc ?: main).put("anchor", at).put("css", "")
                    .put("title", "基准表").put("html", html).put("chapter_url", if (doc == note) "" else start).toString())
            }
        }
        try {
            ui.activityRule.scenario.onActivity { host -> host.setContent {
                MaterialTheme { PublisherLayout(gateway, ep, "本地 057", start) {} }
            } }
            attach()
            val y = tapLink("基准注")
            wait(hasText("重试") and hasClickAction())
            assertEquals(y, top(link("基准注")))
            assertEquals("true", js("!!(" + link("基准注") + ")"))
            missing = false
            click("重试")
            until("document.activeElement.id === '基准 +%&'")
            back()
            restored("基准注", y)
            tapLink("附录开头")
            try {
                until("document.body.innerText.includes('水文资料')")
            } catch (failure: Throwable) {
                throw AssertionError("请求 $calls · " + js("document.body.innerText.slice(-120)") +
                    " · " + js("document.activeElement.outerHTML.slice(0,140)"), failure)
            }
            assertEquals("0", js("scrollY"))
            assertEquals(listOf(listOf(start, null, ""), listOf(null, note, anchor), listOf(null, note, anchor),
                listOf(null, main, ""), listOf(null, note, "")), calls.toList())
        } finally { gateway.close() }
    }
    @Test fun importedTextHasNoPublisherLayoutEntry() {
        importBook(false)
        wait(hasTestTag("toc_list"))
        ui.onNodeWithTag("publisher_layout_entry").assertDoesNotExist()
    }
}
