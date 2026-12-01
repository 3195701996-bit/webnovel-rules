package com.webnovel.mobile

import android.net.Uri
import android.view.KeyEvent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import coil.request.CachePolicy
import kotlinx.coroutines.CompletableDeferred
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** Production search UI with in-memory replies. The host activity never starts the library service. */
@RunWith(AndroidJUnit4::class)
class SearchBatchShelfUiTest {
    @get:Rule val ui = createComposeRule()
    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val ep = EngineEndpoint("batch-fixture", 1, "")
    private val related = lazy { EngineGateway(context) }
    private val images = lazy { ImageLoader.Builder(context)
        .networkCachePolicy(CachePolicy.DISABLED).diskCachePolicy(CachePolicy.DISABLED).build() }
    private val api = Fixture()
    private val late = CompletableDeferred<Unit>()
    private var opened: Dest? = null

    @After fun close() {
        late.complete(Unit)
        if (related.isInitialized()) related.value.close()
        if (images.isInitialized()) images.value.shutdown()
    }

    private class Fixture : MangaSearchGateway {
        lateinit var stream: suspend ((JSONObject) -> Unit) -> Unit
        val streamEnded = CompletableDeferred<Unit>()
        val batches = mutableListOf<JSONObject>()
        val previews = mutableListOf<JSONObject>()
        val catalogs = mutableListOf<JSONObject>()
        var localEdition: String? = null
        val replies = ArrayDeque<HttpText>()
        var nextPage: JSONObject? = null
        var failGroupReads = 0
        override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int,
                                          onEvent: (JSONObject) -> Unit): Int {
            check(Uri.parse(path).path in setOf("/api/search/stream", "/api/manga/search/stream"))
            stream(onEvent)
            streamEnded.complete(Unit)
            return 200
        }

        override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText = when {
            path.startsWith("/api/books/") -> if (path == localEdition) HttpText(200, """{"chapters":[]}""")
                else HttpText(404, "{}")
            path in setOf("/api/sources", "/api/manga/sources") -> HttpText(200, """{"sources":[]}""")
            path == "/api/shelves?manual_only=1" -> {
                if (failGroupReads > 0) {
                    failGroupReads--
                    HttpText(503, """{"error":"手动分组暂不可用"}""")
                } else HttpText(200, """{"groups":[{"id":"later","name":"稍后读","builtin":true},
                    {"id":"maps","name":"地图档案"},{"id":"hidden","name":"隐藏分组","hidden":true},
                    {"id":"smart","name":"智能分组","rule":{"kind":"novel"}}]}""")
            }
            Uri.parse(path).path == "/api/manga/search" -> {
                check(Uri.parse(path).getQueryParameter("page") == "2")
                HttpText(200, requireNotNull(nextPage).toString())
            }
            else -> error("Unexpected read: $path")
        }

