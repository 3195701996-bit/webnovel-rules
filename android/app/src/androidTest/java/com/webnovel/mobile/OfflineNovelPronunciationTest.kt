package com.webnovel.mobile

import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID

class OfflineNovelPronunciationTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    @Test fun diskReaderKeepsIndependentRulesForTwoBooksWithIdenticalTextAndChapterUrls() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val ctx = ui.activity.applicationContext
        val books = List(2) { SelfTestBook("pronunciation-disk-" + UUID.randomUUID()) }
        val store = PronunciationStore(ctx)
        val current = mutableStateOf(0)
        val line = "重山。"
        fun click(label: String) {
            val m = hasText(label) and hasClickAction() and isEnabled()
            ui.waitUntil(25_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
            ui.onNode(m).performClick()
        }
        try {
            val rows = books.map { book ->
                book.create()
                val dir = File(ctx.filesDir, "runtime/books/${book.bookKey}")
                val chapter = JSONObject(dir.resolve("_state.json").readText()).getJSONArray("chapters").getJSONObject(0)
                val url = chapter.getString("url")
                dir.resolve(SelfTestBook.cacheKeyOf(url) + ".cache").writeText(line)
                OfflineStore.OfflineNovelRow(1, url, chapter.getString("name"))
            }
            store.save(books[0].bookKey, NovelPronunciations(listOf(Pronunciation("重", "chong"))))
            ui.setContent {
                val i = current.value
                key(books[i].bookKey) { MaterialTheme { OfflineNovelReaderScreen(books[i].bookKey, 1, {}, startRow = rows[i]) } }
            }
            for (i in listOf(0, 1, 0)) {
                ui.runOnIdle { current.value = i }
                click("朗读")
                click("本书发音")
                val expected = if (i == 0) "chong山。" else line
                ui.onNodeWithText("将读作：$expected").assertExists()
                assertNull(SpeechLibrary(ctx, books[i].bookKey).position())
                click("返回朗读")
                click("关闭朗读")
                ui.onNodeWithText(line).assertExists()
            }
        } finally {
            ui.activityRule.scenario.close()
            books.forEach { book ->
                if (book.exists()) book.cleanupFixtureOnly()
                store.save(book.bookKey, NovelPronunciations())
            }
        }
    }
}
