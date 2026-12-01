package com.webnovel.mobile

import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID

class OfflineNovelSpeechTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val book = SelfTestBook("disk051_" + UUID.randomUUID())
    @Test fun diskReaderOpensOnlyTheAdjacentDownloadedChapterAndRestoresByUrl() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        book.create()
        val ctx = ui.activity.applicationContext
        val dir = File(ctx.filesDir, "runtime/books/${book.bookKey}")
        val stateFile = dir.resolve("_state.json")
        try {
            val state = JSONObject(stateFile.readText())
            val rows = state.getJSONArray("chapters")
            val a = rows.getJSONObject(0).getString("url")
            val b = rows.getJSONObject(1).getString("url")
            dir.resolve(SelfTestBook.cacheKeyOf(a) + ".cache").writeText("One short sentence.")
            dir.resolve(SelfTestBook.cacheKeyOf(b) + ".cache").writeText("The second local chapter.")
            state.put("completed", JSONArray().put(a).put(b))
            stateFile.writeText(state.toString())
            ui.setContent { MaterialTheme { OfflineNovelReaderScreen(book.bookKey, 1, {}, startRow = OfflineStore.OfflineNovelRow(1, a, "起")) } }
            fun wait(m: SemanticsMatcher) = ui.waitUntil(25_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
            fun click(label: String, partial: Boolean = false) {
                val m = hasText(label, substring = partial) and hasClickAction() and isEnabled()
                wait(m)
                ui.onAllNodes(m)[0].performClick()
            }
            wait(hasText("One short sentence."))
            click("朗读")
            click("开始朗读")
            wait(hasText("本章朗读结束"))
            click("打开下一章")
            wait(hasText("The second local chapter."))
            assertEquals(a, SpeechLibrary(ctx, book.bookKey).position()?.url)
            click("朗读")
            click("回到停读段落", true)
            wait(hasText("One short sentence."))
            click("朗读")
            wait(hasText("就绪"))
            click("关闭朗读")
        } finally {
            ui.activityRule.scenario.close()
            book.cleanupFixtureOnly()
            ctx.getSharedPreferences("novel_speech", 0).edit().remove("place:${book.bookKey}").commit()
        }
    }
}
