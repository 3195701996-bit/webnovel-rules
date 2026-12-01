package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.text.TextLayoutResult
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Locale
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList
import java.util.zip.CRC32
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** Shared real shelf, reader, loopback engine and exact source landing assertions. */
internal abstract class DailyPlanReaderHarness {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    protected var manual = SurveyManual()
    protected var keepBook = false
    private val calendar = Calendar.getInstance()
    protected lateinit var engine: PlanGateway
    protected lateinit var endpoint: EngineEndpoint
    protected lateinit var source: File
    protected lateinit var book: SelfTestBook
    protected lateinit var context: Context
    protected var markId: String? = null
    private var startupClaim: String? = null
    protected val base get() = bookPath(book.bookKey)
    protected val today get() = day(0)
    protected val body = hasTestTag("novel_chapter_body")

    protected fun day(delta: Int): String {
        val date = calendar.clone() as Calendar
        date.add(Calendar.DAY_OF_MONTH, delta)
        return SimpleDateFormat("yyyy-MM-dd", Locale.US).apply { timeZone = date.timeZone }.format(date.time)
    }

    protected fun importManual(existingKey: String? = null) {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1") { "Use a disposable Android emulator" }
        context = ui.activity.applicationContext
        engine = PlanGateway(context)
        endpoint = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        if (MangaFavoriteStartupCheck.claim(endpoint.instanceId)) startupClaim = endpoint.instanceId
        source = File.createTempFile("survey-manual-", ".epub", context.cacheDir)
        manual.write(source)
        val hash = MessageDigest.getInstance("SHA-256").digest(source.readBytes()).joinToString("") { "%02x".format(it) }
        if (existingKey == null) {
            val imported = runBlocking {
                uploadDocument(context, endpoint, Uri.fromFile(source), "/api/books/import?filename=survey-manual.epub")
            }
            assertTrue(imported.getBoolean("created"))
            assertEquals("local_$hash", imported.getString("key"))
        } else {
            assertEquals("cold restart must reopen the same EPUB", existingKey, "local_$hash")
        }
        book = SelfTestBook("local_$hash")
        engine.planPath = "$base/daily-plan"
    }

    @After fun cleanUp() {
        try {
            ui.activityRule.scenario.close()
            if (!keepBook) markId?.let { runBlocking { engine.httpDelete(endpoint.port, "$base/bookmarks/$it").parsed() } }
        } finally {
            startupClaim?.let { MangaFavoriteStartupCheck.release(it) }
            if (::engine.isInitialized) engine.close()
            if (!keepBook && ::book.isInitialized) book.cleanupFixtureOnly()
            if (::source.isInitialized) source.delete()
            if (!keepBook && ::context.isInitialized) context.deleteSharedPreferences(manual.id)
        }
    }

    protected fun get(suffix: String) = engine.inspect(endpoint.port, base + suffix)
    protected fun plan(date: String = today) = get("/daily-plan?day=$date").getJSONObject("plan")
    protected fun mutate(action: String, date: String, revision: String, target: Int? = null): HttpText {
        val data = JSONObject().put("action", action).put("day", date).put("revision", revision)
        target?.let { data.put("target_chars", it) }
        return engine.submit(endpoint.port, "$base/daily-plan", data)
    }

    protected fun find(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }

    protected fun tag(name: String) = hasTestTag("daily_plan_$name")
    protected fun press(name: String) {
        val control = find(tag(name) and isEnabled())
        if (name != "close") control.performScrollTo()
        control.performClick()
    }
    protected fun click(label: String) = find(hasText(label) and hasClickAction() and isEnabled()).performClick()

