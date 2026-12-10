package com.webnovel.mobile

import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.io.File

/** Run "save" and "restore" in separate instrumentation processes with a force-stop between them. */
class OfflineMangaReadHandoffTest {
    @get:Rule val ui = createEmptyComposeRule()
    @Test fun retainsGapsAndResumePageAcrossEngineRestart() {
        val args = InstrumentationRegistry.getArguments()
        val phase = args.getString("offlineReadPhase")
        assumeTrue(phase in listOf("save", "restore"))
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        require(ctx.packageName == "com.webnovel.mobile.inboxqa")
        val root = OfflineStore.runtimeDir(ctx)
        val book = requireNotNull(args.getString("offlineReadBook"))
        require(book.matches(Regex("offline-read-[0-9]+")))
        val title = "离线跳读 ${book.substringAfterLast('-')}"
        val read = (1..13).toList() + (19..30).toList()
        if (phase == "save") {
            val dir = File(root, "manga/downloads/copymanga/$book")
            check(dir.mkdirs())
            val catalog = JSONArray()
            val jpg = SelfTestComic.makeJpeg(1)
            for (n in 1..31) {
                catalog.put(JSONObject().put("id", "ch$n").put("name", "第${n}话"))
                val media = File(dir, "ch$n").apply { mkdirs() }
                File(media, "0000.jpg").writeBytes(jpg)
                if (n == 12) File(media, "0001.jpg").writeBytes(jpg)
            }
            val info = JSONObject().put("title", title).put("chapters", catalog)
            File(dir, "_info.json").writeText(info.toString())
            val cache = File(root, "manga/_cache/copymanga/$book").apply { mkdirs() }
            File(cache, "_info_full.json").writeText(JSONObject().put("data", info).toString())
            for (n in read + 12) {
                val page = if (n == 12) 2 else 1
                val row = JSONObject().put("chapter_id", "ch$n").put("chapter_label", "第${n}话")
                    .put("pos", "第${n}话 P$page")
                OfflineMangaReads.record(root, "copymanga_web", book, n - 1, row)
            }
            return
        }
        val catalog = OfflineStore.mangaFileCatalog(root, "copymanga", book)
        val expected = read.map { "ch$it" }.toSet()
        fun checkDisk() {
            val history = OfflineStore.mangaFileHistory(root, "copymanga", book, catalog)
            assertEquals(expected, history.readIds)
            assertEquals("ch12", history.position?.id)
            assertEquals(2, history.position?.page)
        }
        assertTrue(OfflineMangaReads.pending(root, "copymanga", book).isNotEmpty())
        checkDisk()
        Shell.run("am start -W -n com.webnovel.mobile.inboxqa/com.webnovel.mobile.MainActivity")
        val gateway = EngineGateway(ctx)
        try {
            runBlocking {
                val ep = (gateway.connect() as EngineState.Ready).endpoint
                val item = JSONObject().put("source", "copymanga").put("comic_id", book).put("title", title)
                assertTrue(gateway.httpPost(ep.port, "/api/manga/favorites", item.toString()).parsed().getBoolean("ok"))
                val rows = gateway.httpText(ep.port, "/api/manga/favorites").parsed().getJSONArray("favorites")
                val found = (0 until rows.length()).map(rows::getJSONObject).single { it.optString("comic_id") == book }
                assertEquals(6, found.getInt("unread_count"))
                assertEquals("ch14", found.getString("first_unread_id"))
                val saved = gateway.httpText(ep.port, "/api/manga/history?source=copymanga&comic_id=$book")
                    .parsed().getJSONArray("history").getJSONObject(0)
                assertEquals("第12话 P2", saved.getString("pos"))
            }
            assertTrue(OfflineMangaReads.pending(root, "copymanga", book).isEmpty())
            checkDisk()
            ui.openCachedShelf()
            ui.onNodeWithText("收藏").performClick()
            val grid = SemanticsMatcher.keyIsDefined(SemanticsProperties.VerticalScrollAxisRange) and
                hasAnyDescendant(hasTestTag("favorite_filter_unread"))
            ui.waitUntil(15_000) { ui.onAllNodes(grid).fetchSemanticsNodes().isNotEmpty() }
            val badge = hasText(title) and hasText("未读 6")
            ui.onNode(grid).performScrollToNode(badge)
            ui.onNode(badge).assertIsDisplayed()
        } finally { gateway.close() }
    }
}
