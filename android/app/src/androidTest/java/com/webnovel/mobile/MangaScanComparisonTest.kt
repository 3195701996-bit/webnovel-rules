package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.Color
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import kotlin.math.min
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test

/** Render two visibly different print screens through the real reader and the embedded processor. */
class MangaScanComparisonTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    private fun writePage(file: File, tint: Int) {
        val size = 160
        val pixels = IntArray(size * size) { i ->
            val x = i % size
            val y = i / size
            val gray = if ((x + y) % 2 == 0) 85 else 180
            if (x == 24 || y in 18..20) Color.BLACK else Color.rgb(gray, gray, gray + tint)
        }
        val bm = Bitmap.createBitmap(pixels, size, size, Bitmap.Config.ARGB_8888)
        try { file.outputStream().use { assertTrue(bm.compress(if (file.extension == "webp") Bitmap.CompressFormat.WEBP_LOSSLESS else Bitmap.CompressFormat.PNG, 100, it)) } }
        finally { bm.recycle() }
    }

    private fun range(node: SemanticsNodeInteraction): Int {
        val p = node.captureToImage().toPixelMap()
        val k = min(30, min(p.width, p.height) / 8)
        val values = mutableListOf<Int>()
        for (x in -k..k) for (y in -k..k) values += (p[p.width / 2 + x, p.height / 2 + y].red * 255).toInt()
        return values.max() - values.min()
    }

    private fun waitTag(tag: String) = ui.waitUntil(20_000) {
        ui.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty()
    }

    private fun openScan() {
        val imageTools = ui.onAllNodesWithTag("manga_image_settings")
        if (imageTools.fetchSemanticsNodes().isEmpty()) ui.onNodeWithTag("manga_pager").performTouchInput { click(center) }
        waitTag("manga_image_settings")
        imageTools[0].performClick()
        ui.onNodeWithTag("manga_scan_open").performScrollTo().performClick()
    }

    @Test fun compareApplyAndRestoreSparsePage() = exercise(engineRunning = true)

    @Test fun compareWithLocalServerStopped() = exercise(engineRunning = false)

    @OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
    private fun exercise(engineRunning: Boolean) {
        val inst = InstrumentationRegistry.getInstrumentation()
        val ctx = inst.targetContext
        assumeTrue(ctx.packageName.endsWith(".scan040qa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val id = "scan-probe-${UUID.randomUUID()}"
        val book = File(ctx.filesDir, "runtime/manga/downloads/mangadex/$id")
        val chapter = File(book, "survey").apply { check(mkdirs()) }
        val selected = if (engineRunning) 3 else 2
        val files = listOf(File(chapter, "0000.png"), File(chapter, if (engineRunning) "0002.png" else "0001.webp"))
        files.forEachIndexed { i, file -> writePage(file, i * 40) }
        val large = File(chapter, if (engineRunning) "0003.png" else "0002.png")
        Bitmap.createBitmap(3000, 2700, Bitmap.Config.RGB_565).also { bitmap ->
            try {
                bitmap.eraseColor(Color.CYAN)
                large.outputStream().use { assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)) }
            } finally { bitmap.recycle() }
        }
        fun digests() = (files + large).map { MessageDigest.getInstance("SHA-256").digest(it.readBytes()).toList() }
        val hashes = digests()
        File(book, "_info.json").writeText(JSONObject().put("title", "河口网点测绘图").put("source", "mangadex")
            .put("comic_id", id).put("chapters", JSONArray().put(JSONObject().put("id", "survey")
                .put("name", "潮位图").put("download_page_count", selected + 1))).toString())
        val prefs = ReaderPrefs.load(ctx)
        val gateway = if (engineRunning) EngineGateway(ctx) else null
        val ep = gateway?.let { (runBlocking { it.connect() } as EngineState.Ready).endpoint }
        @Suppress("DEPRECATION")
        fun serverStopped() = ctx.getSystemService(android.app.ActivityManager::class.java).getRunningServices(50)
            .none { it.service.className == LocalServerService::class.java.name }
        if (!engineRunning) assertTrue("此用例应从已停止服务的隔离库开始", serverStopped())
        assertNull(ctx.getSystemService(android.net.ConnectivityManager::class.java).activeNetwork)
        val loader = engineImageLoader(ctx, ep)
        try {
            ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = true, wideSpreads = false))
            ui.activityRule.scenario.onActivity { activity ->
                activity.setContent {
                    MaterialTheme {
                        if (gateway == null || ep == null)
                            OfflineMangaReaderScreen("mangadex", id, loader, startChapterId = "survey", onBack = {})
                        else MangaReaderScreen(gateway, ep, "mangadex", id, 0, 1, loader, {},
                            startChapterId = "survey", localCatalog = true)
                    }
                }
            }
            waitTag(if (engineRunning) "manga_pager" else "offline_manga_pages")
            openScan()
            ui.onNodeWithText("扫描页增强 · 原第 1 页").assertExists()
            ui.onNodeWithText("下一页").performClick()
            ui.onNodeWithText("扫描页增强 · 原第 ${selected} 页").assertExists()
            ui.waitUntil(20_000) {
                val retry = ui.onAllNodesWithText("重试").fetchSemanticsNodes()
                check(retry.isEmpty()) { ui.onNodeWithTag("scan_comparison").printToString() }
                ui.onAllNodesWithTag("scan_result").fetchSemanticsNodes().isNotEmpty()
            }
            val tablet = InstrumentationRegistry.getArguments().getString("layout") == "tablet"
            if (tablet) ui.onNodeWithTag("scan_split").assertIsDisplayed()
            else {
                ui.onNodeWithTag("scan_split").assertDoesNotExist()
                ui.onNodeWithText("看原画").performClick()
            }
            val original = ui.onNodeWithTag("scan_original")
            ui.waitUntil(10_000) { range(original) > 30 }
            if (!tablet) ui.onNodeWithText("看增强").performClick()
            fun hasMidtone(node: SemanticsNodeInteraction): Boolean {
                val px = node.captureToImage().toPixelMap()
                return px[px.width / 2, px.height / 2].red in .4f..0.65f
            }
            val result = ui.onNodeWithTag("scan_result")
            ui.waitUntil(10_000) { hasMidtone(result) && range(result) < 16 }
            val layout = if (tablet) "tablet" else "phone"
            val mode = if (engineRunning) "http" else "stopped"
            File(ctx.getExternalFilesDir(null), "scan-$layout-$mode.png").outputStream().use {
                assertTrue(inst.uiAutomation.takeScreenshot()
                    .compress(Bitmap.CompressFormat.PNG, 100, it))
            }
            ui.onNodeWithText("下一页").performClick()
            ui.waitUntil(12_000) { ui.onAllNodesWithText("分辨率过大", substring = true).fetchSemanticsNodes().isNotEmpty() }
            ui.onNodeWithText("本页使用增强").assertIsNotEnabled()
            ui.onNodeWithTag("scan_original").assertIsDisplayed()
            ui.onNodeWithText("上一页").performClick()
            waitTag("scan_result")
            val apply = ui.onNodeWithText("本页使用增强").assertIsDisplayed().fetchSemanticsNode().layoutInfo.coordinates
            val center = apply.localToScreen(Offset(apply.size.width / 2f, apply.size.height / 2f))
            Shell.run("input tap ${center.x.toInt()} ${center.y.toInt()}")
            val description = if (engineRunning) "第 2 页" else "0001.webp"
            fun matchesReader(enhanced: Boolean): Boolean {
                // Coil replaces its semantics node as the original or processed image is decoded.
                val matches = ui.onAllNodesWithContentDescription(description, useUnmergedTree = true)
                if (matches.fetchSemanticsNodes().size != 1) return false
                val page = matches[0]
                return try {
                    if (enhanced) hasMidtone(page) && range(page) < 16 else range(page) > 30
                } catch (_: AssertionError) {
                    false // Reacquire the page on the next frame during a painter replacement.
                }
            }
            ui.waitUntil(10_000) { matchesReader(enhanced = true) }
            openScan()
            // A short last image may be visible below the first visible slot of a scrolling reader.
            if (ui.onAllNodesWithText("扫描页增强 · 原第 1 页").fetchSemanticsNodes().isNotEmpty())
                ui.onNodeWithText("下一页").performClick()
            ui.onNodeWithText("恢复本页原画").performClick()
            ui.waitUntil(10_000) { matchesReader(enhanced = false) }
            openScan()
            if (ui.onAllNodesWithText("扫描页增强 · 原第 1 页").fetchSemanticsNodes().isEmpty())
                ui.onNodeWithText("上一页").performClick()
            ui.onNodeWithText("关闭").performClick()
            ui.waitUntil(10_000) { matchesReader(enhanced = false) }
            if (!engineRunning) assertTrue(serverStopped())
            assertEquals(hashes, digests())
            assertTrue(ctx.cacheDir.listFiles().orEmpty().none { it.name.startsWith("scan-preview-") })
        } finally {
            ui.activityRule.scenario.close()
            ReaderPrefs.save(ctx, prefs)
            loader.shutdown()
            gateway?.close()
            SelfTestComic("mangadex", id).cleanupFixtureOnly()
        }
    }
}