    protected fun enterReader(resume: Boolean = false) {
        val prefsContext = object : ContextWrapper(ui.activity) {
            override fun getSharedPreferences(name: String, mode: Int): SharedPreferences =
                super.getSharedPreferences(if (name == "reader_prefs") manual.id else name, mode)
        }
        ui.setContent {
            CompositionLocalProvider(LocalContext provides prefsContext) {
                MaterialTheme { AppShell(engine, EngineState.Ready(endpoint), "", {}) }
            }
        }
        find(hasTestTag("shelf_tab_1")).performClick()
        val shelf = find(hasTestTag("shelf_cached_list"))
        ui.waitUntil(30_000) { runCatching { shelf.performScrollToNode(hasText(manual.title)) }.isSuccess }
        click(manual.title)
        val read = if (resume) hasText("继续阅读", substring = true) else hasText("开始阅读")
        find(hasTestTag("book_detail_list")).performScrollToNode(read)
        find(read and hasClickAction() and isEnabled()).performClick()
        find(body)
    }

    protected fun openPlan() {
        val count = engine.reads.size
        click("目录")
        val entry = find(tag("entry") and isEnabled())
        find(hasText("目录（2 章）"))
        for (name in manual.names) find(hasText(name) and hasAnyAncestor(hasTestTag("toc_list")))
        assertEquals("打开原目录不应请求计划", count, engine.reads.size)
        entry.performClick()
        ui.waitUntil(30_000) { engine.reads.size > count }
        assertEquals("$base/daily-plan?day=$today", engine.reads.last())
        find(tag("dialog"))
    }

    protected fun expectPlan(p: JSONObject, status: String) {
        find(tag("status") and hasText(status))
        find(tag("progress") and hasText("已完成 ${p.getInt("completed")} / ${p.getInt("total")} 段"))
        val portion = p.optJSONObject("portion")
        if (portion != null) {
            val first = manual.sourceOffset(portion.getJSONObject("start"))
            val last = manual.sourceOffset(portion.getJSONObject("end"))
            assertTrue(last >= first)
            assertEquals("inclusive source code points", last - first + 1, portion.getInt("chars"))
            find(tag("portion") and hasText("第 ${portion.getInt("number")} 段 · ${portion.getInt("chars")} 字"))
            for (action in listOf("start", "end", "complete")) {
                if (p.getBoolean("available")) find(tag(action) and isEnabled())
                else find(tag(action)).assertIsNotEnabled()
            }
            if (!p.getBoolean("available")) find(tag("locked"))
        }
    }

    protected fun applyAction(action: String, revision: String, target: Int? = null): JSONObject {
        val count = engine.actions.size
        press(action)
        ui.waitUntil(30_000) { engine.actions.size > count }
        val (request, response) = engine.actions[count]
        assertEquals(action, request.getString("action"))
        assertEquals(today, request.getString("day"))
        assertEquals(revision, request.get("revision"))
        if (target != null) assertEquals(target, request.get("target_chars"))
        val data = response.parsed()
        assertTrue(data.getBoolean("eligible"))
        return data.getJSONObject("plan").also { assertTrue(it.getString("revision").isNotBlank()) }
    }

    protected fun jump(which: String, portion: JSONObject): Int {
        val anchor = portion.getJSONObject(which)
        val chapter = anchor.getInt("index")
        val count = engine.resolves.size
        press(which)
        ui.waitUntil(30_000) { engine.resolves.size > count }
        val (request, response) = engine.resolves[count]
        assertEquals(true, request.get("read"))
        val match = response.parsed()
        assertEquals(1, match.getInt("count"))
        for (actual in listOf(request.getJSONObject("anchor"), match.getJSONArray("items").getJSONObject(0))) {
            for (field in listOf("url", "title", "index", "revision", "paragraph", "start", "quote", "before", "after")) {
                assertEquals(field, anchor.get(field), actual.get(field))
            }
        }
        val resolvedChapter = match.getJSONObject("chapter")
        assertEquals(anchor.getString("url"), resolvedChapter.getString("url"))
        assertEquals(anchor.getString("revision"), resolvedChapter.getString("revision"))
        assertEquals(manual.names[chapter - 1], resolvedChapter.getString("name"))
        ui.waitUntil(30_000) { ui.onAllNodes(tag("dialog")).fetchSemanticsNodes().isEmpty() }
        return assertLanding(anchor)
    }

