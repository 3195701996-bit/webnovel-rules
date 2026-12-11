package com.webnovel.mobile

import android.net.Uri
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class ReadingStatusUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    private fun visible(text: String) {
        rule.waitUntil(30_000) { rule.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty() }
    }

    private fun click(text: String) {
        visible(text)
        rule.onAllNodesWithText(text).onLast().performClick()
    }

    @Test fun pausedMangaOpensDownloadedChapterAndKeepsItsState() {
        val ctx = rule.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val comic = SelfTestComic(resumeAtChapter = 2)
        val file = File(ctx.filesDir, "runtime/reading_status.json")
        val previous = file.takeIf { it.exists() }?.readBytes()
        try {
            comic.create()
            val root = File(ctx.filesDir, "runtime/manga")
            val image = File(root, "downloads/${comic.sourceKey}/${comic.comicIdValue}/ch-1/0000.jpg")
            val original = image.readBytes()
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            val tag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
            rule.waitUntil(30_000) { rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithTag(tag).performClick()
            rule.openMangaDetailTools()
            click("阅读状态"); click("暂停"); visible("当前状态 · 暂停")
            click("← 返回")
            rule.onNodeWithTag("detail_pane_title").assertTextContains("更多操作")
            pressDetailBack()
            rule.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("detail_chapter:${SelfTestComic.CH1_ID}"))
            rule.onNodeWithTag("detail_chapter:${SelfTestComic.CH1_ID}").assertTextContains(SelfTestComic.CH1_NAME, substring = true).performClick()
            rule.waitUntil(30_000) {
                (rule.onAllNodesWithTag("manga_pages").fetchSemanticsNodes().isNotEmpty() ||
                    rule.onAllNodesWithTag("manga_pager").fetchSemanticsNodes().isNotEmpty())
            }
            rule.runOnUiThread { rule.activity.onBackPressedDispatcher.onBackPressed() }
            val history = File(root, "_history.json")
            rule.waitUntil(30_000) {
                val row = JSONObject(history.readText()).getJSONObject("${comic.sourceKey}:${comic.comicIdValue}")
                row.optString("chapter_id") == SelfTestComic.CH1_ID &&
                    row.getJSONArray("read_chapter_ids").length() == 2
            }
            val gateway = EngineGateway(ctx)
            assertTrue(runBlocking { gateway.connect() } is EngineState.Ready)
            val port = requireNotNull(gateway.currentEndpoint()).port
            val response = runBlocking { gateway.httpText(port, "/api/reading-status?status=paused") }
            assertTrue(response.body, response.ok)
            val results = JSONObject(response.body).getJSONArray("entries")
            val row = (0 until results.length()).map(results::getJSONObject).single { it.optString("key") == comic.comicIdValue }
            assertTrue(row.getBoolean("local"))
            assertArrayEquals(original, image.readBytes())
        } finally {
            comic.cleanup()
            if (previous == null) file.delete() else file.writeBytes(previous)
        }
    }

    @Test fun pauseAndResumeWithSavedChapter() {
        val ctx = rule.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val book = SelfTestBook("qa_reading_status", "暂停与续读验收")
        val file = File(ctx.filesDir, "runtime/reading_status.json")
        val previous = file.takeIf { it.exists() }?.readBytes()
        try {
            book.create()
            val gateway = EngineGateway(ctx)
            assertTrue(runBlocking { gateway.connect() } is EngineState.Ready)
            val port = requireNotNull(gateway.currentEndpoint()).port
            val position = "/api/books/${book.bookKey}/progress"
            assertTrue(runBlocking { gateway.httpPost(port, position, JSONObject().put("idx",1).put("pct",38).toString()) }.ok)
            val original = runBlocking { gateway.httpText(port, position).body }
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            rule.rootShelfAction("open_reading_status").performClick()
            rule.onNode(hasSetTextAction()).performTextReplacement(book.title)
            click(book.title)
            rule.novelTool(hasText("阅读状态")).performClick()
            visible("当前状态 · 在读")
            click("暂停"); visible("当前状态 · 暂停")
            rule.activityRule.scenario.recreate()
            visible("当前状态 · 暂停")
            click("← 返回")
            rule.closeNovelTools()
            rule.runOnUiThread { rule.activity.onBackPressedDispatcher.onBackPressed() }
            visible("没有符合条件的作品")
            click("暂停")
            visible(book.title); click("更改状态")
            click("弃读"); visible("当前状态 · 弃读"); click("← 返回")
            visible("没有符合条件的作品")
            click("弃读"); click("更改状态")
            click("在读"); visible("当前状态 · 在读"); click("← 返回")
            click("在读"); visible(book.title)
            assertEquals(original, runBlocking { gateway.httpText(port,position).body })
            assertTrue(book.exists())
            val archive = File.createTempFile("reading-status", ".zip", ctx.cacheDir)
            try {
                val expected = file.readBytes()
                runBlocking { Backup.create(ctx, Uri.fromFile(archive), appVersion = "reading-status-test") }
                assertTrue(file.delete())
                runBlocking { Backup.restore(ctx, Uri.fromFile(archive)) }
                assertArrayEquals(expected,file.readBytes())
            } finally { archive.delete() }
        } finally {
            book.cleanup()
            if (previous == null) file.delete() else file.writeBytes(previous)
        }
    }
}
