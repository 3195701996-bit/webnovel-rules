package com.webnovel.mobile

import android.content.ClipboardManager
import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.text.TextLayoutResult
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList

/** Isolated emulator, embedded Python engine, on-disk caches and Android's clipboard. */
class NovelParagraphReferenceUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val id = UUID.randomUUID().toString()
    private val current = "测绘修订本_$id"
    private val original = "地质测线初版_$id"
    private val posts = CopyOnWriteArrayList<Pair<String, JSONObject>>()
    private val books = mutableListOf<SelfTestBook>()
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var context: Context
    private val prefix = "📐𠀀北岸"
    private val quote = "复核水准基点。"
    private val notes = List(60) { "第 ${it + 1} 组高程观测，核对基岩埋深。" }
    private val body get() = ui.onNodeWithTag("novel_chapter_body")
    private val rows get() = ui.onNodeWithTag("novel_reference_rows")

    @Before fun connect() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1") { "段落引用验收需要隔离模拟器" }
        context = ui.activity.applicationContext
        // Record outgoing requests, including progress, while exercising the actual HTTP transport.
        gateway = object : EngineGateway(context) {
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                posts.add(path to JSONObject(json ?: "{}"))
                return super.httpPost(port, path, json, auth)
            }
        }
        ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
    }

    @After fun cleanup() {
        ui.activityRule.scenario.close()
        if (::gateway.isInitialized) gateway.close()
        books.forEach { it.cleanupFixtureOnly() }
        if (::context.isInitialized) context.deleteSharedPreferences("reference_prefs_$id")
    }

    private fun url(index: Int) = "urn:survey:section:$index"
    private fun title(index: Int) = "第 ${index} 测区断面"
    private fun cache(key: String, index: Int) = File(context.filesDir,
        "runtime/books/$key/${SelfTestBook.cacheKeyOf(url(index))}.cache")

    private fun book(key: String, total: Int, sections: Map<Int, List<String>>) {
        val directory = File(context.filesDir, "runtime/books/$key")
        check(directory.mkdirs())
        books.add(SelfTestBook(key))
        val chapters = JSONArray((1..total).map { JSONObject().put("url", url(it)).put("name", title(it)) })
        val state = JSONObject().put("book", JSONObject().put("name", key)).put("chapters", chapters)
            .put("completed", JSONArray(sections.keys.map(::url)))
        File(directory, "_state.json").writeText(state.toString())
        sections.forEach { (index, lines) -> cache(key, index).writeText(lines.joinToString("\n")) }
    }

    private fun open() {
        val isolatedPrefs = object : ContextWrapper(ui.activity) {
            override fun getSharedPreferences(name: String, mode: Int): SharedPreferences =
                super.getSharedPreferences(if (name == "reader_prefs") "reference_prefs_$id" else name, mode)
        }
        ui.setContent {
            CompositionLocalProvider(LocalContext provides isolatedPrefs) {
                MaterialTheme { NovelReaderScreen(gateway, ep, current, 1, 0, {}) }
            }
        }
        waitFor(rendered(notes.first()))
    }

    private fun rendered(text: String) = hasText(text) and hasAnyAncestor(hasTestTag("novel_chapter_body"))
    private fun waitFor(matcher: SemanticsMatcher) {
        ui.waitUntil(30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }
    private fun click(text: String) {
        waitFor(hasText(text) and hasClickAction() and isEnabled())
        ui.onNodeWithText(text).performClick()
    }
    private fun dialog() { click("书签/查找"); click("段落引用") }
    private fun calls(suffix: String) = posts.filter { it.first == bookPath(current, suffix) }.map { it.second }
    private fun readingWrites() = calls("/progress").size
    private fun assertNoBookmarks() {
        assertFalse(posts.any { "/bookmarks" in it.first })
        assertTrue(runBlocking {
            gateway.httpText(ep.port, bookPath(current, "/bookmarks")).parsed().getJSONArray("items").length() == 0
        })
    }
    private fun foreignReference(): String = runBlocking {
        val chapter = gateway.httpText(ep.port, bookPath(original, "/chapter/1")).parsed()
        val anchor = JSONObject().put("url", chapter.getString("url")).put("revision", chapter.getString("revision"))
            .put("paragraph", 0).put("start", 0)
        gateway.httpPost(ep.port, bookPath(original, "/references"), JSONObject().put("anchor", anchor).toString())
            .parsed().getString("reference")
    }

    @Test fun longPressCopyAndExplicitPasteLocateTheSameUnicodeTextAfterFontChange() {
        val line = prefix + quote
        val targetParagraph = 8
        book(current, 1, mapOf(1 to notes.toMutableList().also { it[targetParagraph] = line }))
        open()
        // Keep two complete rows above the glyph so its layout and touch origins are both unclipped.
        body.performScrollToIndex(targetParagraph - 1)
        val text = ui.onNode(rendered(line)).assertIsDisplayed()
            .assert(SemanticsMatcher.keyIsDefined(SemanticsActions.OnLongClick))
        val layouts = mutableListOf<TextLayoutResult>()
        text.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val layout = layouts.single()
        val box = layout.getBoundingBox(prefix.length)
        val at = box.center.copy(x = box.left + box.width * .2f)
        assertEquals("长按的字符应是摘录开头", prefix.length, layout.getOffsetForPosition(at))
        text.performTouchInput { longClick(at, durationMillis = viewConfiguration.longPressTimeoutMillis + 200L) }
        ui.onNode(isDialog()).assertExists()
        ui.onNode(hasText("${title(1)} · 第 ${targetParagraph + 1} 段") and hasAnyAncestor(isDialog())).assertIsDisplayed()
        ui.onNode(hasText(quote) and hasAnyAncestor(isDialog())).assertIsDisplayed()
        ui.onNodeWithText("复制段落引用").assertIsDisplayed()
        val before = readingWrites()
        click("复制段落引用")
        waitFor(hasText("已复制引用", substring = true))
        val anchor = calls("/references").single().getJSONObject("anchor")
        assertEquals(url(1), anchor.getString("url"))
        assertEquals(targetParagraph, anchor.getInt("paragraph"))
        assertEquals(prefix.codePointCount(0, prefix.length), anchor.getInt("start"))
        val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        val copied = ui.runOnIdle { clipboard.primaryClip!!.getItemAt(0).text.toString() }
        assertTrue(copied.startsWith("wnref:1:"))
        assertEquals(before, readingWrites())
        click("关闭")

        ui.onNodeWithContentDescription("阅读设置").performClick()
        ui.onNodeWithTag("novel_font_size").performSemanticsAction(SemanticsActions.SetProgress) { it(24f) }
        waitFor(hasText("字号 24"))
        click("关闭")
        body.performScrollToIndex(40)
        dialog()
        ui.onNodeWithText("打开引用").assertIsNotEnabled()
        click("粘贴")
        click("打开引用")
        waitFor(hasText("返回原阅读位置"))
        assertEquals(copied, calls("/references/resolve").single().getString("reference"))
        val highlighted = ui.onNode(rendered(line)).fetchSemanticsNode().config[SemanticsProperties.Text].single()
        val span = highlighted.spanStyles.single()
        assertEquals(prefix.length, span.start)
        assertEquals(quote, highlighted.text.substring(span.start, span.end))
        click("返回原阅读位置")
        waitFor(rendered(notes[39]))
        assertNoBookmarks()
    }

    @Test fun foreignConsentAndEmptyMiddlePagePreserveEveryCandidateAndMissingCount() {
        book(original, 1, mapOf(1 to listOf(quote)))
        book(current, 241, mapOf(1 to notes, 2 to listOf("北岸基岩", quote, "回测记录"),
            241 to listOf("南岸水尺", prefix + quote, "潮位归算")))
        val reference = foreignReference()
        open()
        dialog()
        val before = readingWrites()
        ui.onNode(hasSetTextAction()).performTextReplacement(reference)
        click("打开引用")
        waitFor(hasText("原引用"))
        ui.onNodeWithText(quote).assertIsDisplayed()
        click("取消")
        assertEquals(1, calls("/references/resolve").size)
        assertFalse(calls("/references/resolve").single().optBoolean("confirm_other_edition"))
        click("打开引用")
        click("在当前书中查找")
        waitFor(hasText("其中 118 章缺少本地正文。"))
        val north = "read_reference_2_1_0"
        rows.performScrollToNode(hasTestTag(north))
        waitFor(hasText("北岸基岩\n${quote}\n回测记录"))
        rows.performScrollToNode(hasText("更多候选位置"))
        click("更多候选位置")
        rows.performScrollToIndex(0)
        waitFor(hasText("其中 238 章缺少本地正文。"))
        rows.performScrollToNode(hasText("更多候选位置"))
        click("更多候选位置")
        rows.performScrollToIndex(0)
        waitFor(hasText("已列出 2 处", substring = true))
        rows.performScrollToNode(hasTestTag(north))
        ui.onNodeWithTag(north).assertExists()
        val south = "read_reference_241_1_${prefix.codePointCount(0, prefix.length)}"
        rows.performScrollToNode(hasTestTag(south))
        waitFor(hasText("南岸水尺\n$prefix${quote}\n潮位归算"))
        val requests = calls("/references/resolve")
        assertEquals(listOf(false, false, true, true, true), requests.map { it.optBoolean("confirm_other_edition") })
        val cursors = requests.takeLast(2).map { it.getString("cursor") }
        assertTrue(cursors.all { it.isNotBlank() } && cursors.distinct().size == 2)
        assertEquals(before, readingWrites())
        ui.onNodeWithTag(south).performClick()
        waitFor(hasText("返回原阅读位置"))
        waitFor(rendered(prefix + quote))
        ui.waitUntil(10_000) { calls("/progress").lastOrNull()?.optString("chapter_url") == url(241) }
        assertNoBookmarks()
    }

    @Test fun noMatchShowsThePastedReferencesOriginalTextLiterally() {
        val excerpt = "基岩标注 <b>高程</b> 与 A&B 测线"
        book(original, 1, mapOf(1 to listOf(excerpt)))
        book(current, 1, mapOf(1 to notes))
        val reference = foreignReference()
        open()
        dialog()
        val before = readingWrites()
        ui.onNode(hasSetTextAction()).performTextReplacement(reference)
        click("打开引用")
        waitFor(hasText("原引用"))
        ui.onNodeWithText(excerpt).assertIsDisplayed()
        click("在当前书中查找")
        waitFor(hasText("已下载正文中没有找到这段摘录。"))
        ui.onNodeWithText("原引用").assertIsDisplayed()
        ui.onNodeWithText(excerpt).assertIsDisplayed()
        assertEquals(2, calls("/references/resolve").size)
        assertTrue(calls("/locations/resolve").isEmpty())
        assertEquals(before, readingWrites())
        click("关闭")
        waitFor(rendered(notes.first()))
    }

    @Test fun soleMatchChangedWhileDialogOpenRequiresRefreshBeforeReading() {
        book(original, 1, mapOf(1 to listOf(quote)))
        book(current, 2, mapOf(1 to notes, 2 to listOf("初测基岩", prefix + quote, "北岸水尺")))
        val reference = foreignReference()
        open()
        dialog()
        val before = readingWrites()
        ui.onNode(hasSetTextAction()).performTextReplacement(reference)
        click("打开引用")
        click("在当前书中查找")
        waitFor(hasText("已列出 1 处", substring = true))
        val tag = "read_reference_2_1_${prefix.codePointCount(0, prefix.length)}"
        rows.performScrollToNode(hasTestTag(tag))
        // Identical URL, paragraph, character and quote; only the revision invalidates this selection.
        cache(current, 2).writeText("复测基岩\n$prefix$quote\n北岸水尺")
        ui.onNodeWithTag(tag).performClick()
        waitFor(hasText("候选正文已变化，请重新打开引用或刷新候选。"))
        assertEquals(before, readingWrites())
        click("刷新候选")
        waitFor(hasText("复测基岩\n$prefix${quote}\n北岸水尺"))
        assertEquals(before, readingWrites())
        click("关闭")
        waitFor(rendered(notes.first()))
        ui.onNodeWithText("返回原阅读位置").assertDoesNotExist()
        assertEquals(1, calls("/locations/resolve").size)
        assertNoBookmarks()
    }
}
