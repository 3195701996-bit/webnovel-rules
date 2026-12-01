package com.webnovel.mobile

import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList

/** Real navigation, membership, writes and collection screens. Source listings are original survey fixtures. */
@RunWith(AndroidJUnit4::class)
class DiscoveryQuickActionsUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val id = UUID.randomUUID().toString()
    private val title = "港池等深线复测图志-${id.take(8)}"
    private val transport = "copymanga_web"
    private val other = "mangadex"
    private val novelSource = "hydrographic-archive"
    private val novelSourceName = "港区图档馆"
    private val novelAuthor = "东岸测绘组"
    private fun sourceName(source: String) = when (source) {
        transport -> "海图档案馆"
        other -> "航道出版社"
        "copymanga" -> "港区图档"
        else -> source
    }
    private fun url(source: String) = "https://survey.example.invalid/$source/$id"
    private val membershipReads = CopyOnWriteArrayList<String>()
    private val additions = CopyOnWriteArrayList<JSONObject>()
    private val deletes = CopyOnWriteArrayList<String>()
    private val releaseOld = CompletableDeferred<Unit>()
    private val oldDelivered = CompletableDeferred<Unit>()
    @Volatile private var delayOld = false
    @Volatile private var failRead = false
    @Volatile private var failSave = false
    private lateinit var engine: EngineGateway
    private lateinit var ep: EngineEndpoint
    private var claimed = false

    private fun hit(source: String, workId: String = id, name: String = title) = JSONObject()
        .put("id", workId).put("title", name).put("author", "航道测量组").put("tags", JSONArray().put("水深测量"))
        .put("source", source).put("source_name", sourceName(source))

    @Before fun start() {
        assumeTrue("仅限隔离模拟器", Shell.run("getprop ro.kernel.qemu").trim() == "1")
        engine = object : EngineGateway(ui.activity.applicationContext) {
            override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int,
                                              onEvent: (JSONObject) -> Unit): Int {
                val uri = Uri.parse(path)
                check(uri.getQueryParameter("q") == title)
                val groups = when (uri.path) {
                    "/api/manga/search/stream" -> JSONArray(listOf(other, transport).map { source ->
                        val edition = JSONObject().put("source", source).put("source_name", sourceName(source)).put("id", id)
                        JSONObject().put("title", title).put("author", "航道测量组")
                            .put("tags", JSONArray().put("水深测量")).put("sources", JSONArray().put(edition))
                    })
                    "/api/search/stream" -> {
                        fun edition(source: String, author: String, address: String) = JSONObject()
                            .put("source_uid", source).put("source_name", novelSourceName)
                            .put("author", author).put("book_url", address)
                        val editions = JSONArray()
                            .put(edition("survey-press", "西岸测绘组", url("survey-press") + "/initial"))
                            .put(edition("survey-press", "西岸测绘组", url("survey-press") + "/revised"))
                            .put(edition(novelSource, novelAuthor, url(novelSource)))
                        JSONArray().put(JSONObject().put("name", title).put("author", "港池测绘组")
                            .put("sources", editions))
                    }
                    else -> error("意外的搜索 $path")
                }
                onEvent(JSONObject().put("groups", groups).put("done", 2).put("total", 2).put("finished", true))
                return 200
            }

            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                val uri = Uri.parse(path)
                when (uri.path) {
                    "/api/explore/sources" -> return HttpText(200, """{"sources":[],"manga":{"sources":[
                        {"key":"copymanga","name":"港区图档","categories":[{"name":"测线复核","key":"survey"}]}]}}""")
                    "/api/manga/browse" -> {
                        val filtered = uri.getQueryParameter("status") == "0"
                        val rows = JSONArray().put(hit("copymanga", if (filtered) id else "$id-old"))
                        repeat(23) { index -> rows.put(hit("copymanga", "$id-$index", "断面测量记录 $index")) }
                        return HttpText(200, JSONObject().put("results", rows).put("has_more", false).toString())
                    }
                    "/api/discovery-feed" -> {
                        val row = JSONObject().put("key", id).put("source", transport).put("source_name", sourceName(transport))
                            .put("title", title).put("href", "/manga_detail?source=$transport&id=$id")
                        val section = JSONObject().put("id", "survey").put("name", "港池测线订阅")
                            .put("query", JSONObject().put("kind", "manga")).put("description", "港区图幅校对")
                            .put("rows", JSONArray().put(row)).put("checked", System.currentTimeMillis() / 1000)
                        return HttpText(200, JSONObject().put("items", JSONArray().put(section)).put("ttl_seconds", 3600).toString())
                    }
                }
                if (path.startsWith("/api/manga/favorites/") && !path.contains("check-updates")) {
                    membershipReads.add(path)
                    if (delayOld && path.endsWith("$id-old")) {
                        // Even an uncancellable late response must not change a subsequently opened menu.
                        return withContext(NonCancellable) {
                            releaseOld.await()
                            oldDelivered.complete(Unit)
                            HttpText(200, """{"favorite":true}""")
                        }
                    }
                    if (failRead) {
                        failRead = false
                        return HttpText(200, """{"favorite":"unknown"}""")
                    }
                }
                for (source in listOf(transport, other, "copymanga")) {
                    if (path == mangaPath(source, id))
                        return HttpText(200, hit(source).put("comic_id", id).put("chapters", JSONArray()).toString())
                }
                return super.httpText(port, path, auth)
            }

            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                val body = JSONObject(json ?: "{}")
                when (path) {
                    "/api/shelves/batch" -> {
                        val work = body.getJSONArray("items").getJSONObject(0)
                        check(work.getString("title") == title)
                        additions.add(body)
                        if (failSave) {
                            failSave = false
                            return HttpText(200, """{"ok":false,"error":"测绘样本保存失败"}""")
                        }
                    }
                    "/api/shelves" -> check(body.getString("op") == "remove" && body.getString("id") == "later"
                        && body.getJSONObject("item").getString("url") == url(novelSource))
                    else -> error("就地操作触发意外写入 $path")
                }
                return super.httpPost(port, path, json, auth)
            }

            override suspend fun httpDelete(port: Int, path: String, auth: Boolean): HttpText {
                check(path in listOf(transport, "copymanga", other).map { "/api/manga/favorites/$it/$id" })
                deletes.add(path)
                return super.httpDelete(port, path, auth)
            }
        }
        val state = runBlocking { engine.connect() }
        check(state is EngineState.Ready) { "本机引擎未就绪：$state" }
        ep = state.endpoint
        claimed = MangaFavoriteStartupCheck.claim(ep.instanceId)
        ui.setContent { MaterialTheme { AppShell(engine, state, "", {}) } }
    }

    @After fun cleanup() {
        releaseOld.complete(Unit)
        try {
            ui.activityRule.scenario.close()
            if (::ep.isInitialized) runBlocking {
                for (work in additions.map { it.getJSONArray("items").getJSONObject(0) }
                    .distinctBy { it.getString("source") }) {
                    val response = if (work.getString("kind") == "manga") {
                        check(work.getString("key") == id)
                        engine.httpDelete(ep.port, "/api/manga/favorites/${work.getString("source")}/$id")
                    } else {
                        engine.httpPost(ep.port, "/api/shelves", JSONObject().put("op", "remove")
                            .put("id", "later").put("item", work).toString())
                    }
                    check(response.shelfResponse().getBoolean("ok"))
                }
            }
        } finally {
            if (claimed) MangaFavoriteStartupCheck.release(ep.instanceId)
            if (::engine.isInitialized) engine.close()
            for (source in listOf(transport, other, "copymanga")) MangaReadCache.invalidate(source, id)
        }
    }

    private fun find(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }
    private fun click(label: String) = find(hasText(label) and hasClickAction() and !hasSetTextAction() and isEnabled()).performClick()
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun browse(entry: String) {
        click("浏览")
        find(hasScrollAction()).performScrollToNode(hasText(entry))
        click(entry)
    }
    private fun submitSearch(kind: String) {
        find(hasTestTag("${kind}_search_field")).performTextReplacement(title)
        find(hasTestTag("${kind}_search_btn") and isEnabled()).performClick()
    }
    private fun card(listTag: String, match: SemanticsMatcher): SemanticsNodeInteraction {
        val list = find(hasTestTag(listTag))
        ui.waitUntil(30_000) { runCatching { list.performScrollToNode(match) }.isSuccess }
        return find(match).assertIsDisplayed()
    }
    private fun assertDialogOmits(vararg identifiers: String) {
        for (identifier in identifiers) {
            ui.onNode(hasAnyAncestor(isDialog()) and hasText(identifier, substring = true), useUnmergedTree = true)
                .assertDoesNotExist()
        }
    }

    private fun hold(node: SemanticsNodeInteraction) = node.performTouchInput {
        longClick(Offset(width * 0.25f, center.y))
    }

    private fun favoritesThenReturn(source: String) {
        click("书架")
        find(hasTestTag("shelf_tab_2")).performClick()
        find(hasTestTag("favorite_filter_query")).performTextReplacement(title)
        click(title)
        find(hasTestTag("manga_detail_list"))
        val detail = hasAnyAncestor(hasTestTag("manga_detail_list"))
        find(hasText(title) and detail).assertIsDisplayed()
        find(hasText("· ${sourceName(source)}") and detail).assertIsDisplayed()
        back()
        find(hasTestTag("favorite_filter_query")).assertTextContains(title)
        find(hasText(title) and hasClickAction() and !hasSetTextAction()).assertIsDisplayed()
    }

    @Test fun searchChecksExactEditionRetriesAndReturnsFromFavorites() {
        browse("搜漫画")
        submitSearch("manga")
        val edition = hasTestTag("manga_result_card") and hasText(sourceName(transport), substring = true)
        fun target() = card("manga_search_results", edition)
        val selected = target()
        assertTrue(membershipReads.isEmpty())
        failRead = true
        hold(selected)
        val dialog = hasAnyAncestor(isDialog())
        find(dialog and hasText(sourceName(transport))).assertIsDisplayed()
        find(dialog and hasText("作者 航道测量组")).assertIsDisplayed()
        assertDialogOmits(transport, id)
        click("重新读取")
        failSave = true
        click("收藏")
        find(hasText("测绘样本保存失败")).assertIsDisplayed()
        ui.onAllNodesWithText("已加入收藏").assertCountEquals(0)
        click("重试收藏")
        find(edition and hasText("已加入收藏")).assertIsDisplayed()
        val batch = additions.last()
        assertTrue(batch.getBoolean("favorite"))
        assertEquals(transport, batch.getJSONArray("items").getJSONObject(0).getString("source"))
        assertEquals(id, batch.getJSONArray("items").getJSONObject(0).getString("key"))
        hold(target())
        find(hasText("取消收藏") and isEnabled())
        click("关闭")
        hold(card("manga_search_results", hasTestTag("manga_result_card") and hasText(sourceName(other), substring = true)))
        find(hasText("收藏") and isEnabled())
        click("关闭")
        assertEquals(listOf(transport, transport, transport, other).map { "/api/manga/favorites/$it/$id" }, membershipReads)

        target().performTouchInput { click(Offset(width * 0.25f, center.y)) }
        find(hasTestTag("manga_detail_list"))
        back()
        target().assertIsDisplayed()
        back()
        favoritesThenReturn(transport)
        browse("搜漫画")
        hold(target())
        click("取消收藏")
        find(edition and hasText("已取消收藏")).assertIsDisplayed()
        assertEquals(listOf("/api/manga/favorites/$transport/$id"), deletes)
        hold(target())
        find(hasText("收藏") and isEnabled()).assertIsDisplayed()
    }

    @Test fun categoryScrollAndDelayedMembershipCannotChangeFilteredWork() {
        val entry = "探索（漫画分类 / 小说榜单）"
        browse(entry)
        click("测线复核")
        val match = hasTestTag("manga_browse_card") and hasText(title)
        fun target() = card("manga_browse_list", match)
        target().performTouchInput { swipeUp() }
        ui.onAllNodes(isDialog()).assertCountEquals(0)
        assertTrue(membershipReads.isEmpty())
        delayOld = true
        hold(target())
        ui.waitUntil(10_000) { membershipReads.any { it.endsWith("$id-old") } }
        click("关闭")
        find(hasTestTag("browse_filters")).performClick()
        find(hasTestTag("browse_filter_status_0")).performScrollTo().performClick()
        hold(target())
        find(hasText("收藏") and isEnabled())
        releaseOld.complete(Unit)
        ui.waitUntil(10_000) { oldDelivered.isCompleted }
        click("收藏")
        find(match and hasText("已加入收藏")).assertIsDisplayed()
        assertEquals(id, additions.single().getJSONArray("items").getJSONObject(0).getString("key"))
        back()
        find(hasText("测线复核"))
        back()
        favoritesThenReturn("copymanga")
        browse(entry)
        click("测线复核")
        find(hasTestTag("browse_filters")).performClick()
        find(hasTestTag("browse_filter_status_0")).performScrollTo().performClick()
        hold(target())
        click("取消收藏")
        find(match and hasText("已取消收藏")).assertIsDisplayed()
        assertEquals(listOf("/api/manga/favorites/copymanga/$id"), deletes)
    }

    @Test fun groupedNovelSelectsExactSourceAndReturnsFromLaterShelf() {
        browse("搜小说")
        submitSearch("novel")
        fun chooseEdition() {
            card("novel_search_results", hasTestTag("novel_result_card") and hasText(title))
            // Touch the group title, outside the individual edition buttons.
            ui.onNode(hasText(title) and hasAnyAncestor(hasTestTag("novel_result_card")), useUnmergedTree = true)
                .performTouchInput { longClick() }
            val choice = hasAnyAncestor(isDialog()) and hasClickAction() and hasText(novelSourceName)
            find(choice and hasText("作者 西岸测绘组") and hasText("作品编号 initial")).assertExists()
            find(choice and hasText("作者 西岸测绘组") and hasText("作品编号 revised")).assertExists()
            val selected = find(choice and hasText("作者 $novelAuthor"))
            selected.assert(!hasText("作品编号", substring = true))
            assertDialogOmits("survey-press", novelSource, "https://")
            selected.performClick()
            val dialog = hasAnyAncestor(isDialog())
            find(dialog and hasText(title)).assertIsDisplayed()
            find(dialog and hasText(novelSourceName)).assertIsDisplayed()
            find(dialog and hasText("作者 $novelAuthor")).assertIsDisplayed()
            assertDialogOmits(novelSource, url(novelSource), "作品编号")
        }
        chooseEdition()
        click("加入稍后读")
        find(hasText("已加入稍后读 · $novelSourceName")).assertIsDisplayed()
        val request = additions.single()
        assertEquals("later", request.getString("id"))
        val work = request.getJSONArray("items").getJSONObject(0)
        assertEquals(novelSource, work.getString("source"))
        assertEquals(url(novelSource), work.getString("url"))
        assertEquals(novelAuthor, work.getString("author"))
        back()
        click("书架")
        find(hasTestTag("open_personal_shelves")).performClick()
        card("personal_shelves", hasText("稍后读") and hasClickAction()).performClick()
        card("personal_shelves", hasText(title) and hasText(novelSource, substring = true)).performClick()
        find(hasText("书源：$novelSource")).assertIsDisplayed()
        find(hasText("查看完整目录")).assertIsEnabled()
        click("返回")
        back()
        back()
        browse("搜小说")
        chooseEdition()
        click("移出稍后读")
        find(hasText("已移出稍后读 · $novelSourceName")).assertIsDisplayed()
        chooseEdition()
        find(hasText("加入稍后读") and isEnabled()).assertIsDisplayed()
    }

    @Test fun feedRowUsesTheSameFavoriteAsTheShelf() {
        browse("发现订阅")
        val row = hasText(title) and hasText(sourceName(transport)) and hasClickAction()
        hold(find(row))
        click("收藏")
        find(row and hasText("已加入收藏")).assertIsDisplayed()
        back()
        favoritesThenReturn(transport)
        browse("发现订阅")
        hold(find(row))
        click("取消收藏")
        find(row and hasText("已取消收藏")).assertIsDisplayed()
    }
}
