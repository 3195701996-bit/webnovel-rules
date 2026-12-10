package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicReference

@RunWith(AndroidJUnit4::class)
class MangaReadingPriorityUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    private val context get() = ui.activity.applicationContext
    private val source = "estuary-survey"
    private val book = "船闸 + ledger"
    private val root = "/api/manga/$source/${Uri.encode(book)}"
    private val priority = "$root/download/reading-priority"
    private val title = "河口测绘交接簿"
    private fun label(n: Int) = "第 $n 话 · 水尺复核"
    private fun id(n: Int) = when (n) {
        60 -> "east-060 rev B"
        61 -> "交接+07"
        else -> "station-${1000 - n}-plate"
    }

    private data class Call(val method: String, val port: Int, val path: String, val body: String? = null)
    private val calls = CopyOnWriteArrayList<Call>()
    private val hints get() = calls.filter { it.path.substringBefore('?').endsWith("/reading-priority") }
    private var firstChapterOnDisk = false
    private lateinit var images: MangaPrefetchFixture
    private lateinit var gateway: EngineGateway
    private lateinit var loader: ImageLoader
    private lateinit var restorePrefs: () -> Unit
    private val release = CompletableDeferred<Unit>()
    private var manifest: suspend (String) -> HttpText? = { null }
    private var hintResponse: suspend (String) -> HttpText = { HttpText(200, """{"applied":false}""") }
    @Volatile private var corruptPages = emptySet<Int>()

    private fun chapterPath(n: Int) = "$root/chapter/${Uri.encode(id(n))}"
    private fun catalog(local: Boolean): String {
        val numbers = if (local) listOf(1, 60, 62) else (1..62).toList()
        val downloaded = when {
            local -> numbers.map(::id)
            firstChapterOnDisk -> listOf(id(1))
            else -> emptyList()
        }
        val chapters = JSONArray()
        for (n in numbers) chapters.put(JSONObject().put("id", id(n)).put("name", label(n)))
        return JSONObject().put("source", source).put("comic_id", book).put("title", title)
            .put("chapters", chapters).put("local_only", local)
            .put("downloaded", JSONArray(downloaded))
            .put("partial_downloaded", JSONArray(if (local) emptyList() else listOf(id(60)))).toString()
    }

    private fun pages(chapter: String, local: Boolean): String {
        val fullyLocal = local || (firstChapterOnDisk && chapter == id(1))
        val mixed = !fullyLocal && chapter == id(60)
        val rows = JSONArray()
        for (page in 0..3) {
            val onDisk = fullyLocal || (mixed && page == 0)
            rows.put(JSONObject().put("local", onDisk).put("lazy", !onDisk)
                .put("url", "$root/chapter/${Uri.encode(chapter)}/img/$page"))
        }
        return JSONObject().put("images", rows).put("count", rows.length())
            // The hybrid /urls response also sets local_only when some entries are lazy.
            .put("chapter_id", chapter).put("local_only", fullyLocal || mixed).toString()
    }

    @Before fun setUp() {
        check(context.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val prefs = context.getSharedPreferences("reader_prefs", Context.MODE_PRIVATE)
        val before = prefs.all
        val keys = listOf("manga_paged", "manga_wide_spreads", "manga_prefetch_pages")
        restorePrefs = {
            val edit = prefs.edit()
            for (key in keys) when (val previous = before[key]) {
                is Boolean -> edit.putBoolean(key, previous)
                is Int -> edit.putInt(key, previous)
                else -> edit.remove(key)
            }
            edit.apply()
        }
        prefs.edit().putBoolean("manga_paged", true).putBoolean("manga_wide_spreads", false)
            .putInt("manga_prefetch_pages", 2).apply()
        val assets = InstrumentationRegistry.getInstrumentation().context.assets
        val plates = listOf("soundings", "benchmark", "handover", "nightwatch").map { name ->
            // The existing loopback image fixture serves JPEGs.
            val plate = assets.open("favorite_auto_download/$name.png").use { BitmapFactory.decodeStream(it) }
            try {
                ByteArrayOutputStream().use { bytes ->
                    check(plate.compress(Bitmap.CompressFormat.JPEG, 95, bytes))
                    bytes.toByteArray()
                }
            } finally {
                plate.recycle()
            }
        }
        images = MangaPrefetchFixture { page ->
            if (page in corruptPages) byteArrayOf(0) else plates[page]
        }
        MangaReadCache.invalidate(source, book)
        loader = ImageLoader.Builder(context).networkObserverEnabled(false).diskCache(null).build()
        gateway = object : EngineGateway(context) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                calls += Call("GET", port, path)
                val uri = Uri.parse(path)
                val local = uri.getQueryParameter("catalog") == "local"
                val body = when (uri.encodedPath) {
                    root -> catalog(local)
                    "/api/manga/history" -> """{"history":[]}"""
                    "/api/manga/favorites" -> """{"favorites":[]}"""
                    "/api/manga/download/status" -> """{"status":"idle"}"""
                    "$root/personal-metadata" -> """{"revision":1,"title":"","description":"","cover":""}"""
                    else -> {
                        if (!path.startsWith("$root/chapter/") || uri.lastPathSegment != "urls") return HttpText(404, "{}")
                        val chapter = uri.pathSegments[uri.pathSegments.lastIndex - 1]
                        manifest(chapter)?.let { return it }
                        pages(chapter, local)
                    }
                }
                return HttpText(200, body)
            }

            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                calls += Call("POST", port, path, json)
                return when (path) {
                    priority -> hintResponse(JSONObject(json.orEmpty()).getString("chapter_id"))
                    "/api/manga/history" -> HttpText(200, """{"ok":true}""")
                    else -> HttpText(404, "{}")
                }
            }
        }
    }

    @After fun tearDown() {
        release.complete(Unit)
        if (::restorePrefs.isInitialized) restorePrefs()
        ui.activityRule.scenario.close()
        if (::loader.isInitialized) loader.shutdown()
        if (::gateway.isInitialized) gateway.close()
        if (::images.isInitialized) images.close()
        MangaReadCache.invalidate(source, book)
    }

    private fun mount(local: Boolean = false) {
        ui.setContent {
            MaterialTheme {
                var route by remember { mutableStateOf<Dest.Manga?>(null) }
                val reader = route
                if (reader == null) {
                    MangaDetailScreen(gateway, images.endpoint, source, book, loader, onBack = {},
                        onRead = { index, page, exact, note, chapter, name ->
                            route = Dest.Manga(source, book, index, page, exact, note, chapter, name,
                                localCatalog = local, requireChapterId = chapter.isNotBlank())
                        }, onSearchTag = {}, localCatalog = local)
                } else {
                    MangaReaderScreen(gateway, images.endpoint, source, book, reader.index, reader.page,
                        loader, onBack = { route = null }, startTrusted = reader.trusted, resumeNote = reader.note,
                        startChapterId = reader.startChapterId, startLabel = reader.startLabel,
                        localCatalog = reader.localCatalog, requireChapterId = reader.requireChapterId)
                }
            }
        }
        ui.waitUntil(10_000) { MangaReadCache.getUrls(source, book, id(1), local) != null }
    }

    private fun select(listTag: String, n: Int) {
        val list = ui.onNodeWithTag(listTag)
        list.performScrollToNode(hasText(label(n)))
        ui.onNode(hasText(label(n)) and hasAnyAncestor(hasTestTag(listTag))).performClick()
    }

    private fun showControls() {
        ui.waitUntil(10_000) { ui.onAllNodesWithTag("manga_pager").fetchSemanticsNodes().isNotEmpty() }
        if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) {
            ui.onNodeWithTag("manga_pager").performTouchInput { click(center) }
        }
    }

    private fun position(chapter: Int, page: Int = 1, slot: Int = chapter, total: Int = 62) {
        showControls()
        val progress = hasTestTag("reader_progress_label") and hasText("$slot / $total · $page/4页", substring = true)
        ui.waitUntil(8_000) { ui.onAllNodes(progress).fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithText("$title · ${label(chapter)}").assertExists()
        val plate = ui.onNodeWithContentDescription("第 $page 页")
        ui.waitUntil(8_000) { plate.isDisplayed() }
    }

    private fun turn(forward: Boolean) {
        ui.onNodeWithTag("manga_pager").performTouchInput {
            click(Offset(width * (if (forward) .85f else .15f), centerY))
        }
    }

    private fun checkHint(call: Call, n: Int) {
        assertEquals("POST", call.method)
        assertEquals(images.endpoint.port, call.port)
        assertEquals(priority, call.path)
        val json = JSONObject(requireNotNull(call.body))
        val expected = if (n == 62) mapOf("chapter_id" to id(n))
            else mapOf("chapter_id" to id(n), "next_id" to id(n + 1))
        assertTrue(json.getString("reader_position").matches(Regex("[a-f0-9]{32}/[1-9][0-9]*")))
        json.remove("reader_position")
        assertEquals(expected, json.keys().asSequence().associateWith { json.get(it) })
    }

    private fun expectHints(vararg chapters: Int) {
        if (chapters.isNotEmpty()) ui.waitUntil(8_000) { hints.size >= chapters.size }
        ui.mainClock.advanceTimeBy(1_000)
        ui.waitForIdle()
        val observed = hints
        assertEquals("Observed priority calls: $observed", chapters.size, observed.size)
        chapters.forEachIndexed { index, n -> checkHint(observed[index], n) }
        assertTrue("Unexpected download/write request: $calls", calls.none {
            // Opening More reads advisory matches using a POST with the work's identity.
            it.method == "POST" && it.path !in setOf(priority, "/api/manga/history", "/api/content-advisories/evaluate")
        })
    }

    @Test fun detailMetadataAndPrestageAreSilentUntilReaderJumpsToChapter60() {
        mount()
        val detail = ui.onNodeWithTag("manga_detail_list")
        detail.performScrollToNode(hasTestTag("manga_detail_more"))
        ui.onNodeWithTag("manga_detail_more").performClick()
        ui.onNodeWithText("编辑漫画资料").performScrollTo().performClick()
        ui.waitUntil(8_000) { images.requests.any { it.getQueryParameter("original") == "1" } }
        ui.onNodeWithTag("manga_metadata_title").assertExists()
        ui.onNodeWithText("取消").performClick()
        ui.waitUntil(5_000) { ui.onAllNodesWithTag("manga_metadata_title").fetchSemanticsNodes().isEmpty() }
        ui.onNodeWithContentDescription("返回").performClick()
        ui.onNodeWithTag("detail_pane_title").assertTextContains("漫画详情")
        expectHints()

        detail.performScrollToNode(hasTestTag("manga_read_primary"))
        ui.onNodeWithTag("manga_read_primary").performClick()
        position(1)
        expectHints(1)
        assertEquals("Reader should consume the prestaged manifest", 1,
            calls.count { it.path.substringBefore('?') == "${chapterPath(1)}/urls" })
        showControls()
        ui.onNodeWithText("目录").performClick()
        select("manga_toc", 60)
        position(60)
        ui.waitUntil(8_000) { images.requests.any { it.encodedPath == "${chapterPath(60)}/img/2" } }
        turn(true)
        position(60, 2)
        turn(true)
        position(60, 3)
        turn(false)
        position(60, 2)
        showControls()
        ui.onNodeWithText("目录").performClick()
        select("manga_toc", 60)
        position(60)
        expectHints(1, 60)
        showControls()
        ui.onNodeWithText("目录").performClick()
        select("manga_toc", 62)
        position(62)
        expectHints(1, 60, 62)
    }

    @Test fun fullCatalogWithAllPagesOnDiskIsSilentUntilMixedChapterOpens() {
        firstChapterOnDisk = true
        mount()
        select("manga_detail_list", 1)
        position(1)
        turn(true)
        position(1, 2)
        expectHints()
        showControls()
        ui.onNodeWithText("目录").performClick()
        select("manga_toc", 60)
        position(60)
        expectHints(60)
    }

    @Test fun localCatalogChapterChangesAndPageTurnsStaySilent() {
        mount(local = true)
        select("manga_detail_list", 60)
        position(60, slot = 2, total = 3)
        turn(true)
        position(60, 2, slot = 2, total = 3)
        showControls()
        ui.onNodeWithText("下一话").performClick()
        ui.onNodeWithText("跨话前确认").assertIsDisplayed()
        ui.onNodeWithText("继续阅读").performClick()
        position(62, slot = 3, total = 3)
        ui.waitUntil(8_000) { images.requests.any {
            it.encodedPath == "${chapterPath(62)}/img/0" && it.getQueryParameter("catalog") == "local"
        } }
        expectHints()
    }

    @Test fun failedManifestAndImageRetriesOnlyHintOnSuccessfulEntry() {
        var fail = true
        manifest = { if (it == id(60) && fail) HttpText(503, "survey offline") else null }
        mount()
        select("manga_detail_list", 60)
        ui.waitUntil(10_000) { ui.onAllNodesWithText("本话暂时取不到图片", substring = true).fetchSemanticsNodes().isNotEmpty() }
        expectHints()
        fail = false
        corruptPages = setOf(0, 1)
        ui.onNodeWithText("重试").performClick()
        ui.waitUntil(8_000) { ui.onAllNodesWithTag("manga_page_retry_0").fetchSemanticsNodes().isNotEmpty() }
        // The manifest is valid, but no visible page has decoded yet.
        expectHints()
        corruptPages = setOf(1)
        ui.onNodeWithTag("manga_page_retry_0").performClick()
        ui.waitUntil(8_000) { images.requests.any {
            it.encodedPath == "${chapterPath(60)}/img/0" && it.getQueryParameter("r") != null
        } }
        position(60)
        expectHints(60)

        turn(true)
        ui.waitUntil(8_000) { ui.onAllNodesWithTag("manga_page_retry_1").fetchSemanticsNodes().isNotEmpty() }
        corruptPages = emptySet()
        ui.onNodeWithTag("manga_page_retry_1").performClick()
        ui.waitUntil(8_000) { images.requests.any {
            it.encodedPath == "${chapterPath(60)}/img/1" && it.getQueryParameter("r") != null
        } }
        position(60, 2)
        expectHints(60)
    }

    @Test fun noTaskAndHintFailuresLeavePagesAndChapterControlsUsable() {
        hintResponse = { chapter -> when (chapter) {
            id(60) -> HttpText(503, "unavailable")
            id(61) -> throw IOException("replayed disconnect")
            id(62) -> HttpText(200, """{"applied":true}""")
            else -> HttpText(200, """{"applied":false}""")
        } }
        mount()
        ui.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("manga_read_primary"))
        ui.onNodeWithTag("manga_read_primary").performClick()
        position(1)
        expectHints(1)
        showControls()
        ui.onNodeWithText("目录").performClick()
        select("manga_toc", 60)
        for (chapter in 60..62) {
            position(chapter)
            expectHints(1, *(60..chapter).toList().toIntArray())
            turn(true)
            position(chapter, 2)
            if (chapter < 62) ui.onNodeWithText("下一话").performClick()
        }
    }

    @Test fun heldHintAllowsRapidChapterChangesAndConvergesOnFinalChapter() {
        val oldRequestFinished = CompletableDeferred<Unit>()
        val appliedChapter = AtomicReference<String>()
        hintResponse = { chapter ->
            try {
                if (chapter == id(60)) release.await()
                appliedChapter.set(chapter)
                HttpText(200, """{"applied":true}""")
            } finally {
                if (chapter == id(60)) oldRequestFinished.complete(Unit)
            }
        }
        mount()
        select("manga_detail_list", 60)
        ui.waitUntil(8_000) { hints.isNotEmpty() }
        position(60)
        ui.onNodeWithText("下一话").performClick()
        position(61)
        ui.onNodeWithText("下一话").performClick()
        position(62)
        turn(true)
        position(62, 2)
        release.complete(Unit)
        ui.waitUntil(8_000) { oldRequestFinished.isCompleted && appliedChapter.get() == id(62) }
        // The middle hint may already have gone out or may have been coalesced.
        if (hints.size == 2) expectHints(60, 62) else expectHints(60, 61, 62)
        position(62, 2)
    }

    @Test fun supersededManifestCannotPublishOrReplaceTheChapterOnScreen() {
        val started = CompletableDeferred<Unit>()
        val returned = CompletableDeferred<Unit>()
        manifest = { chapter ->
            if (chapter == id(61)) {
                started.complete(Unit)
                withContext(NonCancellable) { release.await() }
                returned.complete(Unit)
            }
            null
        }
        mount()
        select("manga_detail_list", 60)
        position(60)
        expectHints(60)
        showControls()
        ui.onNodeWithText("下一话").performClick()
        ui.waitUntil(8_000) { started.isCompleted }
        // The top-bar TOC remains usable while the step's manifest is outstanding.
        ui.onNodeWithText("目录").performClick()
        select("manga_toc", 62)
        position(62)
        expectHints(60, 62)
        release.complete(Unit)
        ui.waitUntil(8_000) { returned.isCompleted }
        turn(true)
        position(62, 2)
        expectHints(60, 62)
    }
}

@RunWith(AndroidJUnit4::class)
class MangaReadingPriorityEngineTest {
    @Test fun foregroundHintDoesNotStartAnIdleBook(): Unit = kotlinx.coroutines.runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        org.junit.Assume.assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        val engine = EngineGateway(ctx)
        try {
            val port = (engine.connect() as EngineState.Ready).endpoint.port
            val status = "/api/manga/download/status?source=survey&cid=levee-marker"
            val before = engine.httpText(port, status)
            assertTrue(before.ok)
            val result = engine.httpPost(port, "/api/manga/survey/levee-marker/download/reading-priority",
                MangaReadingPriority("survey", "levee-marker", "水尺 + 60", "水尺 + 61").json())
            assertEquals(result.body, 200, result.code)
            assertEquals(false, JSONObject(result.body).getBoolean("applied"))
            assertEquals(before.body, engine.httpText(port, status).body)
        } finally {
            engine.close()
        }
    }
}