    protected fun assertLanding(anchor: JSONObject): Int {
        val text = manual.chapters[anchor.getInt("index") - 1][anchor.getInt("paragraph")]
        val utf16 = text.offsetByCodePoints(0, anchor.getInt("start"))
        val quote = anchor.getString("quote")
        assertTrue(quote.isNotEmpty() && text.startsWith(quote, utf16))
        val row = find(hasAnyAncestor(body) and hasText(text))
        val annotated = row.fetchSemanticsNode().config[SemanticsProperties.Text].single()
        val range = annotated.spanStyles.single()
        assertEquals("highlighted occurrence", utf16, range.start)
        assertEquals("displayed source code point", text.codePointAt(utf16), annotated.text.codePointAt(range.start))
        assertEquals(quote, annotated.text.substring(range.start, range.end))
        val layouts = mutableListOf<TextLayoutResult>()
        row.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val layout = layouts.single()
        val line = layout.getLineForOffset(utf16)
        // A long row can intersect the viewport while the highlighted line is many screens away.
        ui.waitUntil(10_000) {
            val viewport = ui.onNode(body).getUnclippedBoundsInRoot()
            with(ui.density) {
                val rowTop = row.getUnclippedBoundsInRoot().top.toPx()
                rowTop + layout.getLineTop(line) >= viewport.top.toPx() - 2 &&
                    rowTop + layout.getLineBottom(line) <= viewport.bottom.toPx() + 2
            }
        }
        return line
    }

}

/** #134. Original single-portion reader controls. */
@RunWith(AndroidJUnit4::class)
internal class NovelDailyPlanUiTest : DailyPlanReaderHarness() {
    @Before fun setUp() = importManual()

    @Test fun repeatedBoundarySurvivesPauseReopenAndFontChange() {
        enterReader()
        assertTrue(engine.reads.isEmpty())
        ui.onNode(body).performScrollToIndex(12)
        ui.waitUntil(15_000) { get("/progress").optInt("pct") > 0 }
        val originalProgress = get("/progress")
        openPlan()
        val target = find(tag("target")).fetchSemanticsNode().config[SemanticsProperties.EditableText]
        assertEquals("1500", target.text)
        val first = applyAction("create", "", 1500)
        expectPlan(first, "进行中")
        val portion = first.getJSONObject("portion")
        assertEquals(1500, first.getInt("target_chars"))
        assertEquals(0, first.getInt("completed"))
        assertEquals(1, portion.getInt("number"))
        val start = portion.getJSONObject("start")
        val end = portion.getJSONObject("end")
        assertEquals(1, start.getInt("index"))
        assertEquals(1, end.getInt("index"))
        assertEquals(0, start.getInt("paragraph"))
        assertEquals(0, end.getInt("paragraph"))
        assertEquals(0, start.getInt("start"))
        val text = manual.chapters.first().first()
        val boundary = text.offsetByCodePoints(0, end.getInt("start"))
        assertTrue("same excerpt occurs earlier", text.indexOf(end.getString("quote")) in 0 until boundary)

        val paused = applyAction("pause", first.getString("revision"))
        assertFalse(paused.getBoolean("available"))
        assertEquals(portion.toString(), paused.getJSONObject("portion").toString())
        expectPlan(paused, "已暂停")
        press("close")
        openPlan()
        expectPlan(paused, "已暂停")
        val resumed = applyAction("resume", paused.getString("revision"))
        expectPlan(resumed, "进行中")
        assertTrue(resumed.getBoolean("available"))
        assertEquals(portion.toString(), resumed.getJSONObject("portion").toString())
        val afterResume = get("/progress")
        for (field in listOf("idx", "chapter_url", "name", "pct")) {
            assertEquals("plan controls must preserve ordinary progress ($field)", originalProgress.get(field), afterResume.get(field))
        }
        jump("start", portion)
        openPlan()
        val oldLine = jump("end", portion)
        find(hasContentDescription("阅读设置")).performClick()
        find(hasTestTag("novel_font_size")).performSemanticsAction(SemanticsActions.SetProgress) { it(26f) }
        find(hasText("字号 26"))
        click("关闭")
        val newLine = assertLanding(end)
        assertTrue("font change should rewrap the same source character", newLine > oldLine)
        openPlan()
        assertEquals(newLine, jump("end", portion))
        assertEquals(0, plan().getInt("completed"))
        assertEquals(listOf("create", "pause", "resume"), engine.actions.map { it.first.getString("action") })
    }