        override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
            val body = JSONObject(requireNotNull(json))
            return when (path) {
                "/api/shelves/batch" -> {
                    batches += body
                    replies.removeFirst()
                }
                "/api/search-toc?page=1" -> {
                    catalogs += body
                    val revision = if (catalogs.size == 1) "initial" else "revised"
                    HttpText(200, """{"catalog_revision":"$revision","has_more":true,"chapter_count":5001,"chapters":[{"name":"港区潮汐"},{"name":"航道测量"}]}""")
                }
                "/api/search-toc?page=2&catalog_revision=initial" -> HttpText(409, "{}")
                "/api/search-toc?page=2&catalog_revision=revised" -> HttpText(200, """{"chapter_count":5001,"chapters":[{"name":"潮位附录"}]}""")
                "/api/search-detail" -> {
                    previews += body
                    HttpText(200, """{"ok":true,"intro":"版本校勘说明"}""")
                }
                else -> error("Unexpected write: $path")
            }
        }
    }

    private fun outcome(added: Int, existing: Int) = HttpText(200, JSONObject().put("ok", true)
        .put("added", added).put("existing", existing).put("total", added + existing).toString())

    private fun event(groups: JSONArray, finished: Boolean = true) = JSONObject().put("groups", groups)
        .put("finished", finished).put("done", if (finished) 2 else 1).put("total", 2)

    private fun address(source: String) = "https://$source.invalid/works/log"
    private val cover = "https://charts.invalid/cover.jpg"
    private fun novels(vararg sources: String): JSONArray {
        val editions = sources.map { source -> JSONObject().put("source_uid", source)
            .put("source_name", "档案馆 $source").put("book_url", address(source))
            .put("tags", JSONArray().put("校勘本 $source")) }
        return JSONArray().put(JSONObject().put("name", "航海日志").put("author", "沈川")
            .put("cover", cover).put("tags", JSONArray().put("航海")).put("sources", JSONArray(editions)))
    }

    private fun comic(source: String, id: String) = JSONObject().put("title", "海港图志").put("author", "林舟")
        .put("cover", cover).put("tags", JSONArray().put("测绘")).put("sources", JSONArray().put(
            JSONObject().put("source", source).put("source_name", "图档馆 $source").put("id", id)))

    private fun show(manga: Boolean) {
        ui.setContent { MaterialTheme {
            if (manga) MangaSearchScreen(api, ep, images.value, { opened = it }, {})
            else NovelSearchScreen(related.value, ep, { opened = it }, {}, searchGateway = api)
        } }
        val prefix = if (manga) "manga" else "novel"
        ui.onNodeWithTag("${prefix}_search_field").performTextInput(if (manga) "海港" else "航海")
        ui.onNodeWithTag("${prefix}_search_field").performImeAction()
        tap("批量收藏")
    }

    private fun tap(text: String) = ui.onNodeWithText(text).performClick()
    private fun edition(locator: String) = ui.onNode(isToggleable() and hasText(locator))
    private fun verifyLocations() {
        ui.onNodeWithText("智能分组").assertDoesNotExist()
        ui.onNodeWithText("隐藏分组").assertDoesNotExist()
        ui.onNodeWithText("稍后读").assertExists()
        ui.onNodeWithText("确认加入").assertIsNotEnabled()
    }

    @Test fun novelKeepsChosenSourceThroughLateSnapshotAndRetryThenOpensItsDetails() {
        api.stream = { emit ->
            emit(event(novels("alpha", "beta", "beta"), finished = false))
            late.await()
            emit(event(novels("delta", "alpha", "beta")))
        }
        api.replies.add(HttpText(503, """{"error":"分组写入暂时失败"}"""))
        api.replies.add(outcome(0, 1))
        show(manga = false)
        ui.onNodeWithText("选择去向").assertIsNotEnabled()
        edition(address("beta")).performScrollTo().performClick()
        late.complete(Unit)
        ui.waitUntil(5_000) { api.streamEnded.isCompleted }
        edition(address("delta")).assertDoesNotExist()
        edition(address("beta")).assertIsOn()
        tap("选择去向")
        verifyLocations()
        ui.onNodeWithText("漫画收藏并追更").assertDoesNotExist()
        tap("稍后读")
        tap("确认加入")
        ui.onNodeWithText("分组写入暂时失败").assertIsDisplayed()
        ui.onNodeWithText("稍后读").assertIsSelected()
        tap("重试")
        ui.onNodeWithText("新增 0，已存在 1，共 1 个版本", substring = true).assertExists()
        ui.runOnIdle {
            assertEquals(2, api.batches.size)
            assertEquals(api.batches[0].toString(), api.batches[1].toString())
            val request = api.batches.last()
            assertFalse(request.has("favorite"))
            assertEquals("later", request.getString("id"))
            val item = request.getJSONArray("items").shelfObjects().single()
            assertEquals("novel", item.getString("kind"))
            assertEquals("航海日志", item.getString("title"))
            assertEquals("沈川", item.getString("author"))
            assertEquals("校勘本 beta", item.getJSONArray("tags").getString(0))
            assertEquals("beta", item.getString("source"))
            assertEquals(address("beta"), item.getString("url"))
            assertEquals(cover, item.getString("cover"))
        }
        val results = ui.onNodeWithTag("novel_search_results")
        results.performScrollToNode(hasText("其他 2 个来源"))
        tap("其他 2 个来源")
        val preview = hasContentDescription("查看航海日志详情（档案馆 beta）")
        results.performScrollToNode(preview)
        ui.onNode(preview).performScrollTo().performClick()
        tap("查看作品简介")
        ui.onNodeWithText("版本校勘说明").assertExists()
        ui.runOnIdle {
            assertEquals("beta", api.previews.single().getString("source_uid"))
            assertEquals(address("beta"), api.previews.single().getString("book_url"))
        }
        tap("查看完整目录")
        ui.onNodeWithText("2 · 航道测量").assertIsDisplayed()
        assertEquals(setOf("source_uid", "book_url"), api.catalogs.single().keys().asSequence().toSet())
        assertEquals("beta", api.catalogs.single().getString("source_uid"))
        assertEquals(address("beta"), api.catalogs.single().getString("book_url"))
        tap("下一页")
        tap("查看新版目录")
        ui.onNodeWithText("2 · 航道测量").assertIsDisplayed()
        tap("下一页")
        ui.onNodeWithText("5001 · 潮位附录").assertIsDisplayed()
        tap("返回作品")
        val owned = searchNovelKey("beta", address("beta"))
        api.localEdition = bookPath(owned)
        tap("查看完整目录")
        ui.waitUntil(5_000) { opened == Dest.Detail(owned) }
        assertEquals(2, api.catalogs.size)
    }

    @Test fun mangaKeepsConcreteFavoriteThroughLateResultsAndOpensSameEditionAfterCancel() {
        val first = JSONArray().put(comic("atlas", "plate-2")).put(comic("charts", "plate-2"))
        api.stream = { emit ->
            emit(event(first, finished = false))
            late.await()
            emit(event(JSONArray().put(comic("extra", "plate-3")).put(comic("charts", "plate-2"))))
        }
        api.replies.add(outcome(1, 0))
        show(manga = true)
        val chartsEdition = isToggleable() and hasText("plate-2") and hasText("图档馆 charts", substring = true)
        ui.onNode(chartsEdition).performScrollTo().performClick()
        late.complete(Unit)
        ui.waitUntil(5_000) { api.streamEnded.isCompleted }
        edition("plate-3").assertDoesNotExist()
        tap("选择去向")
        verifyLocations()
        tap("地图档案")
        tap("漫画收藏并追更")
        ui.onNodeWithText("地图档案").assertIsNotSelected()
        tap("确认加入")
        ui.onNodeWithText("新增 1，已存在 0，共 1 个版本", substring = true).assertExists()
        tap("批量收藏")
        edition("plate-3").assertExists()
        tap("全选当前版本")
        tap("清除全选")
        ui.onNodeWithText("选择去向").assertIsNotEnabled()
        tap("取消")
        val card = hasTestTag("manga_result_card") and hasText("图档馆 charts", substring = true)
        ui.onNodeWithTag("manga_search_results").performScrollToNode(card)
        ui.onNode(card).performClick()
        ui.runOnIdle {
            assertEquals(Dest.MangaDetail("charts", "plate-2"), opened)
            val request = api.batches.single()
            assertTrue(request.getBoolean("favorite"))
            assertFalse(request.has("id"))
            val item = request.getJSONArray("items").shelfObjects().single()
            assertEquals("manga", item.getString("kind"))
            assertEquals("charts", item.getString("source"))
            assertEquals("plate-2", item.getString("key"))
            assertFalse(item.getBoolean("local"))
            assertEquals("海港图志", item.getString("title"))
            assertEquals("林舟", item.getString("author"))
            assertEquals("测绘", item.getJSONArray("tags").getString(0))
            assertEquals(cover, item.getString("cover"))
        }
    }

    @Test fun mangaSelectsOnlyCurrentPageAndReloadsManualGroupsWithoutLosingVersions() {
        api.stream = { emit -> emit(event(JSONArray().put(comic("atlas", "page-one"))).put("has_more", true)) }
        api.nextPage = JSONObject().put("page", 2).put("results", JSONArray().put(comic("atlas", "east"))
            .put(comic("atlas", "west")).put(comic("atlas", "east")))
        api.failGroupReads = 1
        api.replies.add(outcome(1, 1))
        show(manga = true)
        edition("page-one").performClick()
        InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(KeyEvent.KEYCODE_BACK)
        ui.onNodeWithTag("manga_search_next").performScrollTo().performClick()
        tap("批量收藏")
        edition("page-one").assertDoesNotExist()
        tap("全选当前版本")
        edition("east").assertIsOn()
        edition("west").assertIsOn()
        tap("选择去向")
        ui.onNodeWithText("手动分组暂不可用").assertIsDisplayed()
        tap("重新读取分组")
        verifyLocations()
        tap("返回选版本")
        edition("west").assertIsOn()
        tap("选择去向")
        tap("漫画收藏并追更")
        tap("地图档案")
        tap("确认加入")
        ui.onNodeWithText("新增 1，已存在 1，共 2 个版本", substring = true).assertExists()
        ui.runOnIdle {
            val request = api.batches.single()
            assertEquals("maps", request.getString("id"))
            assertFalse(request.has("favorite"))
            assertEquals(listOf("east", "west"), request.getJSONArray("items").shelfObjects().map { it.getString("key") })
        }
    }
}
