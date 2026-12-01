package com.webnovel.mobile

import androidx.compose.ui.test.*
import androidx.compose.ui.graphics.toPixelMap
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

    @Test fun panoramicLocalCoverShowsBothEdgesAndReturnsToDetail() {
        val ctx = rule.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val comic = SelfTestComic()
        comic.create()
        try {
            val root = File(ctx.filesDir, "runtime/manga")
            val cover = File(root, "downloads/${comic.sourceKey}/${comic.comicIdValue}/cover.png")
            val bitmap = android.graphics.Bitmap.createBitmap(400, 90, android.graphics.Bitmap.Config.ARGB_8888)
            try {
                val canvas = android.graphics.Canvas(bitmap)
                canvas.drawColor(android.graphics.Color.GREEN)
                val paint = android.graphics.Paint()
                paint.color = android.graphics.Color.RED
                canvas.drawRect(0f, 0f, 80f, 90f, paint)
                paint.color = android.graphics.Color.BLUE
                canvas.drawRect(320f, 0f, 400f, 90f, paint)
                cover.outputStream().use { check(bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it)) }
            } finally { bitmap.recycle() }
            val history = File(root, "_history.json")
            val before = history.takeIf { it.exists() }?.readText()
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            val tag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
            rule.waitUntil(30_000) { rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithTag(tag).performClick()
            rule.waitUntil(30_000) { rule.onAllNodesWithTag("open_full_cover").fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithTag("open_full_cover").performClick()
            fun checkEdges() {
                rule.waitUntil(15_000) {
                    if (rule.onAllNodesWithTag("full_cover").fetchSemanticsNodes().isEmpty()) return@waitUntil false
                    val pixels = rule.onNodeWithTag("full_cover").captureToImage().toPixelMap()
                    val y = pixels.height / 2
                    val left = pixels[pixels.width / 10, y]
                    val right = pixels[pixels.width * 9 / 10, y]
                    left.red > .8f && left.blue < .2f && right.blue > .8f && right.red < .2f
                }
            }
            checkEdges()
            val previousOrientation = rule.activity.requestedOrientation
            val previousConfiguration = rule.activity.resources.configuration.orientation
            try {
                rule.runOnUiThread {
                    rule.activity.requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
                }
                rule.waitUntil(15_000) {
                    rule.activity.resources.configuration.orientation == android.content.res.Configuration.ORIENTATION_LANDSCAPE
                }
                checkEdges()
            } finally {
                rule.runOnUiThread { rule.activity.requestedOrientation = previousOrientation }
            }
            rule.waitUntil(15_000) {
                rule.activity.resources.configuration.orientation == previousConfiguration &&
                    rule.onAllNodesWithText("关闭完整封面").fetchSemanticsNodes().isNotEmpty()
            }
            rule.onNodeWithText("关闭完整封面").performClick()
            rule.waitUntil(15_000) {
                rule.onAllNodesWithTag("full_cover").fetchSemanticsNodes().isEmpty() &&
                    rule.onAllNodesWithTag("manga_detail_list").fetchSemanticsNodes().isNotEmpty()
            }
            assertEquals(before, history.takeIf { it.exists() }?.readText())
        } finally { comic.cleanup() }
    }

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
            rule.onNodeWithText("核对本地重复页").performScrollTo().performClick()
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
