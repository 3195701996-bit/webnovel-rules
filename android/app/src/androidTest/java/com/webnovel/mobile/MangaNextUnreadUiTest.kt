package com.webnovel.mobile

import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class MangaNextUnreadUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    @Test fun removedSelectionDoesNotOpenTheReplacementAtItsOldIndex() {
        assertEquals("仅限模拟器", "1", Shell.run("getprop ro.kernel.qemu").trim())
        val ctx = rule.activity.applicationContext
        val comic = SelfTestComic(resumeAtChapter = 2)
        val gateway = EngineGateway(ctx)
        val loader = coil.ImageLoader.Builder(ctx).build()
        try {
            val endpoint = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            comic.create()
            val history = File(ctx.filesDir, "runtime/manga/_history.json")
            val key = "${comic.sourceKey}:${comic.comicIdValue}"
            val before = JSONObject(history.readText()).getJSONObject(key).toString()
            rule.activityRule.scenario.onActivity { activity -> activity.setContent {
                MaterialTheme {
                    MangaReaderScreen(gateway, endpoint, comic.sourceKey, comic.comicIdValue, 0, 1, loader, {},
                        startChapterId = "removed-edition", startLabel = SelfTestComic.CH1_NAME,
                        localCatalog = true, requireChapterId = true)
                }
            } }
            val message = "目录已变化，找不到所选章节。请返回并刷新目录。"
            rule.waitUntil(30_000) { rule.onAllNodesWithText(message).fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithText(message).assertIsDisplayed()
            rule.onNodeWithTag("manga_pages").assertDoesNotExist()
            assertEquals(before, JSONObject(history.readText()).getJSONObject(key).toString())
        } finally {
            rule.activityRule.scenario.close()
            loader.shutdown()
            gateway.close()
            if (comic.exists()) comic.cleanup()
        }
    }

    @Test fun fillsGapsWithinLocalCatalogAndKeepsExplicitChapterChoices() {
        val emulator = ProcessBuilder("getprop", "ro.kernel.qemu").start()
            .inputStream.bufferedReader().use { it.readText().trim() }
        assertEquals("仅限模拟器", "1", emulator)
        val ctx = rule.activity.applicationContext
        val prefs = ReaderPrefs.load(ctx)
        val gateway = EngineGateway(ctx)
        val comic = SelfTestComic(chapterCount = 32)
        val key = "${comic.sourceKey}:${comic.comicIdValue}"
        val historyFile = File(ctx.filesDir, "runtime/manga/_history.json")
        val seeded = (1..13) + (19..30)
        fun record() = JSONObject(historyFile.readText()).getJSONObject(key)
        fun hasTag(tag: String) = rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty()
        fun atChapter(number: Int) {
            try {
                rule.waitUntil(30_000) {
                    hasTag("manga_pages") && runCatching {
                        record().getString("chapter_id") == "ch-$number"
                    }.getOrDefault(false)
                }
            } catch (timeout: ComposeTimeoutException) {
                throw AssertionError("未到达第 $number 话\n${rule.onRoot().printToString()}", timeout)
            }
            if (!hasTag("reader_progress_label")) rule.tapReaderCenterAndShowControls()
            rule.onNodeWithTag("reader_progress_label").assertTextContains("$number / 31", substring = true)
        }
        fun selectFromToc(number: Int) {
            if (rule.onAllNodesWithTag("manga_reader_tools_panel").fetchSemanticsNodes().isNotEmpty()) {
                rule.onNodeWithText("完成").performClick()
            }
            rule.onNodeWithText("目录").performClick()
            val entry = "manga_toc_entry:ch-$number"
            rule.onNodeWithTag("manga_toc", useUnmergedTree = true).performScrollToNode(hasTestTag(entry))
            rule.onNodeWithTag(entry, useUnmergedTree = true).performClick()
            atChapter(number)
        }
        try {
            val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            comic.create()
            // Chapter 32 remains in the complete catalog, but has no local page.
            val downloads = File(ctx.filesDir, "runtime/manga/downloads/${comic.sourceKey}/${comic.comicIdValue}")
            assertTrue(File(downloads, "ch-32/0000.jpg").delete())
            // The next unread chapter is partial: its first readable original page is P3.
            assertTrue(File(downloads, "ch-31/0000.jpg").renameTo(File(downloads, "ch-31/0002.jpg")))
            runBlocking {
                for (number in seeded + 12) {
                    val label = "第 $number 话"
                    val body = JSONObject().put("source", comic.sourceKey).put("comic_id", comic.comicIdValue)
                        .put("title", SelfTestComic.TITLE).put("idx", number - 1)
                        .put("chapter_id", "ch-$number").put("chapter_label", label).put("pos", "$label P1")
                    val saved = gateway.httpPost(ep.port, "/api/manga/history", body.toString())
                    assertTrue(saved.ok && JSONObject(saved.body).getBoolean("ok"))
                }
            }
            ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = false))
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            rule.waitUntil(30_000) { hasTag("manga_cached:$key") }
            rule.onNodeWithTag("manga_cached:$key").performClick()
            val resume = "继续阅读 第 12 话"
            rule.waitUntil(30_000) { rule.onAllNodesWithText(resume).fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithText(resume).performClick()
            atChapter(12)
            rule.openMangaReaderTools()
            val unread = rule.onNodeWithTag("manga_next_unread")
            rule.waitUntil(15_000) {
                rule.onAllNodes(hasTestTag("manga_next_unread") and isEnabled()).fetchSemanticsNodes().isNotEmpty()
            }
            unread.performClick()
            atChapter(14)
            selectFromToc(18)
            rule.onNode(hasText("下一话") and !hasAnyAncestor(hasTestTag("manga_pages"))).performClick()
            atChapter(19)
            rule.onNodeWithText("上一话").performClick()
            atChapter(18)

            rule.onNodeWithTag("manga_pages").performScrollToNode(hasTestTag("manga_tail_next_unread"))
            rule.onNodeWithTag("manga_tail_next_unread").performClick()
            atChapter(31)
            assertEquals("第 31 话 P3", record().getString("pos"))
            rule.openMangaReaderTools()
            unread.assertIsNotEnabled().assertTextContains("后续无未读")
            selectFromToc(18)
            rule.openMangaReaderTools()
            unread.assertIsNotEnabled().assertTextContains("后续无未读")
            selectFromToc(14)
            rule.openMangaReaderTools()
            unread.performClick()
            atChapter(15)

            val ids = record().getJSONArray("read_chapter_ids")
            assertEquals((seeded + listOf(14, 18, 31, 15)).map { "ch-$it" }.toSet(),
                (0 until ids.length()).map { ids.getString(it) }.toSet())
        } finally {
            rule.activityRule.scenario.close()
            gateway.close()
            ReaderPrefs.save(ctx, prefs)
            if (comic.exists()) comic.cleanup()
        }
    }
}
