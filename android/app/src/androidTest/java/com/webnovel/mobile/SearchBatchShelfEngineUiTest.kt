package com.webnovel.mobile

import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import coil.ImageLoader
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList

/** Only the external source search stream is replaced. All other calls go over authenticated loopback. */
@RunWith(AndroidJUnit4::class)
class SearchBatchShelfEngineUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val runId = UUID.randomUUID().toString()
    private val title = "港区航道图志-${runId.take(12)}"
    private val author = "测绘员-${runId.take(8)}"
    private val groupName = "海图校勘-$runId"
    private val source = "mangadex"
    private val otherSource = "copymanga"
    private val chapter = "东港测线-${runId.take(8)}"
    private lateinit var engine: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var images: ImageLoader
    private var claimedStartupCheck = false
    private var groupId: String? = null
    private var ownFavoriteIds = false
    private val fixtureDirs = mutableListOf<File>()
    private val requests = CopyOnWriteArrayList<String>()

    @Volatile private var groupsReply: HttpText? = null
    @Volatile private var batchReply: HttpText? = null

    @Before fun connect() {
        assumeTrue("使用隔离测试模拟器", Shell.run("getprop ro.kernel.qemu").trim() == "1")
        engine = EngineGateway(ui.activity.applicationContext)
        val state = runBlocking { engine.connect() }
        check(state is EngineState.Ready) { "本机引擎启动失败：$state" }
        ep = state.endpoint
        images = engineImageLoader(ui.activity, ep)
        // Opening the real shelf must not start an update sweep of other subscriptions.
        claimedStartupCheck = MangaFavoriteStartupCheck.claim(ep.instanceId)
    }

    private fun get(path: String) = runBlocking { engine.httpText(ep.port, path).shelfResponse() }
    private fun changeGroup(body: JSONObject) = runBlocking {
        engine.httpPost(ep.port, "/api/shelves", body.toString()).shelfResponse()
    }
    private fun favoritesForRun() = get("/api/manga/favorites").getJSONArray("favorites").shelfObjects()
        .filter { it.getString("comic_id") == runId && it.getString("source") in setOf(source, otherSource) }

    @After fun cleanup() {
        try {
            ui.activityRule.scenario.close()
            groupId?.let { id ->
                val group = get("/api/shelves/$id").getJSONObject("group")
                check(group.getString("name") == groupName)
                changeGroup(JSONObject().put("op", "delete").put("id", id).put("revision", group.getLong("revision")))
            }
            if (ownFavoriteIds) {
                for (row in favoritesForRun()) {
                    val path = "/api/manga/favorites/${row.getString("source")}/$runId"
                    check(runBlocking { engine.httpDelete(ep.port, path) }.shelfResponse().getBoolean("ok"))
                }
                assertTrue(favoritesForRun().isEmpty())
            }
        } finally {
            if (claimedStartupCheck) MangaFavoriteStartupCheck.release(ep.instanceId)
            MangaReadCache.invalidate(source, runId)
            if (::images.isInitialized) releaseEngineImageLoader(images)
            if (::engine.isInitialized) engine.close()
            for (dir in fixtureDirs) check(dir.deleteRecursively()) { "未能清理本次测试目录 $dir" }
        }
    }

    private fun newFixtureDir(relative: String): File {
        val dir = File(ui.activity.filesDir, "runtime/$relative")
        check(dir.mkdirs()) { "测试目录必须是新建的：$dir" }
        fixtureDirs += dir
        return dir
    }

    private fun failure(message: String, cause: Throwable? = null): AssertionError {
        val tree = ui.onAllNodes(isRoot()).printToString(maxDepth = 16)
        return AssertionError("$message\n$requests\n分组 HTTP ${groupsReply?.code}，批量响应 $batchReply\n$tree", cause)
    }

    private fun await(description: String, condition: () -> Boolean) {
        try {
            ui.waitUntil(30_000, condition)
        } catch (timeout: ComposeTimeoutException) {
            throw failure(description, timeout)
        }
    }

    private fun find(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        await("未找到 $matcher") { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }

    private fun click(label: String) =
        find(hasText(label) and hasClickAction() and !hasSetTextAction() and isEnabled()).performClick()

    private fun scrollTo(list: SemanticsMatcher, item: SemanticsMatcher): SemanticsNodeInteraction {
        val container = find(list)
        try {
            container.performScrollToNode(item)
            return ui.onNode(item and hasAnyAncestor(list)).assertExists()
        } catch (error: AssertionError) {
            throw failure("在 $list 中滚动查找 $item 失败", error)
        }
    }

    private fun search(manga: Boolean, groups: JSONArray) {
        val streamPath = if (manga) "/api/manga/search/stream" else "/api/search/stream"
        val mixed = object : MangaSearchGateway by engine {
            override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int,
                                              onEvent: (JSONObject) -> Unit): Int {
                val query = Uri.parse(path)
                check(query.path == streamPath && query.getQueryParameter("q") == title)
                onEvent(JSONObject().put("groups", groups).put("finished", true).put("page", 1)
                    .put("done", 2).put("total", 2))
                return 200
            }
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                if (path.substringBefore('?') == "/api/shelves") requests.add("GET $path")
                return engine.httpText(port, path, auth).also {
                    if (path == "/api/shelves?manual_only=1") groupsReply = it
                }
            }
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                requests.add("POST $path")
                return engine.httpPost(port, path, json, auth).also {
                    if (path == "/api/shelves/batch") batchReply = it
                }
            }
        }
        ui.setContent {
            MaterialTheme {
                var library by remember { mutableStateOf(false) }
                val back = { library = true }
                when {
                    library -> AppShell(engine, EngineState.Ready(ep), "", {})
                    manga -> MangaSearchScreen(mixed, ep, images, {}, back)
                    else -> NovelSearchScreen(engine, ep, {}, back, searchGateway = mixed)
                }
            }
        }
        val kind = if (manga) "manga" else "novel"
        find(hasTestTag("${kind}_search_field")).performTextInput(title)
        find(hasTestTag("${kind}_search_btn") and isEnabled()).performClick()
    }

    private fun submitTo(destination: String, expectedStatus: Int = 200): JSONObject {
        groupsReply = null
        batchReply = null
        click("选择去向")
        val list = hasTestTag("search_batch_destinations")
        find(list).assertExists()
        val loading = hasText("正在读取手动分组…") and hasAnyAncestor(list)
        await("等待「$destination」的手动分组") {
            groupsReply != null && ui.onAllNodes(loading).fetchSemanticsNodes().isEmpty()
        }
        val groups = checkNotNull(groupsReply)
        if (groups.code != 200) throw failure("读取手动分组失败：HTTP ${groups.code} ${groups.body}")
        scrollTo(list, hasText(destination) and isSelectable()).performClick().assertIsSelected()
        click("确认加入")
        await("等待「$destination」的批量响应") { batchReply != null }
        val reply = checkNotNull(batchReply)
        if (reply.code != expectedStatus) throw failure("「$destination」预期 HTTP $expectedStatus，实际 $reply")
        return JSONObject(reply.body)
    }

    private fun checkAdded(destination: String, added: Int, existing: Int) {
        val result = submitTo(destination)
        val total = added + existing
        if (!result.getBoolean("ok") || result.getInt("added") != added ||
            result.getInt("existing") != existing || result.getInt("total") != total) {
            throw failure("「$destination」预期新增 $added，已存在 $existing，共 $total 个版本，实际 $result")
        }
        find(hasText("已加入「$destination」：新增 $added，已存在 $existing，共 $total 个版本")).assertExists()
    }

    private fun submitTwice(destination: String, vararg editions: SemanticsMatcher) {
        val count = editions.size
        for (attempt in 0..1) {
            click("批量收藏")
            for (edition in editions) {
                val row = isToggleable() and edition
                scrollTo(hasTestTag("search_batch_versions"), row).assertIsOff().performClick()
            }
            val added = if (attempt == 0) count else 0
            checkAdded(destination, added, count - added)
        }
        val roundTrip = listOf("GET /api/shelves?manual_only=1", "POST /api/shelves/batch")
        // Search evaluates topic evidence with a read-only POST before any grouping action.
        assertEquals(roundTrip + roundTrip, requests.filterNot { it == "POST /api/content-advisories/evaluate" })
    }

    private fun url(edition: String) = "https://charts.invalid/$runId/$edition"

    @Test fun staleOnlineEditionCanBeDeselectedAfterTheEngineRejectsTheBatch() {
        val id = changeGroup(JSONObject().put("op", "create").put("name", groupName)).getString("id")
        groupId = id
        val oldCard = "https://www.gutenberg.org/ebooks/14838"
        val currentCard = url("press")
        val sources = listOf(oldCard, currentCard).map { card ->
            JSONObject().put("source_uid", "survey").put("source_name", "书目索引").put("book_url", card)
        }
        search(false, JSONArray().put(JSONObject().put("name", title).put("sources", JSONArray(sources))))
        click("批量收藏")
        click("全选当前版本")
        val rejected = submitTo(groupName, expectedStatus = 409)
        assertTrue(rejected.toString(), rejected.getString("error").contains("已退出内置书目"))
        find(hasText("已退出内置书目", substring = true)).assertIsDisplayed()
        assertEquals(0, get("/api/shelves/$id").getInt("total"))
        click("返回选版本")
        val old = isToggleable() and hasText(oldCard)
        scrollTo(hasTestTag("search_batch_versions"), old).assertIsOn().performClick()
        checkAdded(groupName, added = 1, existing = 0)
        assertEquals(currentCard, get("/api/shelves/$id").getJSONArray("entries").getJSONObject(0).getString("url"))
    }

    @Test fun novelSelectionPersistsInManualGroupAndOpensExactEditions() {
        val groupNames = get("/api/shelves?include_hidden=1").getJSONArray("groups").shelfObjects()
        check(groupNames.none { it.getString("name") == groupName })
        val id = changeGroup(JSONObject().put("op", "create").put("name", groupName)).getString("id")
        groupId = id
        val selected = listOf("harbor-press", "harbor-archive")
        val sources = (listOf("harbor-draft") + selected).map { edition ->
            JSONObject().put("source_uid", edition).put("source_name", edition).put("book_url", url(edition))
                .put("tags", JSONArray().put("版本-$edition"))
        }
        search(false, JSONArray().put(JSONObject().put("name", title).put("author", author)
            .put("sources", JSONArray(sources))))
        submitTwice(groupName, hasText(url(selected[0])), hasText(url(selected[1])))

        val contents = get("/api/shelves/$id")
        assertEquals(2, contents.getInt("total"))
        val entries = contents.getJSONArray("entries").shelfObjects()
        assertEquals(selected.toSet(), entries.map { it.getString("source") }.toSet())
        for (row in entries) {
            val edition = row.getString("source")
            assertEquals(title, row.getString("title"))
            assertEquals(author, row.getString("author"))
            assertEquals(url(edition), row.getString("url"))
            assertEquals("版本-$edition", row.getJSONArray("tags").getString(0))
            assertFalse(row.getBoolean("cached"))
        }

        // Make one of the two persisted editions available locally. The other must still open its source dialog.
        val press = selected.first()
        val hash = MessageDigest.getInstance("MD5").digest(url(press).toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }.take(10)
        val key = "${press}_$hash"
        assertEquals(key, entries.single { it.getString("source") == press }.getString("key"))
        val intro = "版本校记 · $chapter"
        val book = JSONObject().put("name", title).put("author", author).put("source_uid", press)
            .put("book_url", url(press)).put("intro", intro)
        val chapterUrl = url(press) + "/1"
        val chapters = JSONArray().put(JSONObject().put("name", chapter).put("url", chapterUrl))
        val dir = newFixtureDir("books/$key")
        File(dir, "_state.json").writeText(JSONObject().put("book", book).put("chapters", chapters)
            .put("completed", JSONArray().put(chapterUrl)).put("failed", JSONObject()).toString())
        File(dir, SelfTestBook.cacheKeyOf(chapterUrl) + ".cache").writeText("$chapter\n潮位与航深测量记录。")

        find(hasTestTag("novel_search_back")).performClick()
        ui.rootShelfAction("open_personal_shelves").performClick()
        val list = hasTestTag("personal_shelves")
        find(hasText("新建分组") and isEnabled())
        scrollTo(list, hasText(groupName) and hasClickAction()).performClick()
        find(hasText("重命名") and isEnabled())
        fun openEdition(edition: String) {
            val work = hasText(title) and hasText(edition, substring = true) and
                hasText(author, substring = true) and isEnabled()
            scrollTo(list, work).performClick()
        }
        openEdition(selected.last())
        find(hasText("书源：${selected.last()}") and hasAnyAncestor(isDialog()))
        find(hasText("查看完整目录") and isEnabled())
        click("返回")
        openEdition(press)
        ui.novelInfoNode(hasText(title)).assertIsDisplayed()
        ui.novelInfoNode(hasText(author, substring = true)).assertIsDisplayed()
        ui.novelInfoNode(hasText(intro)).assertIsDisplayed()
    }

    @Test fun mangaFavoritePersistsSelectedSourceAndOpensItsActualCatalog() {
        check(favoritesForRun().isEmpty())
        ownFavoriteIds = true
        fun hit(provider: String, creator: String) = JSONObject().put("title", title).put("author", creator)
            .put("tags", JSONArray().put("航运史")).put("sources", JSONArray().put(JSONObject()
                .put("source", provider).put("source_name", provider).put("id", runId)))
        search(true, JSONArray().put(hit(otherSource, "港志编委")).put(hit(source, author)))
        submitTwice("漫画收藏并追更", hasText(runId) and hasText(source, substring = true))

        val favorite = favoritesForRun().single()
        assertEquals(runId, favorite.getString("comic_id"))
        assertEquals(source, favorite.getString("source"))
        assertEquals(source, favorite.getString("identity_source"))
        assertEquals(title, favorite.getString("title"))
        assertEquals(author, favorite.getString("author"))
        assertEquals("航运史", favorite.getJSONArray("tags").getString(0))

        // Seed only this edition's catalog and one physical page. Production detail and page preloading stay offline.
        val catalog = JSONObject().put("source", source).put("source_name", source).put("comic_id", runId)
            .put("title", title).put("author", author).put("chapters", JSONArray().put(
                JSONObject().put("id", "survey").put("name", chapter).put("download_page_count", 1)))
        File(newFixtureDir("manga/_cache/$source/$runId"), "_info_full.json").writeText(
            JSONObject().put("ts", System.currentTimeMillis() / 1000.0).put("data", catalog).toString())
        val download = newFixtureDir("manga/downloads/$source/$runId")
        File(download, "_info.json").writeText(catalog.toString())
        val pages = File(download, "survey")
        check(pages.mkdir())
        File(pages, "0000.jpg").writeBytes(SelfTestComic.makeJpeg(1))

        find(hasTestTag("manga_search_back")).performClick()
        find(hasTestTag("shelf_tab_2")).performClick()
        find(hasTestTag("favorite_filter_query")).performTextReplacement(title)
        click(title)
        val list = hasTestTag("manga_detail_list")
        val detail = hasAnyAncestor(list)
        find(detail and hasText(title)).assertIsDisplayed()
        find(detail and hasText(source)).assertIsDisplayed()
        ui.openMangaDetailTools()
        find(detail and hasText(author)).assertIsDisplayed()
        pressDetailBack()
        scrollTo(list, hasTestTag("detail_chapter:survey")).assertTextContains(chapter, substring = true).assertIsDisplayed()
    }
}
