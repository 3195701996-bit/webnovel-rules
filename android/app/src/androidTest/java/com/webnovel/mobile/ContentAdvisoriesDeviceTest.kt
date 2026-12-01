package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.net.ConnectivityManager
import android.net.Uri
import android.util.Log
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** Run on a disposable ReaderAdvisory139* emulator with Wi-Fi and cellular disabled. */
class ContentAdvisoriesDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private lateinit var engine: EngineGateway
    private lateinit var endpoint: EngineEndpoint
    private lateinit var catalog: AdvisoryCatalog
    private val cleanup = mutableListOf<() -> Unit>()
    private val base = "/api/content-advisories"
    private val survey = "水文测量"
    private val shift = "夜班"
    private val preferences = listOf(survey, shift)

    @Before fun open() {
        assertEquals("1", Shell.run("getprop ro.kernel.qemu").trim())
        assertTrue("Use a disposable advisory AVD", Shell.run("getprop ro.boot.qemu.avd_name")
            .trim().startsWith("ReaderAdvisory139"))
        val ctx = ui.activity.applicationContext
        val network = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        assertNull("Disable both Wi-Fi and mobile data before running", network.activeNetwork)
        engine = EngineGateway(ctx)
        endpoint = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        assertEquals(emptyList<String>(), preferenceList())
        catalog = AdvisoryCatalog()
        Log.i("Advisory139", "offline, engine=" + endpoint.instanceId + ", catalog=" + catalog.run)
    }

    @After fun close() {
        try {
            ui.activityRule.scenario.close()
            cleanup.asReversed().forEach { it() }
            if (::catalog.isInitialized) {
                runBlocking { engine.httpPut(endpoint.port, "$base/preferences", """{"topics":[]}""").parsed() }
                catalog.verify()
            }
        } finally {
            if (::catalog.isInitialized) catalog.close()
            if (::engine.isInitialized) engine.close()
        }
    }

    private fun JSONArray.labels() = List(length()) { getString(it) }
    private fun preferenceList() = runBlocking {
        engine.httpText(endpoint.port, "$base/preferences").parsed().getJSONArray("topics").labels()
    }

    private fun edition(kind: String, source: String, id: String) = JSONObject()
        .put("kind", kind).put("source", source).put("id", id)

    /** Read the production server independently of the view model, with no source evidence. */
    private fun inspect(work: JSONObject, status: String, vararg personal: String) {
        val row = runBlocking {
            val body = JSONObject().put("works", JSONArray().put(work)).toString()
            engine.httpPost(endpoint.port, "$base/evaluate", body).parsed().getJSONArray("results").getJSONObject(0)
        }
        assertEquals("$work: $row", status, row.getString("status"))
        assertEquals("$work: $row", personal.toList(), row.getJSONArray("personal").labels())
        Log.i("Advisory139", "$work $row")
    }

    /** Optional device evidence; filenames and log entries bind the PNG to this run and edition. */
    private fun capture(stage: String, vararg works: JSONObject) {
        if (InstrumentationRegistry.getArguments().getString("advisoryEvidence") != "true") return
        val directory = File(ui.activity.getExternalFilesDir(null), "advisory139")
        check(directory.mkdirs() || directory.isDirectory)
        val file = File(directory, "$stage-${catalog.run}.png")
        // PixelCopy the drawn Compose root; the display compositor may still hold the previous frame.
        ui.waitForIdle()
        val shot = ui.onRoot().captureToImage().asAndroidBitmap()
        try {
            file.outputStream().use { check(shot.compress(Bitmap.CompressFormat.PNG, 100, it)) }
        } finally { shot.recycle() }
        val hash = MessageDigest.getInstance("SHA-256").digest(file.readBytes()).joinToString("") { "%02x".format(it) }
        Log.i("Advisory139", "screenshot=${file.name} sha256=$hash revision=${BuildConfig.GIT_REVISION} editions=${works.toList()}")
    }

    private fun exists(m: SemanticsMatcher) =
        ui.onAllNodes(m, useUnmergedTree = true).fetchSemanticsNodes().isNotEmpty()

    private fun waitFor(m: SemanticsMatcher): SemanticsNodeInteraction {
        try {
            ui.waitUntil(25_000) { exists(m) }
        } catch (e: ComposeTimeoutException) {
            val trees = ui.onAllNodes(isRoot(), useUnmergedTree = true)
            val debug = trees.fetchSemanticsNodes().indices.joinToString("\n") { trees[it].printToString() }
            throw AssertionError("Missing ${m.description}\n$debug", e)
        }
        return ui.onAllNodes(m, useUnmergedTree = true).onLast()
    }

    private fun tag(s: String) = hasTestTag(s)
    private fun visible(m: SemanticsMatcher): SemanticsNodeInteraction {
        val node = waitFor(m)
        if (hasAnyAncestor(hasScrollAction()).matches(node.fetchSemanticsNode())) node.performScrollTo()
        return node.assertIsDisplayed()
    }
    private fun click(m: SemanticsMatcher) = visible(m).performClick()
    private fun text(s: String) = hasText(s)
    private fun scrollList(list: String, target: SemanticsMatcher) {
        val container = waitFor(tag(list))
        var last: AssertionError? = null
        try {
            ui.waitUntil(12_000) {
                try {
                    container.performScrollToNode(target)
                    true
                } catch (failure: AssertionError) {
                    last = failure
                    false
                }
            }
        } catch (timeout: ComposeTimeoutException) {
            throw AssertionError("Could not find ${target.description} in $list\n${container.printToString()}", last ?: timeout)
        }
    }

    private fun openBrowse(label: String) {
        click(text("浏览"))
        val list = waitFor(hasScrollToIndexAction() and hasAnyDescendant(text("发现漫画")))
        list.performScrollToNode(text(label))
        click(text(label))
    }

    private fun search(kind: String, query: String) {
        openBrowse(if (kind == "novel") "搜小说" else "搜漫画")
        waitFor(tag("${kind}_search_field")).performTextReplacement(query)
        click(tag("${kind}_search_btn"))
        waitFor(tag("${kind}_search_summary"))
    }

    private fun edit(button: String, old: List<String>, new: List<String>, work: JSONObject? = null) {
        val launcher = tag(button)
        if (work == null) visible(launcher and hasAnyDescendant(text("题材提示")))
        click(launcher)
        val field = waitFor(tag("advisory_topics") and isEnabled())
        waitFor(text(if (work == null) "题材提示偏好" else "个人备注") and hasAnyAncestor(isDialog()))
        field.assertTextContains(old.joinToString("\n"))
        work?.let {
            waitFor(hasText(it.getString("id"), substring = true) and
                hasText(it.getString("source"), substring = true)).assertExists()
            cleanup += {
                val body = JSONObject(it.toString()).put("topics", JSONArray())
                runBlocking { engine.httpPut(endpoint.port, "$base/personal", body.toString()).parsed() }
            }
        }
        catalog.resetEvaluation()
        field.performTextReplacement(new.joinToString("\n"))
        click(tag("advisory_save") and isEnabled())
        ui.waitUntil(15_000) { !exists(tag("advisory_topics")) }
        if (work == null) assertEquals(new, preferenceList())
    }

    private fun prefs(old: List<String>, new: List<String>) = edit("advisory_preferences", old, new)
    private fun personal(work: JSONObject, old: List<String>, new: List<String>) =
        edit("advisory_personal", old, new, work)

    private fun status(key: String, vararg fragments: String): SemanticsMatcher {
        var matcher = tag("advisory_status_$key") and hasText("题材提示", substring = true)
        for (word in fragments) matcher = matcher and hasText(word, substring = true)
        return matcher
    }

    private fun inCard(card: String, title: String) = hasAnyAncestor(
        tag(card) and hasAnyDescendant(text(title)))

    private fun shown(m: SemanticsMatcher) = visible(m)
    private fun off() {
        ui.waitUntil(12_000) {
            catalog.receivedOff() && listOf("unknown", "unmatched", "matched").none { exists(tag("advisory_status_$it")) }
        }
    }
    private fun back() {
        Shell.run("input keyevent KEYCODE_BACK")
        ui.waitForIdle()
    }
    private fun category(label: String) {
        openBrowse("探索（漫画分类 / 小说榜单）")
        if (label == "MangaDex") {
            click(tag("manga_cat_mangadex_popular"))
        } else {
            scrollList("explore_sources", text(label))
            click(text(label))
            click(text("港务文档"))
        }
    }

    private fun savedNovel(source: String, vararg sourceTopics: String): SelfTestBook {
        val key = Python.getInstance().getModule("engine.app_utils")
            .callAttr("book_key_of", source, catalog.url).toString()
        val saved = SelfTestBook(key)
        saved.create()
        cleanup += { saved.cleanupFixtureOnly() }
        val file = File(ui.activity.filesDir, "runtime/books/$key/_state.json")
        val state = JSONObject(file.readText())
        val topics = JSONArray()
        sourceTopics.forEach { topics.put(JSONObject().put("origin", "source").put("topic", it)) }
        state.getJSONObject("book").put("name", catalog.novel).put("author", "沈工")
            .put("source_uid", source).put("book_url", catalog.url).put("content_topics", topics)
            .put("tags", JSONArray(listOf(survey, shift)))
        file.writeText(state.toString())
        return saved
    }

    private fun searchShelf(title: String) {
        click(tag("open_shelf_search"))
        val query = waitFor(hasSetTextAction() and hasAnyAncestor(tag("shelf_search_list")))
        query.performTextReplacement(title)
        query.performImeAction()
    }

    @Test fun novelGroupedSearchCategoryAndSavedEdition() {
        val a = edition("novel", catalog.primary, catalog.url)
        val b = edition("novel", catalog.alternate, catalog.url)
        search("novel", catalog.novel)
        val expand = text("其他 1 个来源")
        scrollList("novel_search_results", expand)
        click(expand)
        off()
        scrollList("novel_search_results", tag("advisory_preferences"))
        prefs(emptyList(), preferences)
        val sourceMatch = status("matched", survey, "来源分类")
        val surveyEdition = status("matched", catalog.primary, catalog.url, survey, "来源分类")
        scrollList("novel_search_results", surveyEdition)
        shown(surveyEdition)
        shown(status("unknown", catalog.alternate, catalog.url, "资料不足"))
        capture("novel-search", a, b)
        click(hasContentDescription("查看${catalog.novel}详情（港史档案处）"))
        val dialog = hasAnyAncestor(isDialog())
        shown(status("unknown") and dialog)
        click(text("查看作品简介") and dialog)
        shown(sourceMatch and dialog)
        personal(b, emptyList(), listOf(shift))
        shown(status("matched", shift, "个人备注") and dialog)
        inspect(a, "unknown")
        inspect(b, "matched", shift)
        back()
        click(tag("novel_search_back"))
        category("水文测绘处")
        shown(sourceMatch)
        click(text(catalog.novel))
        shown(sourceMatch and dialog)
        click(text("查看作品简介") and dialog)
        shown(status("unknown") and dialog)
        back()
        back()
        back()
        back()
        category("港史档案处")
        shown(status("matched", shift, "个人备注"))
        click(text(catalog.novel))
        shown(status("matched", shift, "个人备注") and dialog)

        // The directories use the same URL hash and different source UIDs, as real downloads do.
        savedNovel(catalog.primary, survey)
        val saved = savedNovel(catalog.alternate)
        catalog.freezeSources()
        back()
        back()
        back()
        back()
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        searchShelf(catalog.novel)
        shown(text("共 2 部作品"))
        val firstRow = tag("shelf_search_row") and hasAnyDescendant(status("matched", catalog.primary, catalog.url))
        val secondRow = tag("shelf_search_row") and hasAnyDescendant(status("matched", catalog.alternate, catalog.url))
        val note = status("matched", shift, "个人备注")
        scrollList("shelf_search_list", firstRow)
        shown(sourceMatch and hasAnyAncestor(firstRow))
        assertFalse(exists(note and hasAnyAncestor(firstRow)))
        scrollList("shelf_search_list", secondRow)
        shown(note and hasAnyAncestor(secondRow))
        assertFalse(exists(sourceMatch and hasAnyAncestor(secondRow)))
        capture("novel-shelf", a, b)
        click(text(catalog.novel) and hasAnyAncestor(firstRow))
        ui.novelInfoNode(sourceMatch).assertIsDisplayed()
        shown(sourceMatch)
        assertFalse(exists(note))
        back()
        scrollList("shelf_search_list", secondRow)
        click(text(catalog.novel) and hasAnyAncestor(secondRow))
        ui.novelInfoNode(status("matched")).assertIsDisplayed()
        shown(status("matched", shift, "个人备注"))
        personal(b, listOf(shift), emptyList())
        shown(status("unknown", "资料不足"))
        inspect(b, "unknown")
        inspect(edition("novel", "local", saved.bookKey), "unknown")
        prefs(preferences, emptyList())
        off()
        inspect(a, "off")
    }

    @Test fun mangaSearchCategoriesAndCachedDetailKeepCommunityAndPersonalOrigins() {
        val mangaPreferences = listOf("office workers", shift)
        val a = edition("manga", "mangadex", catalog.comicId)
        val b = edition("manga", "mangadex", catalog.appendixId)
        search("manga", catalog.comic)
        waitFor(text(catalog.comic))
        off()
        prefs(emptyList(), mangaPreferences)
        val matched = status("matched", "office workers", "读者标注")
        scrollList("manga_search_results", matched)
        shown(matched and inCard("manga_result_card", catalog.comic))
        val unknown = status("unknown", "资料不足")
        scrollList("manga_search_results", unknown)
        shown(unknown and inCard("manga_result_card", catalog.appendix))
        click(text(catalog.appendix))
        ui.openMangaDetailTools()
        scrollList("manga_detail_list", unknown)
        shown(unknown)
        personal(b, emptyList(), listOf(shift))
        shown(status("matched", shift, "个人备注"))
        inspect(a, "unknown")
        inspect(b, "matched", shift)
        inspect(edition("manga", "baozi", catalog.appendixId), "unknown")
        back()
        back()
        scrollList("manga_search_results", tag("manga_search_back"))
        click(tag("manga_search_back"))
        category("MangaDex")
        shown(matched and inCard("manga_browse_card", catalog.comic))
        shown(status("matched", shift, "个人备注") and inCard("manga_browse_card", catalog.appendix))
        capture("manga-category", a, b)
        click(text(catalog.comic))
        ui.openMangaDetailTools()
        scrollList("manga_detail_list", matched)
        shown(matched)
        back()
        back()
        back()
        back()

        val cached = SelfTestComic("mangadex", catalog.appendixId)
        cached.create()
        cleanup += { cached.cleanupFixtureOnly() }
        val info = File(ui.activity.filesDir, "runtime/manga/downloads/mangadex/${catalog.appendixId}/_info.json")
        info.writeText(JSONObject(info.readText()).put("title", catalog.appendix).toString())
        catalog.freezeSources()
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        click(tag("manga_cached:mangadex:${catalog.appendixId}"))
        ui.openMangaDetailTools()
        scrollList("manga_detail_list", status("matched"))
        shown(status("matched", shift, "个人备注"))
        personal(b, listOf(shift), emptyList())
        shown(unknown)
        prefs(mangaPreferences, emptyList())
        off()
        inspect(b, "off")
    }

    @Test fun epubSubjectUsesPublisherOriginEvenWhenDescriptionMentionsAnotherPreference() {
        catalog.freezeSources()
        val title = "港区测量规程-" + catalog.run
        val ctx = ui.activity.applicationContext
        val original = File.createTempFile("hydrography-", ".epub", ctx.cacheDir)
        val item = try {
            ZipOutputStream(original.outputStream()).use { zip ->
                fun entry(path: String, value: String) {
                    zip.putNextEntry(ZipEntry(path))
                    zip.write(value.toByteArray())
                    zip.closeEntry()
                }
                entry("META-INF/container.xml",
                    """<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>""")
                entry("book.opf", """<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
                    <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>$title</dc:title>
                    <dc:creator>港务测量组</dc:creator><dc:subject>$survey</dc:subject>
                    <dc:description>两位资深工程师在夜班交接。</dc:description></metadata>
                    <manifest><item id="c" href="survey.xhtml" media-type="application/xhtml+xml"/></manifest>
                    <spine><itemref idref="c"/></spine></package>""")
                entry("survey.xhtml", "<html><body><p>夜班工程师核对水准点高程。</p></body></html>")
            }
            runBlocking { uploadDocument(ctx, endpoint, Uri.fromFile(original), "/api/books/import?filename=survey.epub") }
        } finally { original.delete() }
        assertTrue(item.getBoolean("created"))
        val key = item.getString("key")
        cleanup += { SelfTestBook(key).cleanupFixtureOnly() }
        // A library label passively carried on a saved record has no publisher provenance.
        val file = File(ctx.filesDir, "runtime/books/$key/_state.json")
        val saved = JSONObject(file.readText())
        saved.getJSONObject("book").put("tags", JSONArray(listOf(shift)))
        file.writeText(saved.toString())
        val work = edition("novel", "local", key)
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        click(text(title))
        ui.novelInfoNode(tag("advisory_preferences")).assertIsDisplayed()
        prefs(emptyList(), preferences)
        shown(status("matched", survey, "出版资料"))
        assertFalse(exists(status("matched", shift)))
        personal(work, emptyList(), listOf(shift))
        shown(status("matched", "$survey（出版资料）", "$shift（个人备注）"))
        capture("epub-detail", work)
        inspect(work, "matched", shift)

        back()
        searchShelf(title)
        val shelfMatch = status("matched", "$survey（出版资料）", "$shift（个人备注）")
        scrollList("shelf_search_list", shelfMatch)
        shown(shelfMatch)
        click(text(title))
        ui.novelInfoNode(shelfMatch).assertIsDisplayed()
        shown(shelfMatch)
        personal(work, listOf(shift), emptyList())
        prefs(preferences, listOf(shift))
        shown(status("unmatched", "现有资料未命中"))
        prefs(listOf(shift), emptyList())
        off()
    }

    @Test fun importedNovelUsesLocalKeyAndHandlesUnmatchedAndClearingOffline() {
        catalog.freezeSources()
        val title = "夜班水文测量记录-${catalog.run}"
        val ctx = ui.activity.applicationContext
        val input = File.createTempFile("harbor-", ".txt", ctx.cacheDir)
        val item = try {
            input.writeText("第一章 轮班交接\n四十二岁的测量工程师在夜班复核水文测量数据。${catalog.run}")
            runBlocking { uploadDocument(ctx, endpoint, Uri.fromFile(input), "/api/books/import?filename=" + Uri.encode("$title.txt")) }
        } finally { input.delete() }
        assertTrue(item.getBoolean("created"))
        val key = item.getString("key")
        val work = edition("novel", "local", key)
        cleanup += { SelfTestBook(key).cleanupFixtureOnly() }
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        click(text(title))
        ui.novelInfoNode(tag("advisory_preferences")).assertIsDisplayed()
        off()
        prefs(emptyList(), preferences)
        shown(status("unknown", "资料不足"))
        personal(work, emptyList(), listOf("资料归档"))
        shown(status("unmatched", "现有资料未命中"))
        inspect(work, "unmatched", "资料归档")
        // A second local client edits the preference while this editor has an older draft.
        click(tag("advisory_preferences"))
        val draft = waitFor(tag("advisory_topics"))
        draft.performTextReplacement("资料归档")
        runBlocking {
            engine.httpPut(endpoint.port, "$base/preferences", JSONObject()
                .put("topics", JSONArray(listOf("工程验收"))).toString()).parsed()
        }
        click(tag("advisory_save"))
        shown(tag("advisory_error") and hasText("其他页面", substring = true))
        assertEquals(listOf("工程验收"), preferenceList())
        draft.assertTextContains("资料归档")
        click(text("已核对，保留草稿"))
        click(tag("advisory_save") and isEnabled())
        ui.waitUntil(15_000) { !exists(tag("advisory_topics")) }
        assertEquals(listOf("资料归档"), preferenceList())
        shown(status("matched", "资料归档", "个人备注"))
        back()
        val previousInstance = endpoint.instanceId
        assertTrue(runBlocking { engine.stopEngine() })
        endpoint = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        assertNotEquals(previousInstance, endpoint.instanceId)
        Log.i("Advisory139", "restarted offline engine $previousInstance -> ${endpoint.instanceId}")
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        click(text(title))
        ui.novelInfoNode(status("matched")).assertIsDisplayed()
        shown(status("matched", "资料归档", "个人备注"))
        inspect(work, "matched", "资料归档")
        personal(work, listOf("资料归档"), emptyList())
        shown(status("unknown", "资料不足"))
        inspect(work, "unknown")
        prefs(listOf("资料归档"), emptyList())
        off()
        inspect(work, "off")
    }
}
