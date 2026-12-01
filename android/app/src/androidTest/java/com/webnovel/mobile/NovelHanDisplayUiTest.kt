package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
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
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID

class NovelHanDisplayUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    private enum class Form(
        val tag: String, val label: String, val north: String, val south: String,
        val prefix: String, val quote: String, val suffix: String,
    ) {
        Original("novel_script_original", "原文", "北岸地質样本：乾燥。图例「头发发展」。", "南岸地质剖面：乾燥。",
            "点名㓆、𠗣：", "地質点㓆、𠗣", "入册。"),
        Simplified("novel_script_simplified", "简体", "北岸地质样本：干燥。图例「头发发展」。", "南岸地质剖面：干燥。",
            "点名㓆、㓆：", "地质点㓆、㓆", "入册。"),
        Traditional("novel_script_traditional", "繁體", "北岸地質樣本：乾燥。圖例「頭髮發展」。", "南岸地質剖面：乾燥。",
            "點名𠗣、𠗣：", "地質點𠗣、𠗣", "入冊。");

        val target get() = prefix + quote + suffix
    }

    private val id = UUID.randomUUID().toString()
    private val bookKey = "survey-han-$id"
    private val bookTitle = "两岸剖面测绘手记"
    private val titles = listOf("北岸测区", "南岸测区")
    private val targetParagraph = 12
    private val notes = listOf(Form.Original.north, Form.Original.south).mapIndexed { index, first ->
        List(36) { p ->
            when {
                p == 0 -> first
                index == 1 && p == targetParagraph -> Form.Original.target
                else -> "第 ${p + 1} 组水准观测，记录${titles[index]}基点高程。"
            }
        }
    }
    private lateinit var app: Context
    private lateinit var files: File
    private lateinit var gateway: EngineGateway
    private data class SearchExchange(val uri: Uri, val response: HttpText)
    @Volatile private var lastSearch: SearchExchange? = null
    @Volatile private var lastBookmarks: HttpText? = null
    private var engineBook: SelfTestBook? = null
    private val prefName = "survey_reader_prefs_$id"

    private fun url(chapter: Int) = "urn:survey:transect:$chapter"
    private fun cache(dir: File, chapter: Int) = File(dir, OfflineStore.cacheKeyOf(url(chapter)) + ".cache")
    private fun raw(chapter: Int) = titles[chapter - 1] + "\n\n" + notes[chapter - 1].joinToString("\n")
    private val engineDir get() = File(app.filesDir, "runtime/books/$bookKey")
    // A separate book identity checks that the choice follows this device across books.
    private val diskDir get() = File(files, "runtime/books/disk-$id")

    @Before fun prepare() {
        app = ui.activity.applicationContext
        files = File(app.cacheDir, bookKey)
        val dir = diskDir
        check(dir.mkdirs())
        val chapters = JSONArray()
        val completed = JSONArray()
        for (number in 1..titles.size) {
            chapters.put(JSONObject().put("name", titles[number - 1]).put("url", url(number)))
            completed.put(url(number))
            cache(dir, number).writeText(raw(number))
        }
        File(dir, "_state.json").writeText(JSONObject().put("book", JSONObject().put("name", bookTitle))
            .put("chapters", chapters).put("completed", completed).toString())
        gateway = object : EngineGateway(app) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                val response = super.httpText(port, path, auth)
                val uri = Uri.parse(path)
                when (uri.path) {
                    bookPath(bookKey, "/text-search") -> lastSearch = SearchExchange(uri, response)
                    bookPath(bookKey, "/bookmarks") -> lastBookmarks = response
                }
                return response
            }
        }
    }

    @After fun cleanUp() {
        try {
            ui.activityRule.scenario.close()
        } finally {
            if (::gateway.isInitialized) gateway.close()
            engineBook?.cleanupFixtureOnly()
            if (::files.isInitialized) files.deleteRecursively()
            if (::app.isInitialized) app.deleteSharedPreferences(prefName)
        }
    }

    private fun connectWithSurvey(): EngineEndpoint {
        check(engineDir.mkdirs())
        engineBook = SelfTestBook(bookKey)
        diskDir.copyRecursively(engineDir)
        return (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
    }

    // Online enters through book details. The offline shelf and reader use only the isolated disk catalog.
    private fun mount(endpoint: EngineEndpoint? = null) {
        ui.activityRule.scenario.onActivity { activity ->
            val context = object : ContextWrapper(activity) {
                override fun getFilesDir() = files
                override fun getSharedPreferences(name: String, mode: Int): SharedPreferences =
                    super.getSharedPreferences(if (name == "reader_prefs") prefName else name, mode)
            }
            activity.setContent {
                CompositionLocalProvider(LocalContext provides context) {
                    MaterialTheme {
                        if (endpoint == null) {
                            AppShell(gateway, EngineState.Failed("测绘夹具", "引擎未就绪"), "", onRetry = {})
                        } else {
                            var chapter by remember { mutableStateOf<Triple<Int, Int, String>?>(null) }
                            val open = chapter
                            if (open == null) {
                                BookDetailScreen(gateway, endpoint, bookKey, onBack = {},
                                    onRead = { index, pct, url -> chapter = Triple(index, pct, url) })
                            } else {
                                NovelReaderScreen(gateway, endpoint, bookKey, open.first, open.second,
                                    onBack = { chapter = null }, startUrl = open.third)
                            }
                        }
                    }
                }
            }
        }
    }

    private fun waitFor(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }

    private fun enterOnline(label: String) {
        waitFor(hasTestTag("book_detail_list")).performScrollToNode(hasText(label))
        ui.onNodeWithText(label).performClick()
    }

    private fun enterOffline() {
        val shelf = hasTestTag("offline_shelf")
        val book = hasText(bookTitle) and hasClickAction()
        waitFor(shelf).performScrollToNode(book)
        ui.onNode(book and hasAnyAncestor(shelf)).performScrollTo().assertIsDisplayed().performClick()
        waitFor(hasTestTag("disk_resume")).performClick()
    }

    private fun body(offline: Boolean) = hasTestTag(if (offline) "offline_novel_body" else "novel_chapter_body")
    private fun rendered(text: String, offline: Boolean = false) = hasText(text) and hasAnyAncestor(body(offline))

    private fun paragraph(text: String, offline: Boolean = false): SemanticsNodeInteraction {
        try {
            return waitFor(rendered(text, offline)).assertIsDisplayed()
        } catch (timeout: ComposeTimeoutException) {
            if (!offline) throw timeout
            val mode = app.getSharedPreferences(prefName, Context.MODE_PRIVATE).getString("novel_han_mode", null)
            val diskBook = OfflineStore.novelsFrom(File(files, "runtime")).singleOrNull { it.key == diskDir.name }
            val textNodes = ui.onAllNodes(hasAnyAncestor(body(true)) and
                SemanticsMatcher.keyIsDefined(SemanticsProperties.Text), useUnmergedTree = true)
            val lines = textNodes.fetchSemanticsNodes().flatMap { it.config[SemanticsProperties.Text] }
            throw AssertionError("离线正文未显示「$text」；novel_han_mode=$mode；" +
                "磁盘书=${diskBook?.key}，起始章=${diskBook?.startIndex}，已下载章=${diskBook?.downloadedIndices}；" +
                "offline_novel_body 段落=$lines\n${screenTree()}", timeout)
        }
    }

    private fun screenTree(): String {
        val roots = ui.onAllNodes(isRoot(), useUnmergedTree = true)
        return roots.fetchSemanticsNodes().indices.joinToString("\n") { roots[it].printToString(maxDepth = 18) }
    }

    private fun settings(expected: Form, choose: Form = expected, offline: Boolean = false) {
        ui.onNodeWithContentDescription(if (offline) "阅读辅助" else "阅读设置").performClick()
        fun checkSelection(selected: Form) {
            for (form in Form.entries) {
                val chip = ui.onNodeWithTag(form.tag).assert(hasText(form.label))
                if (form == selected) chip.assertIsSelected() else chip.assertIsNotSelected()
            }
        }
        checkSelection(expected)
        if (choose != expected) {
            ui.onNodeWithTag(choose.tag).performScrollTo().assertIsDisplayed().performClick()
            checkSelection(choose)
        }
        ui.onNodeWithText("关闭").performClick()
    }

    private fun back() = ui.onNodeWithContentDescription("返回").performClick()

    private fun assertOriginalFiles(dir: File) {
        for (number in 1..titles.size) {
            assertArrayEquals("第 ${number} 章原文缓存", raw(number).toByteArray(), cache(dir, number).readBytes())
        }
    }

    @Test fun diskOnlyReaderSwitchesBothWaysChangesChapterAndRestoresChoiceOnReopen() {
        mount()
        enterOffline()
        paragraph(Form.Original.north, offline = true)
        settings(Form.Original, Form.Simplified, offline = true)
        paragraph(Form.Simplified.north, offline = true)
        settings(Form.Simplified, Form.Traditional, offline = true)
        paragraph(Form.Traditional.north, offline = true)
        ui.onNodeWithText("下一章").performClick()
        paragraph(Form.Traditional.south, offline = true)
        ui.onNodeWithText("上一章").performClick()
        paragraph(Form.Traditional.north, offline = true)
        back()
        waitFor(hasTestTag("book_detail_list"))
        ui.onNodeWithText("← 返回").performClick()
        waitFor(hasTestTag("offline_shelf"))

        ui.activityRule.scenario.recreate()
        mount()
        enterOffline()
        paragraph(Form.Traditional.north, offline = true)
        settings(Form.Traditional, Form.Original, offline = true)
        paragraph(Form.Original.north, offline = true)
        back()
        waitFor(hasTestTag("disk_resume")).performClick()
        paragraph(Form.Original.north, offline = true)
        settings(Form.Original, offline = true)
        assertOriginalFiles(diskDir)
    }

    @Test fun engineReaderMapsSearchAndTouchInBothDirectionsAndSharesChoiceWithDiskReader() {
        val ep = connectWithSurvey()
        mount(ep)
        enterOnline("开始阅读")
        paragraph(Form.Original.north)

        var previous = Form.Original
        for (form in listOf(Form.Traditional, Form.Simplified)) {
            settings(previous, form)
            paragraph(form.north)
            locateAndCheckOriginalQuote(form)
            ui.onNodeWithText("上一章").performClick()
            paragraph(form.north)
            previous = form
        }
        back()
        enterOnline("继续阅读 第 1 章")
        paragraph(Form.Simplified.north)
        settings(Form.Simplified)
        back()
        waitFor(hasTestTag("book_detail_list"))

        ui.activityRule.scenario.recreate()
        mount()
        enterOffline()
        paragraph(Form.Simplified.north, offline = true)
        settings(Form.Simplified, Form.Original, offline = true)
        paragraph(Form.Original.north, offline = true)
        back()
        waitFor(hasTestTag("book_detail_list"))
        ui.onNodeWithText("← 返回").performClick()
        waitFor(hasTestTag("offline_shelf"))

        ui.activityRule.scenario.recreate()
        mount(ep)
        enterOnline("继续阅读 第 1 章")
        paragraph(Form.Original.north)
        settings(Form.Original)
        assertOriginalFiles(engineDir)
        assertOriginalFiles(diskDir)
    }

    @Test fun traditionalSearchAcrossPhraseBoundaryReturnsOriginalQuoteAndHighlightsDisplayedGlyphs() {
        mount(connectWithSurvey())
        enterOnline("开始阅读")
        paragraph(Form.Original.north)
        settings(Form.Original, Form.Traditional)
        paragraph(Form.Traditional.north)
        ui.onNodeWithText("下一章").performClick()
        paragraph(Form.Traditional.south)

        // In 头发发展 the adjacent 发 characters belong to different words: 頭髮 and 發展.
        val sourcePrefix = Form.Original.north.substringBefore("发发")
        readSearchHit("髮發", han = "s2t", chapter = 1, paragraph = 0, sourcePrefix = sourcePrefix,
            originalQuote = "发发")
        assertHighlight(Form.Traditional.north, Form.Traditional.north.indexOf("髮發"), "髮發")
    }

    private fun readSearchHit(query: String, han: String, chapter: Int, paragraph: Int, sourcePrefix: String,
                              originalQuote: String) {
        lastBookmarks = null
        lastSearch = null
        val rowsTag = hasTestTag("location_rows")
        val inForm = hasAnyAncestor(rowsTag)
        try {
            ui.onNodeWithText("书签/查找").assertIsDisplayed().performClick()
            val rows = waitFor(rowsTag)
            rows.performScrollToIndex(0)
            waitFor(hasSetTextAction() and inForm).performScrollTo().performTextReplacement(query)
            ui.waitUntil(30_000) { lastBookmarks != null }
            val bookmarks = requireNotNull(lastBookmarks)
            assertEquals("本次打开夹具的书签响应", 0, bookmarks.parsed().getJSONArray("items").length())
            waitFor(hasText("查找") and hasClickAction() and isEnabled() and inForm)
                .performScrollTo().assertIsDisplayed().performClick()
            ui.waitUntil(30_000) { lastSearch != null }
        } catch (timeout: ComposeTimeoutException) {
            throw AssertionError("查找「$query」($han) 超时，bookmarks=$lastBookmarks，" +
                "search=${lastSearch?.uri}\n${screenTree()}", timeout)
        }
        val call = requireNotNull(lastSearch)
        assertEquals(listOf(query), call.uri.getQueryParameters("q"))
        assertEquals(listOf(han), call.uri.getQueryParameters("han"))
        val items = call.response.parsed().getJSONArray("items")
        assertEquals(1, items.length())
        val anchor = items.getJSONObject(0)
        val start = sourcePrefix.codePointCount(0, sourcePrefix.length)
        assertEquals(url(chapter), anchor.getString("url"))
        assertEquals(paragraph, anchor.getInt("paragraph"))
        assertEquals(start, anchor.getInt("start"))
        assertEquals(originalQuote, anchor.getString("quote"))

        val result = hasTestTag("read_loc_${paragraph}_$start")
        ui.onNode(rowsTag).performScrollToNode(result)
        ui.onNode(result).performClick()
    }

    private fun assertHighlight(text: String, start: Int, displayedQuote: String): SemanticsNodeInteraction {
        val line = paragraph(text)
        val annotation = line.fetchSemanticsNode().config[SemanticsProperties.Text].single()
        val hit = annotation.spanStyles.single()
        assertEquals(start, hit.start)
        assertEquals(start + displayedQuote.length, hit.end)
        assertEquals(displayedQuote, annotation.text.substring(hit.start, hit.end))
        return line
    }

    private fun locateAndCheckOriginalQuote(form: Form) {
        val source = Form.Original
        val han = if (form == Form.Traditional) "s2t" else "t2s"
        readSearchHit(form.quote, han, chapter = 2, paragraph = targetParagraph, sourcePrefix = source.prefix,
            originalQuote = source.quote)
        val line = assertHighlight(form.target, form.prefix.length, form.quote)

        val layouts = mutableListOf<TextLayoutResult>()
        line.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val layout = layouts.single()
        val glyph = layout.getBoundingBox(form.prefix.length)
        val touch = glyph.center.copy(x = glyph.left + glyph.width * .2f)
        assertEquals(form.prefix.length, layout.getOffsetForPosition(touch))
        line.performTouchInput { longClick(touch, durationMillis = viewConfiguration.longPressTimeoutMillis + 200L) }
        waitFor(hasText(source.quote + source.suffix) and hasAnyAncestor(isDialog())).assertIsDisplayed()
        ui.onNodeWithText("关闭").performClick()
    }
}
