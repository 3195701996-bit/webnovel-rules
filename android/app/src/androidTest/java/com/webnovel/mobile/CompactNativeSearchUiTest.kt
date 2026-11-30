package com.webnovel.mobile

import android.graphics.Bitmap
import android.net.Uri
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.StateRestorationTester
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import kotlinx.coroutines.CompletableDeferred
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import java.io.File

/** Production screens hosted by the Compose test activity. All search, save and verify replies are local. */
@OptIn(ExperimentalTestApi::class)
class CompactNativeSearchUiTest {
    @get:Rule val rule = createComposeRule()
    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val ep = EngineEndpoint("search-fixture", 1, "")
    // The related-works button needs a client to render. No test opens it or connects a service.
    private val related by lazy { EngineGateway(context) }
    private val loader by lazy { ImageLoader.Builder(context).build() }
    private val fixture = SearchFixture()

    @After fun close() {
        related.close()
        loader.shutdown()
    }

    private class SearchFixture : MangaSearchGateway {
        val queries = mutableListOf<Uri>()
        val pages = mutableListOf<Uri>()
        val saved = mutableListOf<JSONObject>()
        val verified = mutableListOf<JSONArray>()
        var stream: suspend (Uri, (JSONObject) -> Unit) -> Int = { _, _ -> error("Unexpected search") }
        var fallback = HttpText(503, "{}")

        override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int,
                                         onEvent: (JSONObject) -> Unit): Int {
            val uri = Uri.parse(path)
            queries.add(uri)
            return stream(uri, onEvent)
        }

        override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText = when {
            path == "/api/sources" -> HttpText(200, """{"sources":[
                {"uid":"archive","bookSourceName":"古籍书库","supports_search":true}]}""")
            path == "/api/manga/sources" -> HttpText(200, """{"sources":[
                {"key":"atlas","name":"连环画馆","supports_order":true,"status":"supported","category_label":"已验证"},
                {"key":"slow","name":"画册馆","status":"supported"}]}""")
            path == "/api/manga/sources/verify/status" ->
                HttpText(200, """{"job_id":"fixture-job","status":"done"}""")
            path == "/api/manga/sources/verify/results" -> HttpText(200, """{"items":[
                {"job_id":"fixture-job","key":"slow","name":"画册馆","status":"partial"}]}""")
            path.startsWith("/api/search?") || path.startsWith("/api/manga/search?") -> {
                pages.add(Uri.parse(path))
                fallback
            }
            else -> error("Unexpected read: $path")
        }

