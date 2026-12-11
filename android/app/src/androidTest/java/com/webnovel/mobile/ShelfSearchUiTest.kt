package com.webnovel.mobile

import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import coil.ImageLoader
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.UUID

@RunWith(AndroidJUnit4::class)
class ShelfSearchUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    private val runId = UUID.randomUUID().toString().take(12)
    private val groupName = "航道档案-$runId"
    private lateinit var engine: EngineGateway
    private lateinit var ep: EngineEndpoint
    private var loader: ImageLoader? = null

    @Before fun connect() {
        engine = EngineGateway(ui.activity.applicationContext)
        check(runBlocking { engine.connect() } is EngineState.Ready)
        ep = requireNotNull(engine.currentEndpoint())
    }

    private fun get(path: String) = runBlocking { engine.httpText(ep.port, path).shelfResponse() }
    private fun change(body: JSONObject) = runBlocking {
        engine.httpPost(ep.port, "/api/shelves", body.toString()).shelfResponse()
    }
    private fun group() = get("/api/shelves?include_hidden=1").getJSONArray("groups").shelfObjects()
        .singleOrNull { it.getString("name") == groupName }

    @After fun cleanup() {
        try {
            if (::ep.isInitialized) group()?.let {
                change(JSONObject().put("op", "delete").put("id", it.getString("id"))
                    .put("revision", it.getLong("revision")))
            }
        } finally {
            loader?.shutdown()
            engine.close()
        }
    }

    private fun find(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }
    private fun text(value: String) = find(hasText(value))
    private fun tap(value: String) =
        find(hasText(value) and hasClickAction() and isEnabled() and !hasSetTextAction()).performClick()
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }

    private fun scrollTo(list: String, target: SemanticsMatcher) {
        val container = find(hasTestTag(list))
        ui.waitUntil(30_000) {
            runCatching { container.performScrollToNode(target) }.isSuccess
        }
    }

    private fun openSearch() = find(hasTestTag("open_shelf_search")).performClick()
    private fun query(value: String) {
        val field = find(hasSetTextAction())
        field.performTextReplacement(value)
        field.performImeAction()
    }

    private fun select(button: String, option: String) {
        tap(button)
        tap(option)
    }

    @Test fun searchBothKindsSaveEditAndRecomputeSmartGroup() {
        val novel = SelfTestBook("qa_chart_$runId")
        val draft = SelfTestBook("qa_draft_$runId")
        val comic = SelfTestComic()
        val runtime = File(ui.activity.filesDir, "runtime")
        val phrase = "港口 & 航道"
        val terms = "\"$phrase\" -草稿 author:陈序 tag:测绘$runId"
        val novelTitle = "$phrase 勘察纪要"
        val draftTitle = "$phrase 草稿"
        val comicTitle = "$phrase 图志"
        val publishedTitle = "$phrase 修订本"

        fun metadata(book: JSONObject) = book.put("author", "陈序")
            .put("tags", JSONArray().put("测绘$runId"))
        fun rename(book: SelfTestBook, title: String) {
            val file = File(runtime, "books/${book.bookKey}/_state.json")
            val state = JSONObject(file.readText())
            metadata(state.getJSONObject("book")).put("name", title)
            file.writeText(state.toString())
        }

        try {
            novel.create()
            draft.create()
            comic.create()
            rename(novel, novelTitle)
            rename(draft, draftTitle)
            val info = File(runtime, "manga/downloads/${comic.sourceKey}/${comic.comicIdValue}/_info.json")
            info.writeText(metadata(JSONObject(info.readText())).put("title", comicTitle).toString())

            openSearch()
            query(terms)
            text("共 2 部作品")
            ui.onNodeWithText(draftTitle).assertDoesNotExist()
            select("类型 · 全部类型", "小说")
            select("状态 · 全部状态", "未开始")
            text("共 1 部作品")
            tap(novelTitle)
            text("开始阅读")
            back()
            text("类型 · 小说")
            text("状态 · 未开始")
            find(hasSetTextAction()).assertTextContains(terms)
            select("类型 · 小说", "全部类型")
            text("共 2 部作品")
            tap("保存为智能分组")
            find(hasSetTextAction() and hasAnyAncestor(isDialog())).performTextInput(groupName)
            tap("创建分组")
            text(groupName)
            text("编辑规则")
            ui.onNodeWithText("移出").assertDoesNotExist()
            ui.onNodeWithText("排列作品").assertDoesNotExist()
            val first = requireNotNull(group())
            assertEquals(2, first.getInt("count"))
            assertEquals(terms, first.getJSONObject("rule").getString("q"))
            assertEquals("unstarted", first.getJSONObject("rule").getString("status"))

            tap(novelTitle)
            text("开始阅读")
            ui.novelTool(hasText("书架分组")).performClick()
            scrollTo("personal_shelves", hasText(groupName))
            find(hasTestTag("shelf_auto_" + first.getString("id"))).assertTextContains("智能分组 · 已按规则收录")
            ui.onNodeWithTag("shelf_toggle_" + first.getString("id")).assertDoesNotExist()
            back()
            ui.closeNovelTools()
            rename(draft, publishedTitle)
            back()
            scrollTo("personal_shelves", hasText(publishedTitle))
            text(publishedTitle)
            scrollTo("personal_shelves", hasText("编辑规则"))
            tap("编辑规则")
            find(hasSetTextAction()).assertTextContains(terms)
            select("类型 · 全部类型", "漫画")
            select("状态 · 未开始", "暂停")
            text("没有符合条件的作品，可调整检索词、类型或阅读状态。")
            tap("保存规则")
            text("暂无符合规则的作品，可编辑规则调整范围。")
            ui.activityRule.scenario.recreate()
            text("暂无符合规则的作品，可编辑规则调整范围。")
            tap("编辑规则")
            select("状态 · 暂停", "未开始")
            query("author:陈序 tag:测绘$runId")
            text("共 1 部作品")
            tap("保存规则")
            tap(comicTitle)
            find(hasTestTag("manga_detail_list"))
            scrollTo("manga_detail_list", hasTestTag("detail_chapter:${SelfTestComic.CH1_ID}"))
            find(hasTestTag("detail_chapter:${SelfTestComic.CH1_ID}")).assertTextContains(SelfTestComic.CH1_NAME, substring = true)
            back()
            text("编辑规则")
            val edited = requireNotNull(group())
            assertEquals(first.getString("id"), edited.getString("id"))
            assertTrue(edited.getLong("revision") > first.getLong("revision"))
            assertEquals("manga", edited.getJSONObject("rule").getString("kind"))
            assertEquals(1, edited.getInt("count"))
        } finally {
            comic.cleanupFixtureOnly()
            draft.cleanupFixtureOnly()
            novel.cleanupFixtureOnly()
        }
    }

    @Test fun paginateOpenRemoteNovelAndCorrectInvalidQuery() {
        val gid = change(JSONObject().put("op", "create").put("name", groupName)).getString("id")
        val prefix = "测站-$runId"
        for (number in 10..50) {
            val work = JSONObject().put("kind", "novel").put("title", "$prefix-$number")
            if (number == 50) work.put("source", "survey").put("url", "https://survey.invalid/$runId")
            else work.put("key", "$prefix-$number")
            change(JSONObject().put("op", "add").put("id", gid).put("item", work))
        }
        openSearch()
        query(prefix)
        text("共 41 部作品")
        text("$prefix-10").assertIsNotEnabled()
        scrollTo("shelf_search_list", hasText("下一页"))
        tap("下一页")
        tap("$prefix-50")
        text("下载到书库")
        tap("返回")
        ui.activityRule.scenario.recreate()
        scrollTo("shelf_search_list", hasText("2 / 2"))
        text("2 / 2")
        text("$prefix-50")
        tap("上一页")
        text("$prefix-10")
        query("\"$prefix")
        text("重试检索")
        text("保存为智能分组").assertIsNotEnabled()
        query("$prefix-50")
        text("共 1 部作品")
        tap("$prefix-50")
        text("查看作品简介")
    }

    @Test fun staleEditFromGroupListPreservesNewerRule() {
        val original = JSONObject().put("q", runId).put("kind", "").put("status", "dropped")
        val created = change(JSONObject().put("op", "create").put("name", groupName).put("rule", original))
        ui.rootShelfAction("open_personal_shelves").performClick()
        scrollTo("personal_shelves", hasText(groupName))
        tap(groupName)
        tap("编辑规则")
        select("状态 · 弃读", "在读")
        text("没有符合条件的作品，可调整检索词、类型或阅读状态。")

        val newer = JSONObject(original.toString()).put("status", "paused")
        change(JSONObject().put("op", "rule").put("id", created.getString("id"))
            .put("revision", created.getLong("revision")).put("rule", newer))
        tap("保存规则")
        text("分组已变化，请返回分组查看最新规则后再编辑。")
        back()
        tap("编辑规则")
        text("状态 · 暂停")
        text("保存规则").assertIsNotEnabled()
        assertEquals("paused", requireNotNull(group()).getJSONObject("rule").getString("status"))
    }

    // Only replace the external source response. The result cards, picker, shelf writes and
    // subsequent author/tag lookup all use the production UI and embedded library engine.
    private fun saveUndownloadedSearchHit(manga: Boolean) {
        val author = "勘测员$runId"
        val title = if (manga) "海港图志" else "海港档案"
        val source = if (manga) JSONObject().put("source", "mangadex").put("id", runId)
            else JSONObject().put("source_uid", "survey").put("book_url", "https://survey.invalid/$runId")
        val hit = JSONObject().put(if (manga) "title" else "name", title).put("author", author)
            .put("tags", if (manga) JSONArray().put("档案").put("测绘") else "档案、测绘")
            .put("sources", JSONArray().put(source))
        val responses = object : MangaSearchGateway by engine {
            override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int,
                                              onEvent: (JSONObject) -> Unit): Int {
                onEvent(JSONObject().put("finished", true).put("groups", JSONArray().put(hit))
                    .put("total", 1).put("done", 1).put("total_hits", 1))
                return 200
            }
        }
        val id = change(JSONObject().put("op", "create").put("name", groupName)).getString("id")
        val images = ImageLoader.Builder(ui.activity).build().also { loader = it }
        ui.activityRule.scenario.onActivity { activity -> activity.setContent {
            MaterialTheme {
                var picker by remember { mutableStateOf<Dest.Shelves?>(null) }
                val open: (Dest) -> Unit = { picker = it as Dest.Shelves }
                val shelves = picker
                when {
                    shelves != null -> PersonalShelves(engine, ep, shelves.itemJson, open, { picker = null })
                    manga -> MangaSearchScreen(responses, ep, images, open, {})
                    else -> NovelSearchScreen(engine, ep, open, {}, searchGateway = responses)
                }
            }
        } }
        val section = if (manga) "manga" else "novel"
        ui.onNodeWithTag("${section}_search_field").performTextInput(title)
        ui.onNodeWithTag("${section}_search_btn").performClick()
        scrollTo("${section}_search_results", hasText("分组"))
        tap("分组")
        scrollTo("personal_shelves", hasTestTag("shelf_toggle_$id"))
        val chip = find(hasTestTag("shelf_toggle_$id") and isEnabled())
        chip.performClick()
        find(hasTestTag("shelf_toggle_$id") and isSelected())
        ui.activityRule.scenario.recreate()
        openSearch()
        query("author:$author tag:测绘")
        text("共 1 部作品")
        text(title).assertIsEnabled()
        val entry = get("/api/shelves/$id").getJSONArray("entries").getJSONObject(0)
        assertEquals(author, entry.getString("author"))
        if (manga) assertFalse(entry.getBoolean("local")) else {
            assertFalse(entry.getBoolean("cached"))
            tap(title)
            text("下载到书库")
        }
    }

    @Test fun remoteNovelSearchKeepsAuthorAndTagsInManualShelf() = saveUndownloadedSearchHit(false)
    @Test fun remoteMangaSearchKeepsAuthorAndTagsInManualShelf() = saveUndownloadedSearchHit(true)
}