    @Test fun calendarGapCrossesOriginalChaptersOnlyAfterExplicitCompletion() {
        val toc = get("").getJSONArray("chapters")
        val ch = get("/chapter/1")
        assertEquals(manual.names, List(toc.length()) { toc.getJSONObject(it).getString("name") })
        val mark = JSONObject().put("url", ch.getString("url")).put("revision", ch.getString("revision"))
            .put("paragraph", 1).put("start", 0)
        engine.submit(endpoint.port, "$base/bookmarks", JSONObject().put("anchor", mark)).parsed()
        val bookmarks = get("/bookmarks").getJSONArray("items")
        markId = bookmarks.getJSONObject(0).getString("id")
        val ago = day(-8)
        val created = mutate("create", ago, "", 12000).parsed().getJSONObject("plan")
        val held = mutate("complete", ago, created.getString("revision")).parsed().getJSONObject("plan")
        assertFalse(held.getBoolean("available"))
        assertEquals(day(-7), held.getString("ready_on"))
        val current = plan()
        assertEquals(1, current.getInt("completed"))
        val second = current.getJSONObject("portion")
        assertEquals(2, second.getInt("number"))
        val firstEnd = manual.sourceOffset(created.getJSONObject("portion").getJSONObject("end"))
        assertEquals("resume at the very next source character", firstEnd + 1, manual.sourceOffset(second.getJSONObject("start")))
        assertEquals(held.getJSONObject("portion").toString(), second.toString())
        assertTrue(current.getBoolean("available"))
        assertEquals(1, second.getJSONObject("start").getInt("index"))
        assertEquals(2, second.getJSONObject("end").getInt("index"))

        enterReader()
        openPlan()
        expectPlan(current, "进行中")
        jump("start", second)
        openPlan()
        jump("end", second)
        find(hasContentDescription("返回")).performClick()
        find(hasText("继续阅读 第 2 章"))
        val progress = get("/progress")
        assertEquals(2, progress.getInt("idx"))
        assertEquals(second.getJSONObject("end").getString("url"), progress.getString("chapter_url"))
        assertEquals(manual.names[1], progress.getString("name"))
        assertEquals(1, plan().getInt("completed"))

        click("继续阅读 第 2 章")
        openPlan()
        expectPlan(current, "进行中")
        val locked = applyAction("complete", current.getString("revision"))
        assertFalse(locked.getBoolean("available"))
        assertEquals(day(1), locked.getString("ready_on"))
        assertEquals(2, locked.getInt("completed"))
        val third = locked.getJSONObject("portion")
        assertEquals(3, third.getInt("number"))
        assertEquals(manual.sourceOffset(second.getJSONObject("end")) + 1, manual.sourceOffset(third.getJSONObject("start")))
        expectPlan(locked, "进行中")
        press("close")
        // The next portion is locked, but the original first chapter is still readable in full.
        click("目录")
        find(hasAnyAncestor(hasTestTag("toc_list")) and hasText(manual.names.first())).performClick()
        find(hasAnyAncestor(body) and hasText(manual.chapters.first().first()))
        openPlan()
        expectPlan(locked, "进行中")
        assertEquals(409, mutate("complete", today, locked.getString("revision")).code)
        val last = plan(day(10))
        assertEquals(locked.getJSONObject("portion").toString(), last.getJSONObject("portion").toString())
        assertEquals(2, last.getInt("completed"))
        val done = mutate("complete", day(10), last.getString("revision")).parsed().getJSONObject("plan")
        assertEquals("done", done.getString("status"))
        assertEquals(done.getInt("total"), done.getInt("completed"))
        assertTrue(done.isNull("portion"))
        press("close")
        openPlan()
        expectPlan(done, "已完成")
        ui.onNode(tag("complete")).assertDoesNotExist()
        assertEquals(toc.toString(), get("").getJSONArray("chapters").toString())
        assertEquals(bookmarks.toString(), get("/bookmarks").getJSONArray("items").toString())
        val exported = File.createTempFile("survey-export-", ".epub", context.cacheDir)
        try {
            val result = runBlocking {
                Export.streamToUri(context, endpoint.port, endpoint.token, "$base/original", Uri.fromFile(exported))
            }
            assertEquals(source.length(), result.bytes)
            assertArrayEquals(source.readBytes(), exported.readBytes())
        } finally {
            exported.delete()
        }
    }

