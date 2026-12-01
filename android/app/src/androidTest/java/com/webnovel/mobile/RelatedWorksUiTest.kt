package com.webnovel.mobile

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class RelatedWorksUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    @Test fun discoverLocalComicThenReturnToOriginal() {
        val ctx = rule.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val first = SelfTestComic()
        val second = SelfTestComic()
        val downloads = File(ctx.filesDir, "runtime/manga/downloads")
        try {
            for ((comic, title) in listOf(first to "原作甲", second to "同作者乙")) {
                comic.create()
                val file = File(downloads, "${comic.sourceKey}/${comic.comicIdValue}/_info.json")
                file.writeText(JSONObject(file.readText()).put("author", "验收作者").put("title", title).toString())
                val cache = File(downloads.parentFile, "_cache/${comic.sourceKey}/${comic.comicIdValue}/_info_full.json")
                val cached = JSONObject(cache.readText())
                cached.getJSONObject("data").put("title", title).put("author", "验收作者")
                cache.writeText(cached.toString())
                val library = File(downloads.parentFile, "_library.json")
                val rows = org.json.JSONArray(library.readText())
                (0 until rows.length()).map(rows::getJSONObject).single {
                    it.getString("source") == comic.sourceKey && it.getString("comic_id") == comic.comicIdValue
                }.put("title", title)
                library.writeText(rows.toString())
            }
            val image = File(downloads, "${first.sourceKey}/${first.comicIdValue}/ch-1/0000.jpg")
            val before = image.readBytes()
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            val tag = "manga_cached:${first.sourceKey}:${first.comicIdValue}"
            rule.waitUntil(30_000) { rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithTag(tag).performClick()
            rule.openMangaDetailTools()
            rule.onNodeWithText("相似作品").performClick()
            rule.waitUntil(30_000) { rule.onAllNodesWithText("同作者乙").fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithText("同作者乙").performClick()
            rule.waitUntil(30_000) {
                rule.onAllNodesWithText("我的书库").fetchSemanticsNodes().isEmpty() &&
                    rule.onAllNodesWithText("同作者乙").fetchSemanticsNodes().isNotEmpty()
            }
            rule.runOnUiThread { rule.activity.onBackPressedDispatcher.onBackPressed() }
            rule.waitUntil(30_000) { rule.onAllNodesWithText("原作甲").fetchSemanticsNodes().isNotEmpty() }
            assertArrayEquals(before, image.readBytes())
        } finally {
            second.cleanupFixtureOnly()
            first.cleanupFixtureOnly()
        }
    }
}
