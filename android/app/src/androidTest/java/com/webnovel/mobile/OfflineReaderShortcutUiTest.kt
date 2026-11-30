package com.webnovel.mobile

import android.content.ContextWrapper
import android.graphics.Color
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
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
import kotlin.math.abs

@OptIn(ExperimentalTestApi::class)
class OfflineReaderShortcutUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val id = UUID.randomUUID().toString()
    private lateinit var files: File
    private lateinit var gateway: EngineGateway
    private val root get() = File(files, "runtime")
    private val progress get() = File(root, "book_progress.json")
    private val history get() = File(root, "manga/_history.json")
    private val title = "东岸水准网复测图册"
    private val key = "survey-$id-v2"
    private val duplicate = "水准点复核"
    private var request by mutableStateOf<ReaderShortcutRequest?>(null)

    @Before fun setup() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        files = File(ui.activity.cacheDir, "shortcut-$id")
        check(File(root, "manga").mkdirs())
        gateway = object : EngineGateway(ui.activity.applicationContext) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText =
                error("断引擎续读不应发出 GET $path")
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText =
                error("断引擎续读不应发出 POST $path")
        }
    }

    @After fun cleanup() {
        ui.activityRule.scenario.close()
        if (::gateway.isInitialized) gateway.close()
        if (::files.isInitialized) files.deleteRecursively()
        MangaReadCache.invalidate("copymanga_web", id)
    }

    private fun tapRecent() {
        ui.runOnUiThread { request = requireNotNull(ReaderShortcutRequest.from("com.webnovel.mobile.shortcut.RECENT")) }
    }

    private fun host() {
        val context = object : ContextWrapper(ui.activity) { override fun getFilesDir() = files }
        tapRecent()
        ui.setContent {
            CompositionLocalProvider(LocalContext provides context) {
                MaterialTheme {
                    AppShell(gateway, EngineState.Failed("启动失败", "本地离线测试"), "", {}, request) { request = null }
                }
            }
        }
    }

    private fun waitFor(matcher: SemanticsMatcher) {
        ui.waitUntil(15_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }

    private fun book() {
        val dir = File(root, "books/$key")
        check(dir.mkdirs())
        val rows = JSONArray()
        for (sheet in listOf("新版插页", "原测线")) {
            val url = "local://survey/$key/$sheet"
            rows.put(JSONObject().put("name", duplicate).put("url", url))
            val body = (1..100).joinToString("\n") { "$sheet · 第 $it 组平差记录" }
            File(dir, OfflineStore.cacheKeyOf(url) + ".cache").writeText("$duplicate\n\n$body")
        }
        File(dir, "_state.json").writeText(JSONObject().put("book", JSONObject().put("name", title))
            .put("chapters", rows).toString())
        progress.writeText(JSONObject().put(key, JSONObject().put("idx", 1).put("pct", 50).put("ts", 10)
            .put("chapter_url", "local://survey/$key/原测线").put("name", duplicate)).toString())
    }

    @Test fun failedEngineResumesTrueNovelAndMangaCursorsAndLeavesDiskRecordsUntouched() {
        book()
        val originalBook = progress.readText()
        val dir = File(root, "manga/downloads/copymanga/$id")
        val rows = JSONArray()
        val wanted = Color.rgb(24, 133, 99)
        for (chapter in listOf("edition1-west", "edition2-east")) {
            val chapterDir = File(dir, chapter)
            check(chapterDir.mkdirs())
            rows.put(JSONObject().put("id", chapter).put("name", duplicate).put("download_page_count", 4))
            for (page in 1..4) {
                val rgb = if (chapter == "edition2-east" && page == 3) wanted else Color.rgb(156, 89, 58)
                drawShortcutSurveyPlate(File(chapterDir, "000${page - 1}.jpg"), rgb, "$chapter / $page")
            }
        }
        File(dir, "_info.json").writeText(JSONObject().put("title", title).put("chapters", rows).toString())
        val row = JSONObject().put("ts", 5).put("idx", 0).put("chapter_id", "edition2-east")
            .put("chapter_label", duplicate).put("pos", "$duplicate P3")
        fun writeHistory() = history.writeText(JSONObject().put("copymanga_web:$id", row).toString())
        writeHistory()
        host()
        val paragraph = hasText("原测线 · 第 51 组平差记录") and hasAnyAncestor(hasTestTag("offline_novel_body"))
        waitFor(paragraph)
        ui.onNode(paragraph).assertIsDisplayed()
        assertEquals(originalBook, progress.readText())

        row.put("ts", 20)
        writeHistory()
        val originalComic = history.readText()
        tapRecent()
        val page = hasContentDescription("0002.jpg") and hasAnyAncestor(hasTestTag("offline_manga_pages"))
        waitFor(page)
        ui.waitUntil(15_000) {
            val image = ui.onNode(page).captureToImage().toPixelMap()
            val rgb = image[image.width / 2, image.height / 2].toArgb()
            listOf(0, 8, 16).all { abs(((rgb ushr it) and 255) - ((wanted ushr it) and 255)) <= 5 }
        }
        assertEquals(originalComic, history.readText())
        // Old index 0 collides with the other edition, and the label has two owners.
        row.remove("chapter_id")
        writeHistory()
        tapRecent()
        waitFor(hasText("本机无法确认上次阅读的章节或页图，可返回离线书架选择。"))
        ui.onNodeWithTag("offline_manga_pages").assertDoesNotExist()
        ui.onNodeWithText("返回书架").performClick()
        waitFor(hasTestTag("nav_download"))
    }

    @Test fun emptyHistoryAndLegacyNovelOrdinalCannotOpenAnUnrelatedCache() {
        val empty = runBlocking {
            resolveRecentShortcut(root) { path -> error("空历史不应读取引擎 $path") }
        }
        assertEquals(ShortcutResult.Unavailable("还没有阅读记录"), empty)
        host()
        waitFor(hasText("还没有阅读记录"))
        ui.onNodeWithText("返回书架").performClick()
        waitFor(hasTestTag("nav_download"))
        book()
        val record = JSONObject().put("idx", 1).put("pct", 73).put("ts", 10)
        progress.writeText(JSONObject().put(key, record).toString())
        tapRecent()
        waitFor(hasText("本机无法确认上次阅读的章节或页图，可返回离线书架选择。"))
        ui.onNodeWithTag("offline_novel_body").assertDoesNotExist()
        val result = runBlocking {
            resolveRecentShortcut(root) { path -> error("旧序号不应被投影为新章节 $path") }
        }
        assertEquals(Dest.Detail(key), (result as ShortcutResult.Unavailable).catalog)
        assertEquals(record.toString(), JSONObject(progress.readText()).getJSONObject(key).toString())
    }

    @Test fun onlineOnlyChapterCanMoveAcrossCatalogVersionsWithoutAdoptingLocalNamesake() {
        book() // Older, readable novel with ts=10.
        val source = "copymanga_web"
        val path = mangaPath(source, id)
        val localId = "edition-1"
        val onlineId = "edition-2"
        val cursor = JSONObject().put("ts", 20).put("idx", 0).put("transport_source", source)
            .put("chapter_id", localId).put("chapter_label", duplicate).put("pos", "$duplicate P7")
        val requests = mutableListOf<String>()
        fun catalog(local: Boolean): HttpText {
            val ids = if (local) listOf(localId) else listOf(localId, onlineId)
            val catalog = JSONObject().put("source", source).put("comic_id", id).put("local_only", local)
                .put("chapters", JSONArray(ids.map { JSONObject().put("id", it).put("name", duplicate) }))
                .put("downloaded", JSONArray().put(localId))
                .put("resume", JSONObject().put("record_id", localId).put("page", 1))
            return HttpText(200, catalog.toString())
        }
        fun resolve() = runBlocking {
            history.writeText(JSONObject().put("copymanga:$id", cursor).toString())
            requests.clear()
            resolveRecentShortcut(root) { route ->
                requests.add(route)
                when (route) {
                    "$path?catalog=local" -> catalog(true)
                    path -> catalog(false)
                    else -> error(route)
                }
            }
        }
        val local = (resolve() as ShortcutResult.Open).dest as Dest.Manga
        assertEquals(listOf("$path?catalog=local"), requests)
        assertEquals(localId, local.startChapterId)
        assertEquals(7, local.page)
        assertTrue(local.localCatalog)

        cursor.put("chapter_id", onlineId)
        val dest = (resolve() as ShortcutResult.Open).dest as Dest.Manga
        assertEquals(listOf("$path?catalog=local", path), requests)
        assertEquals(onlineId, dest.startChapterId)
        assertEquals(7, dest.page)
        assertTrue(dest.requireChapterId)
        assertFalse(dest.localCatalog)
        cursor.remove("chapter_id")
        assertEquals(Dest.MangaDetail(source, id), (resolve() as ShortcutResult.Unavailable).catalog)
    }
}