    @Test fun staleDialogRefreshesConflictAndRefusesRelocatedSourceText() {
        enterReader()
        openPlan()
        val active = applyAction("create", "", 1500)
        expectPlan(active, "进行中")
        val reads = engine.reads.size
        val paused = mutate("pause", today, active.getString("revision")).parsed().getJSONObject("plan")
        // Another reader paused after this dialog's GET. The stale complete must never be replayed.
        press("complete")
        expectPlan(paused, "已暂停")
        assertTrue(engine.reads.size > reads)
        assertEquals(listOf("create", "complete"), engine.actions.map { it.first.getString("action") })
        val stale = engine.actions.last()
        assertEquals("complete", stale.first.getString("action"))
        assertEquals(active.getString("revision"), stale.first.getString("revision"))
        assertEquals(409, stale.second.code)
        val resumed = applyAction("resume", paused.getString("revision"))
        expectPlan(resumed, "进行中")
        val requested = resumed.getJSONObject("portion").getJSONObject("start")
        val file = File(context.filesDir, "runtime/books/${book.bookKey}/${SelfTestBook.cacheKeyOf(requested.getString("url"))}.cache")
        val original = file.readBytes()
        // In the first edit only the source revision changes. In the second the resolver
        // can relocate the same excerpt, but a daily boundary must stay at its exact coordinates.
        val cache = original.toString(Charsets.UTF_8)
        for (moved in listOf(false, true)) {
            val before = engine.resolves.size
            val insertion = "测站复核时补记仪器编号。"
            try {
                val chapter = if (moved) cache.replaceFirst(manual.chapters.first().first(),
                    insertion + "\n" + manual.chapters.first().first()) else cache + "\n" + insertion
                file.writeText(chapter)
                press("start")
                find(tag("error"))
                val (request, response) = engine.resolves[before]
                assertEquals(true, request.get("read"))
                val returned = response.parsed().getJSONArray("items").getJSONObject(0)
                assertEquals(requested.getString("quote"), returned.getString("quote"))
                assertNotEquals(requested.getString("revision"), returned.getString("revision"))
                assertEquals(requested.getInt("paragraph") + (if (moved) 1 else 0), returned.getInt("paragraph"))
                assertEquals(requested.getInt("start"), returned.getInt("start"))
                find(tag("dialog"))
                ui.onNode(tag("status")).assertDoesNotExist()
                ui.onNode(tag("complete")).assertDoesNotExist()
                ui.onNodeWithText("返回原阅读位置").assertDoesNotExist()
            } finally {
                file.writeBytes(original)
            }
            press("close")
            openPlan()
            expectPlan(plan(), "进行中")
            ui.onNode(tag("error")).assertDoesNotExist()
        }
        assertEquals(0, plan().getInt("completed"))
    }
}

/** Keep UI traffic observable; fixture setup and independent reads use the same authenticated transport. */
internal class PlanGateway(context: Context) : EngineGateway(context) {
    lateinit var planPath: String
    val reads = CopyOnWriteArrayList<String>()
    val actions = CopyOnWriteArrayList<Pair<JSONObject, HttpText>>()
    val resolves = CopyOnWriteArrayList<Pair<JSONObject, HttpText>>()

