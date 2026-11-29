package com.webnovel.mobile

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class MangaDuplicatePagesUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    @Test fun compareDownloadedPagesWithoutMovingProgress() {
        val ctx = rule.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") || Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val comic = SelfTestComic()
        comic.create()
        try {
            val root = File(ctx.filesDir, "runtime/manga")
            val directory = File(root, "downloads/${comic.sourceKey}/${comic.comicIdValue}")
            val first = File(directory, "ch-1/0000.jpg")
            val second = File(directory, "ch-2/0000.jpg")
            first.copyTo(second, overwrite = true)
            val manifest = File(directory, "_info.json")
            val info = org.json.JSONObject(manifest.readText())
            val rows = info.getJSONArray("chapters")
            for (i in 0 until rows.length()) rows.getJSONObject(i).put("name", "第41話")
            manifest.writeText(info.toString())
            val history = File(root, "_history.json")
            val before = history.takeIf { it.exists() }?.readText()
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            val tag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
            rule.waitUntil(30_000) { rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithTag(tag).performClick()
            rule.waitUntil(30_000) { rule.onAllNodesWithTag("manga_detail_list").fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("manga_detail_more"))
            rule.onNodeWithTag("manga_detail_more").performClick()
            rule.onNodeWithText("核对本地重复页").performClick()
            rule.waitUntil(30_000) {
                rule.onAllNodesWithText("发现 1 组内容相同的图片", substring = true).fetchSemanticsNodes().isNotEmpty()
            }
            for (chapter in listOf(SelfTestComic.CH1_ID, SelfTestComic.CH2_ID)) {
                val label = "第41話 · 第 1 页（章节 ID $chapter）"
                rule.onNodeWithTag("duplicate_locations").performScrollToNode(hasText(label))
                rule.onNodeWithText(label).assertIsDisplayed().performClick()
                rule.onNodeWithText(label).assertIsSelected()
            }
            rule.onNodeWithText("关闭").performClick()
            assertArrayEquals(first.readBytes(), second.readBytes())
            assertEquals(before, history.takeIf { it.exists() }?.readText())
        } finally { comic.cleanup() }
    }
}