        override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
            val body = JSONObject(requireNotNull(json))
            return when (path) {
                "/api/saved-searches" -> {
                    saved.add(body.getJSONObject("query"))
                    HttpText(200, "{}")
                }
                "/api/manga/sources/verify" -> {
                    verified.add(body.getJSONArray("keys"))
                    HttpText(200, """{"job_id":"fixture-job"}""")
                }
                else -> error("Unexpected write: $path")
            }
        }
    }

    private fun novels(count: Int) = JSONArray().apply {
        val editions = listOf("百回本", "七十回本", "一百二十回本")
        repeat(count) { i ->
            val sources = JSONArray()
            for ((key, name) in listOf("archive" to "古籍书库", "texts" to "校勘书库")) {
                sources.put(JSONObject().put("source_uid", key).put("source_name", name)
                    .put("book_url", "fixture://$key/$i").put("chapter_count", 100))
            }
            put(JSONObject().put("name", "水浒传 · ${editions.getOrNull(i) ?: "选读卷 ${i + 1}"}")
                .put("author", "施耐庵").put("intro", "宋江、林冲与梁山群像。").put("sources", sources))
        }
    }

    private fun comics(count: Int) = JSONArray().apply {
        val titles = listOf("山海图记", "山海行旅", "山海拾遗")
        repeat(count) { i ->
            put(JSONObject().put("title", titles.getOrNull(i) ?: "山海纪行 · 卷 ${i + 1}")
                .put("author", "林舟").put("tags", JSONArray().put("游记").put("山水"))
                .put("sources", JSONArray().put(JSONObject().put("id", "plate-$i")
                    .put("source", "atlas").put("source_name", "连环画馆"))))
        }
    }

    private fun finish(groups: JSONArray) = JSONObject().put("groups", groups).put("finished", true)
        .put("page", 1).put("done", 2).put("total", 2)

    // This small return destination exercises the same SaveableStateProvider contract as navigation.
    private fun mount(page: @Composable (back: () -> Unit) -> Unit): StateRestorationTester {
        val tester = StateRestorationTester(rule)
        tester.setContent {
            MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                val holder = rememberSaveableStateHolder()
                var visible by rememberSaveable { mutableStateOf(true) }
                if (visible) holder.SaveableStateProvider("search") { page { visible = false } }
                else Button(onClick = { visible = true }) { Text("重新进入搜索") }
            }
        }
        return tester
    }

    private fun novel(replay: JSONObject? = null) = mount { back ->
        NovelSearchScreen(related, ep, {}, back, replay, searchGateway = fixture)
    }

    private fun manga(open: (Dest) -> Unit = {}) = mount { back ->
        MangaSearchScreen(fixture, ep, loader, open, back)
    }

    private fun tag(value: String) = rule.onNodeWithTag(value)
    private fun tap(text: String) = rule.onNodeWithText(text).performScrollTo().performClick()

    private fun capture(prefix: String, firstTitle: String) {
        val list = tag("${prefix}_search_results")
        list.performScrollToIndex(0)
        tag("${prefix}_search_field").assertIsDisplayed()
        rule.onNodeWithText(firstTitle).assertIsDisplayed()
        val viewport = list.fetchSemanticsNode().boundsInRoot
        if (viewport.height > viewport.width) {
            val first = rule.onAllNodesWithTag("${prefix}_result_card").onFirst().fetchSemanticsNode().boundsInRoot
            assertTrue("首条结果应从竖屏上半部开始：$first / $viewport", first.top < viewport.center.y)
        }
        val bitmap = rule.onRoot().captureToImage().asAndroidBitmap()
        val file = File(context.cacheDir, "${prefix}-search-compact.png")
        file.outputStream().use { check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)) }
        check(file.length() > 0)
        println("SEARCH_COMPACT_SCREENSHOT ${file.absolutePath}")
    }

    private fun browseAndReturn(prefix: String) {
        val results = tag("${prefix}_search_results")
        repeat(3) { results.performTouchInput { swipeUp() } }
        assertTrue("field 仍在结果视口内", !tag("${prefix}_search_field").isDisplayed())
        assertTrue("back 仍在结果视口内", !tag("${prefix}_search_back").isDisplayed())
        assertTrue("filters 仍在结果视口内", !tag("${prefix}_search_filters").isDisplayed())
        results.performScrollToIndex(0)
        tag("${prefix}_search_back").assertIsDisplayed().performClick()
        rule.onNodeWithText("重新进入搜索").performClick()
        tag("${prefix}_search_results").assertIsDisplayed()
    }

    @Test fun novelCompactResultsScrollAndRestore() {
        fixture.stream = { _, emit -> emit(finish(novels(30))); 200 }
        val restore = novel()
        tap("筛选与排序")
        tap("相关性")
        rule.onNodeWithText("最近更新").performClick()
        tap("全部类型")
        rule.onNodeWithText("书名").performClick()
        tag("novel_search_field").performTextInput("水浒")
        tag("novel_search_field").performImeAction()
        rule.onNodeWithText("筛选与排序").assertIsDisplayed()
        val expand = hasText("其他 1 个来源") and hasAnyAncestor(hasTestTag("novel_result_card"))
        rule.onAllNodes(expand).onFirst().performClick()
        rule.onNodeWithText("校勘书库").performScrollTo().assertIsDisplayed()
        tap("收起其他来源")
        capture("novel", "水浒传 · 百回本")
        tap("保存搜索")
        browseAndReturn("novel")
        tag("novel_search_field").performTextReplacement("未提交草稿")
        restore.emulateSavedInstanceStateRestore()
        tag("novel_search_field").assertTextContains("未提交草稿")
        rule.onNodeWithText("水浒传 · 百回本").assertIsDisplayed()
        rule.runOnIdle {
            val query = fixture.queries.single()
            assertEquals("水浒", query.getQueryParameter("q"))
            assertEquals("update", query.getQueryParameter("sort"))
            assertEquals("name", query.getQueryParameter("type"))
            assertEquals("name", fixture.saved.single().getString("type"))
            assertEquals("update", fixture.saved.single().getString("sort"))
        }
    }

    @Test fun mangaCompactResultsScrollAndRestore() {
        fixture.stream = { _, emit -> emit(finish(comics(40))); 200 }
        var opened: Dest? = null
        val restore = manga { opened = it }
        tag("manga_search_filters").performClick()
        tag("manga_src_atlas").performScrollTo().performClick()
        tag("manga_order_mr").performScrollTo().performClick()
        tag("manga_search_field").performTextInput("山海")
        tag("manga_search_btn").performClick()
        tag("manga_order_mr").assertDoesNotExist()
        capture("manga", "山海图记")
        rule.onNodeWithText("山海图记").performClick()
        tap("保存搜索")
        browseAndReturn("manga")
        restore.emulateSavedInstanceStateRestore()
        tag("manga_search_field").assertTextContains("山海")
        tag("manga_search_filters").performClick()
        tag("manga_src_atlas").assertIsSelected()
        tag("manga_order_mr").assertIsSelected()
        rule.runOnIdle {
            assertEquals(Dest.MangaDetail("atlas", "plate-0"), opened)
            assertEquals("atlas", fixture.queries.single().getQueryParameter("source"))
            assertEquals("mr", fixture.saved.single().getString("order"))
        }
    }

    @Test fun mangaPartialResultsOfferTargetedSelfCheckAndOriginalQueryRetry() {
        val release = CompletableDeferred<Unit>()
        fixture.stream = { _, emit ->
            emit(JSONObject().put("groups", comics(1)).put("done", 1).put("total", 2))
            release.await()
            emit(finish(JSONArray()).put("errors", JSONObject().put("slow", "等待来源超时")))
            200
        }
        manga()
        tag("manga_search_field").performTextInput("山海")
        tag("manga_search_field").performImeAction()
        tag("manga_search_progress").assertTextContains("已返回 1/2", substring = true)
        rule.onNodeWithText("山海图记").assertIsDisplayed()
        release.complete(Unit)
        rule.waitUntil(5_000) { rule.onAllNodesWithTag("manga_search_selfcheck").fetchSemanticsNodes().isNotEmpty() }
        tag("manga_search_details").performClick()
        rule.onNodeWithText("slow：等待来源超时").assertIsDisplayed()
        rule.onNodeWithText("关闭").performClick()
        tag("manga_search_selfcheck").performClick()
        tag("manga_search_selfcheck_result").assertTextContains("画册馆", substring = true)
        tag("manga_search_field").performTextReplacement("草稿")
        fixture.stream = { _, emit -> emit(finish(comics(1))); 200 }
        tag("manga_search_retry").performScrollTo().performClick()
        tag("manga_search_errors").assertDoesNotExist()
        rule.runOnIdle {
            assertEquals(listOf("山海", "山海"), fixture.queries.map { it.getQueryParameter("q") })
            assertEquals("""["slow"]""", fixture.verified.single().toString())
        }
    }

    @Test fun novelSavedQueryDistinguishesOfflineEmptyAndPartial() {
        fixture.stream = { _, emit -> emit(finish(JSONArray()).put("network_down", true)); 200 }
        val replay = JSONObject().put("q", "水浒").put("source", "archive").put("type", "name").put("sort", "word")
        novel(replay)
        tag("novel_search_offline").assertIsDisplayed()
        rule.onNodeWithText("没有结果").assertDoesNotExist()
        fixture.stream = { _, emit -> emit(finish(JSONArray())); 200 }
        tag("novel_search_retry").performClick()
        rule.onNodeWithText("没有结果").assertIsDisplayed()
        tag("novel_search_offline").assertDoesNotExist()
        fixture.stream = { _, emit -> emit(finish(novels(1)).put("partial", true)
            .put("errors", JSONObject().put("古籍书库", "超时"))); 200 }
        tag("novel_search_retry").performClick()
        tag("novel_search_errors").assertIsDisplayed()
        rule.onNodeWithText("水浒传 · 百回本").assertIsDisplayed()
        tag("novel_search_details").performClick()
        rule.onNodeWithText("古籍书库：超时").assertIsDisplayed()
        rule.runOnIdle {
            assertEquals(3, fixture.queries.size)
            assertTrue(fixture.queries.all { it.getQueryParameter("sort") == "word" &&
                it.getQueryParameter("source") == "archive" && it.getQueryParameter("type") == "name" })
        }
    }

    @Test fun mangaPageRetryKeepsSubmittedTermAndSource() {
        fixture.stream = { _, emit -> emit(finish(comics(1)).put("has_more", true)); 200 }
        manga()
        tag("manga_search_filters").performClick()
        tag("manga_src_atlas").performScrollTo().performClick()
        tag("manga_search_field").performTextInput("山海")
        tag("manga_search_btn").performClick()
        tag("manga_search_field").performTextReplacement("草稿")
        tag("manga_search_next").performScrollTo().performClick()
        rule.onNodeWithText("搜索失败", substring = true).assertExists()
        rule.onNodeWithText("山海图记").assertExists()
        fixture.fallback = HttpText(200, """{"page":2,"results":[
            {"title":"山海续篇","source":"atlas","source_name":"连环画馆","id":"next"}]}""")
        tag("manga_search_retry").performScrollTo().performClick()
        tag("manga_search_summary").assertTextContains("第 2 页 · 1 部", substring = true)
        rule.onNodeWithText("山海续篇").assertExists()
        tag("manga_search_filters").performScrollTo().performClick()
        tag("manga_src_all").performScrollTo().performClick()
        tag("manga_search_results").assertDoesNotExist()
        tag("manga_search_field").assertTextContains("草稿")
        rule.runOnIdle {
            assertEquals(2, fixture.pages.size)
            assertEquals(fixture.pages.first(), fixture.pages.last())
            assertEquals("山海", fixture.pages.last().getQueryParameter("q"))
            assertEquals("2", fixture.pages.last().getQueryParameter("page"))
            assertEquals("atlas", fixture.pages.last().getQueryParameter("source"))
        }
    }

    @Test fun mangaInterruptedRequestCanRetryAfterStateRestore() {
        val pending = CompletableDeferred<Unit>()
        fixture.stream = { _, emit ->
            emit(JSONObject().put("groups", comics(1)).put("done", 1).put("total", 2))
            pending.await()
            200
        }
        val restore = manga()
        tag("manga_search_field").performTextInput("山海")
        tag("manga_search_btn").performClick()
        tag("manga_search_progress").assertIsDisplayed()
        restore.emulateSavedInstanceStateRestore()
        rule.onNodeWithText("搜索已中断").assertIsDisplayed()
        rule.onNodeWithText("山海图记").assertIsDisplayed()
        fixture.stream = { _, _ -> 503 }
        tag("manga_search_retry").performClick()
        rule.onNodeWithText("搜索失败", substring = true).assertIsDisplayed()
        tag("manga_search_retry").assertIsEnabled()
    }
}