    fun inspect(port: Int, path: String) = runBlocking { super.httpText(port, path, true).parsed() }
    fun submit(port: Int, path: String, payload: JSONObject) = runBlocking { super.httpPost(port, path, payload.toString(), true) }

    override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText =
        super.httpText(port, path, auth).also {
            if (::planPath.isInitialized && path.substringBefore('?') == planPath) reads.add(path)
        }

    override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText =
        super.httpPost(port, path, json, auth).also {
            if (path == planPath) actions.add(JSONObject(json!!) to it)
            if (path == planPath.removeSuffix("daily-plan") + "locations/resolve") resolves.add(JSONObject(json!!) to it)
        }
}

/** Authored here for adult surveying crews. All offsets in the generated body are known before import. */
internal class SurveyManual(val id: String = UUID.randomUUID().toString()) {
    val title = "成人测绘员外业手册-${id.take(8)}"
    val names = listOf("水准路线复测", "控制网成果复核")
    private val instructions = "整平仪器后复核标尺读数并记录测站高程。"
    val chapters = listOf(
        listOf("勘测组📐" + instructions.repeat(125)) +
            (1..40).map { "北岸第${it}站：" + instructions.repeat(27) },
        (1..12).map { "南岸第${it}站：" + "按交接表复算闭合差并记录仪器编号。".repeat(30) },
    )

    // Imported chapter headings and paragraph separators are outside the counted body text.
    fun sourceOffset(anchor: JSONObject): Int {
        val chapter = anchor.getInt("index") - 1
        val paragraph = anchor.getInt("paragraph")
        val local = anchor.getInt("start")
        val text = chapters[chapter][paragraph]
        require(local in 0 until text.codePointCount(0, text.length))
        val preceding = chapters.take(chapter).flatten() + chapters[chapter].take(paragraph)
        return preceding.sumOf { it.codePointCount(0, it.length) } + local
    }

    fun write(file: File) {
        check(chapters.first().sumOf { it.codePointCount(0, it.length) } > 20_000)
        fun page(name: String, body: String) = """<html xmlns="http://www.w3.org/1999/xhtml"
            xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh"><head><title>$name</title></head>
            <body>$body</body></html>"""
        ZipOutputStream(file.outputStream()).use { zip ->
            fun add(path: String, content: String) {
                val bytes = content.toByteArray(Charsets.UTF_8)
                val entry = ZipEntry(path).apply { time = 1_700_000_000_000L }
                if (path == "mimetype") {
                    entry.method = ZipEntry.STORED
                    entry.size = bytes.size.toLong()
                    entry.crc = CRC32().apply { update(bytes) }.value
                }
                zip.putNextEntry(entry)
                zip.write(bytes)
                zip.closeEntry()
            }
            add("mimetype", "application/epub+zip")
            add("META-INF/container.xml", """<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
                <rootfiles><rootfile full-path="book.opf" media-type="application/oebps-package+xml"/></rootfiles></container>""")
            add("book.opf", """<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
                <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="uid">urn:uuid:$id</dc:identifier>
                <dc:title>$title</dc:title><dc:creator>外业测绘组</dc:creator><dc:language>zh</dc:language>
                <meta property="dcterms:modified">2026-01-01T00:00:00Z</meta></metadata><manifest>
                <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
                <item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>
                <item id="b" href="b.xhtml" media-type="application/xhtml+xml"/></manifest>
                <spine><itemref idref="a"/><itemref idref="b"/></spine></package>""")
            val files = listOf("a.xhtml", "b.xhtml")
            val links = names.indices.joinToString("") { """<li><a href="${files[it]}">${names[it]}</a></li>""" }
            add("nav.xhtml", page("目录", """<nav epub:type="toc"><ol>$links</ol></nav>"""))
            names.forEachIndexed { i, name ->
                val paragraphs = chapters[i].joinToString("") { "<p>$it</p>" }
                add(files[i], page(name, "<h1>$name</h1>$paragraphs"))
            }
        }
    }
}
