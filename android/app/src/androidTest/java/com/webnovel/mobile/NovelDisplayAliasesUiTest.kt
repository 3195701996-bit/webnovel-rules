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
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList

/** Generated field records for two adult survey crews. All chapter URLs are local fixture URNs. */
class NovelDisplayAliasesUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    private val id = UUID.randomUUID().toString()
    private val north = "alias-north-$id"
    private val south = "alias-south-$id"
    private val northTitle = "Lin.Q 北岸测量班交接簿"
    private val southTitle = "Lin.Q 南岸测量班交接簿"
    private val chapter = "Lin.Q 测线"
    private val aliasChapter = "点 測線"
    private val url = "urn:survey:level-run:1"
    private val display = "  桥 📐𠀀 站  "
    private val rules = listOf("Lin" to display, "Lin.Q" to "点", "桥" to "Z", "  K.2  " to "B")
    private val sourceRow = "图层：〔  K.2  〕〔  Kx2  〕〔K.2〕／Lin.Q／LIN／lin／桥／📐𠀀。"
    private val aliasRow = "圖層：〔B〕〔  Kx2  〕〔K.2〕／点／LIN／lin／Z／📐𠀀。"
    private val rowWithLastRuleOff = aliasRow.replace("〔B〕", "〔  K.2  〕")
    private val prefix = "📍点Lin.Q／𠮷测线["
    private val suffix = "]入图。"
    private val sourceTarget = prefix + "Lin" + suffix
    private val hanTarget = "📍點Lin.Q／𠮷測線[Lin]入圖。"
    private val aliasTarget = "📍點点／𠮷測線[" + display + "]入圖。"
    private val sourceStart = prefix.codePointCount(0, prefix.length)
    private val cacheText = "$chapter\n\n$sourceRow\n$sourceTarget"

    private lateinit var app: Context
    private lateinit var files: File
    private lateinit var gateway: EngineGateway
    private var engineBook: SelfTestBook? = null
    private var endpoint: EngineEndpoint? = null
    private var offline = true
    private val readerPrefs = "reader_prefs"
    private val aliasPrefs = "novel_display_aliases"

    private data class Search(val uri: Uri, val json: String?, val response: HttpText)
    private val searches = CopyOnWriteArrayList<Search>()

    @Before fun prepare() {
        app = ui.activity.applicationContext
        files = File(app.cacheDir, "display-aliases-$id")
        gateway = object : EngineGateway(app) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                val response = super.httpText(port, path, auth)
                if (Uri.parse(path).path == bookPath(north, "/text-search")) {
                    searches.add(Search(Uri.parse(path), null, response))
                }
                return response
            }

            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                val response = super.httpPost(port, path, json, auth)
                if (Uri.parse(path).path == bookPath(north, "/text-search")) {
                    searches.add(Search(Uri.parse(path), requireNotNull(json), response))
                }
                return response
            }
        }
    }

    private fun bookDir(filesDir: File, key: String) = File(filesDir, "runtime/books/$key")
    private fun manifest(title: String) = JSONObject()
        .put("book", JSONObject().put("name", title).put("author", "测量工程师 Lin.Q"))
        .put("chapters", JSONArray().put(JSONObject().put("name", chapter).put("url", url)))
        .put("completed", JSONArray().put(url)).toString()

    private fun writeSurvey(filesDir: File, key: String, title: String) {
        val dir = bookDir(filesDir, key)
        check(dir.mkdirs())
        File(dir, "_state.json").writeText(manifest(title))
        File(dir, SelfTestBook.cacheKeyOf(url) + ".cache").writeText(cacheText)
    }

    private fun assertSurvey(filesDir: File, key: String, title: String) {
        val dir = bookDir(filesDir, key)
        assertArrayEquals(manifest(title).toByteArray(), File(dir, "_state.json").readBytes())
        assertArrayEquals(cacheText.toByteArray(), File(dir, SelfTestBook.cacheKeyOf(url) + ".cache").readBytes())
    }

    private fun prefName(name: String) = "${name}_survey_$id"

    @After fun cleanup() {
        try {
            ui.activityRule.scenario.close()
            endpoint?.let { ep ->
                // Remove only bookmarks attached to this run's generated edition.
                runBlocking {
                    val path = bookPath(north, "/bookmarks")
                    val marks = gateway.httpText(ep.port, path).parsed().getJSONArray("items")
                    for (i in 0 until marks.length()) {
                        gateway.httpDelete(ep.port, "$path/${marks.getJSONObject(i).getString("id")}").parsed()
                    }
                }
            }
        } finally {
            gateway.close()
            engineBook?.cleanupFixtureOnly()
            files.deleteRecursively()
            app.deleteSharedPreferences(prefName(readerPrefs))
            app.deleteSharedPreferences(prefName(aliasPrefs))
        }
    }

    private fun mount(ep: EngineEndpoint? = null) {
        offline = ep == null
        ui.activityRule.scenario.onActivity { activity ->
            val ctx = object : ContextWrapper(activity) {
                override fun getFilesDir() = files
                override fun getSharedPreferences(name: String, mode: Int): SharedPreferences =
                    super.getSharedPreferences(if (name == readerPrefs || name == aliasPrefs) prefName(name) else name, mode)
            }
            activity.setContent {
                CompositionLocalProvider(LocalContext provides ctx) {
                    MaterialTheme {
                        if (ep == null) {
                            AppShell(gateway, EngineState.Failed("测绘夹具", "离线"), "", onRetry = {})
                        } else {
                            var open by remember { mutableStateOf<Triple<Int, Int, String>?>(null) }
                            val location = open
                            if (location == null) {
                                BookDetailScreen(gateway, ep, north, onBack = {},
                                    onRead = { index, pct, url -> open = Triple(index, pct, url) })
                            } else {
                                NovelReaderScreen(gateway, ep, north, location.first, location.second,
                                    onBack = { open = null }, startUrl = location.third)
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

    private fun tag(value: String) = waitFor(hasTestTag(value))
    private fun click(value: String) = waitFor(hasText(value) and hasClickAction() and isEnabled()).performClick()
    private fun back() {
        ui.onNodeWithContentDescription("返回").performClick()
        if (offline) {
            tag("book_detail_list")
            ui.onNodeWithText("← 返回").performClick()
        }
    }
    private fun paragraph(value: String): SemanticsNodeInteraction {
        val body = hasTestTag(if (offline) "offline_novel_body" else "novel_chapter_body")
        return waitFor(hasText(value) and hasAnyAncestor(body)).assertIsDisplayed()
    }

    private fun enterOffline(title: String) {
        val entry = hasText(title) and hasClickAction()
        tag("offline_shelf").performScrollToNode(entry)
        ui.onNode(entry and hasAnyAncestor(hasTestTag("offline_shelf"))).performScrollTo().performClick()
        tag("disk_resume").performClick()
    }

    private fun openEditor(traditional: Boolean = false) {
        ui.onNodeWithContentDescription(if (offline) "阅读辅助" else "阅读设置").performClick()
        if (traditional) tag("novel_script_traditional").performScrollTo().performClick()
        tag("novel_alias_editor").performScrollTo().performClick()
    }

    private fun saveAndRead() {
        tag("novel_alias_save").performClick()
        click("关闭")
    }

    private fun addRules() {
        openEditor(traditional = true)
        tag("novel_alias_enabled").assertIsOff()
        tag("novel_alias_rows").performScrollToNode(hasTestTag("novel_alias_source"))
        for ((source, shown) in rules) {
            tag("novel_alias_source").performScrollTo().performTextReplacement(source)
            tag("novel_alias_display").performScrollTo().performTextReplacement(shown)
            tag("novel_alias_add").performScrollTo().performClick()
        }
        tag("novel_alias_rows").performScrollToIndex(0)
        tag("novel_alias_enabled").assertIsOn()
        saveAndRead()
        paragraph(aliasRow)
        paragraph(aliasTarget)
        waitFor(hasTestTag("novel_reader_title") and hasText(aliasChapter)).assertIsDisplayed()
    }

    private fun disableRules(indices: IntRange) {
        openEditor()
        val rows = tag("novel_alias_rows")
        for (index in indices) {
            val rowToggle = hasTestTag("novel_alias_enabled_$index")
            rows.performScrollToNode(rowToggle)
            ui.onNode(rowToggle).assertIsOn().performClick().assertIsOff()
        }
        rows.performScrollToIndex(0)
        tag("novel_alias_enabled").assertIsOn()
        saveAndRead()
    }

    private fun toggle(enabled: Boolean) {
        openEditor()
        val toggle = tag("novel_alias_enabled").performScrollTo()
        if (enabled) toggle.assertIsOff() else toggle.assertIsOn()
        toggle.performClick()
        saveAndRead()
    }

    @Test fun diskOnlyReaderRetainsDisabledRulesAcrossRecreationAndIsolatesBooks() {
        writeSurvey(files, north, northTitle)
        writeSurvey(files, south, southTitle)
        mount()
        enterOffline(northTitle)
        paragraph(sourceRow)
        addRules()
        disableRules(3..3)
        paragraph(rowWithLastRuleOff)
        back()
        enterOffline(southTitle)
        paragraph(hanTarget)
        back()
        enterOffline(northTitle)
        paragraph(aliasTarget)
        paragraph(rowWithLastRuleOff)
        toggle(enabled = false)
        paragraph(hanTarget)
        back()
        tag("offline_shelf")

        ui.activityRule.scenario.recreate()
        mount()
        enterOffline(northTitle)
        paragraph(hanTarget)
        toggle(enabled = true)
        paragraph(rowWithLastRuleOff)
        paragraph(aliasTarget)
        assertSurvey(files, north, northTitle)
        assertSurvey(files, south, southTitle)
        assertNull(gateway.currentEndpoint())
    }

    private fun search(query: String, initialBookmarks: String): Search {
        click("书签/查找")
        val rows = hasTestTag("location_rows")
        val within = hasAnyAncestor(rows)
        tag("location_rows").performScrollToIndex(0)
        waitFor(hasText(initialBookmarks) and within)
        waitFor(hasSetTextAction() and within).performScrollTo().performTextReplacement(query)
        val count = searches.size
        waitFor(hasText("查找") and hasClickAction() and isEnabled() and within).performScrollTo().performClick()
        ui.waitUntil(30_000) { searches.size > count }
        return searches[count]
    }

    private fun locationAction(action: String) {
        val button = hasTestTag("${action}_loc_1_$sourceStart") and isEnabled()
        tag("location_rows").performScrollToNode(button)
        ui.onNode(button).performClick()
    }

    private fun legacySearch(query: String): JSONArray {
        val get = search(query, "1 枚书签")
        assertNull("A search with no active aliases must use GET", get.json)
        assertEquals(setOf("q", "cursor", "han"), get.uri.queryParameterNames)
        assertEquals(query.trim(), get.uri.getQueryParameter("q"))
        assertEquals("", get.uri.getQueryParameter("cursor"))
        assertEquals("s2t", get.uri.getQueryParameter("han"))
        return get.response.parsed().getJSONArray("items")
    }

    private fun assertSourceAnchor(anchor: JSONObject) {
        assertEquals(url, anchor.getString("url"))
        assertEquals(chapter, anchor.getString("title"))
        assertEquals(1, anchor.getInt("paragraph"))
        assertEquals(sourceStart, anchor.getInt("start"))
        assertEquals("Lin", anchor.getString("quote"))
        val before = anchor.getString("before")
        assertTrue(before.endsWith(prefix))
        assertTrue("$sourceRow\n$prefix".endsWith(before))
        assertEquals(suffix, anchor.getString("after"))
    }

    private fun assertHighlight(text: String, highlighted: String): SemanticsNodeInteraction {
        // A resolved bookmark promotes a second measured page before dismissing the list.
        // Both the previous and the destination page can contain the same paragraph text.
        ui.waitUntil(30_000) { ui.onAllNodesWithTag("location_rows").fetchSemanticsNodes().isEmpty() }
        val node = paragraph(text)
        val annotation = node.fetchSemanticsNode().config[SemanticsProperties.Text].single()
        val span = annotation.spanStyles.single()
        val start = text.indexOf('[') + 1
        assertEquals(start, span.start)
        assertEquals(start + highlighted.length, span.end)
        assertEquals(highlighted, text.substring(span.start, span.end))
        return node
    }

    private fun longPressInsideDisplay() {
        val line = assertHighlight(aliasTarget, display)
        val layouts = mutableListOf<TextLayoutResult>()
        line.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val layout = layouts.single()
        val index = aliasTarget.indexOf('站')
        val bounds = layout.getBoundingBox(index)
        val point = bounds.center.copy(x = bounds.left + bounds.width * .2f)
        assertEquals(index, layout.getOffsetForPosition(point))
        line.performTouchInput { longClick(point, durationMillis = viewConfiguration.longPressTimeoutMillis + 200L) }
        waitFor(hasText("Lin$suffix") and hasAnyAncestor(isDialog())).assertIsDisplayed()
        click("关闭")
    }

    private fun assertOriginalExport(ep: EngineEndpoint) {
        val file = File.createTempFile("survey-", ".txt", app.cacheDir)
        try {
            val result = runBlocking { Export.streamToUri(app, ep.port, ep.token, bookPath(north, "/txt"), Uri.fromFile(file)) }
            assertNull(result.warning)
            assertArrayEquals("$chapter\n$sourceRow\n$sourceTarget".toByteArray(), file.readBytes())
        } finally {
            file.delete()
        }
    }

    @Test fun onlineSearchBookmarkAndTxtExportKeepSourceCoordinatesAndText() {
        writeSurvey(files, north, northTitle)
        writeSurvey(app.filesDir, north, northTitle)
        engineBook = SelfTestBook(north)
        val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        endpoint = ep
        mount(ep)
        tag("book_detail_list").performScrollToNode(hasText("开始阅读"))
        click("开始阅读")
        paragraph(sourceRow)
        addRules()

        disableRules(3..3)
        paragraph(rowWithLastRuleOff)
        // Only the replacement contains the spaces. Trimming here would also match paragraph 0.
        val query = " 📐𠀀 "
        val post = search(query, "本书还没有书签")
        assertNull(post.uri.encodedQuery)
        val request = JSONObject(requireNotNull(post.json) { "Enabled display-name search must POST JSON" })
        assertEquals(query, request.getString("q"))
        assertEquals("", request.getString("cursor"))
        assertEquals("s2t", request.getString("han"))
        val sent = request.getJSONArray("aliases")
        val active = rules.dropLast(1)
        assertEquals(active.size, sent.length())
        assertEquals(active.toSet(), (0 until sent.length()).map { i ->
            val rule = sent.getJSONObject(i)
            assertEquals(setOf("source", "display"), rule.keys().asSequence().toSet())
            rule.getString("source") to rule.getString("display")
        }.toSet())

        val items = post.response.parsed().getJSONArray("items")
        assertEquals(1, items.length())
        val hit = items.getJSONObject(0)
        assertSourceAnchor(hit)
        waitFor(hasText("已列出 1 处", substring = true))
        val excerpt = hit.getString("before") + "Lin" + suffix
        tag("location_rows").performScrollToNode(hasText(excerpt))
        ui.onNode(hasText(excerpt) and hasAnyAncestor(hasTestTag("location_rows"))).assertIsDisplayed()
        locationAction("save")
        tag("location_rows").performScrollToIndex(0)
        waitFor(hasText("已保存书签", substring = true))
        val bookmarks = File(app.filesDir, "runtime/novel_bookmarks.json")
        val saved = JSONObject(bookmarks.readText()).getJSONObject(north)
        val mark = saved.getJSONObject(saved.keys().asSequence().single())
        assertSourceAnchor(mark)
        for (field in listOf("before", "after", "revision")) assertEquals(hit.getString(field), mark.getString(field))
        locationAction("read")
        longPressInsideDisplay()
        assertOriginalExport(ep)

        back()
        val detail = hasTestTag("book_detail_list")
        val details = waitFor(detail)
        details.performScrollToNode(hasText(northTitle))
        ui.onNode(hasText(northTitle) and hasAnyAncestor(detail)).assertIsDisplayed()
        // Same edition and device preferences, with only its disk catalog available to the shell.
        ui.activityRule.scenario.recreate()
        mount()
        enterOffline(northTitle)
        paragraph(rowWithLastRuleOff)
        paragraph(aliasTarget)
        back()
        tag("offline_shelf")
        ui.activityRule.scenario.recreate()
        mount(ep)
        tag("book_detail_list").performScrollToNode(hasText("继续阅读 第 1 章"))
        click("继续阅读 第 1 章")
        tag("novel_chapter_body").performScrollToIndex(1)
        paragraph(rowWithLastRuleOff)
        paragraph(aliasTarget)
        toggle(enabled = false)
        paragraph(hanTarget)
        val rawHits = legacySearch(query)
        assertEquals(1, rawHits.length())
        assertEquals(0, rawHits.getJSONObject(0).getInt("paragraph"))
        assertEquals("📐𠀀", rawHits.getJSONObject(0).getString("quote"))
        click("关闭")
        toggle(enabled = true)
        paragraph(aliasTarget)
        // Rule 3 was already off. Leave the book enabled with all four rows off.
        disableRules(0..2)
        paragraph(hanTarget)
        val originalHits = legacySearch("  [Lin]  ")
        assertEquals(1, originalHits.length())
        val originalHit = originalHits.getJSONObject(0)
        assertEquals("[Lin]", originalHit.getString("quote"))
        assertEquals(sourceStart - 1, originalHit.getInt("start"))
        click("关闭")
        click("书签/查找")
        waitFor(hasText("1 枚书签"))
        locationAction("read")
        assertHighlight(hanTarget, "Lin")
        back()
        tag("book_detail_list")
        assertSurvey(app.filesDir, north, northTitle)
    }
}
