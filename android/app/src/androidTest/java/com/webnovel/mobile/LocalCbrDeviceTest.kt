package com.webnovel.mobile

import android.content.ContentValues
import android.graphics.Bitmap
import android.graphics.Color
import android.net.Uri
import android.provider.MediaStore
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import java.io.File
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import kotlin.math.abs

class LocalCbrDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".cbrqa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderCbr063")
        }
    }
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val resolver get() = ctx.contentResolver

    private fun document(name: String, bytes: ByteArray): Uri {
        val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, "application/vnd.comicbook-rar")
        }))
        requireNotNull(resolver.openOutputStream(uri)).use { it.write(bytes) }
        return uri
    }

    private fun pick(uri: Uri) {
        val name = resolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)!!.use {
            assertTrue(it.moveToFirst()); it.getString(0)
        }
        ui.onNodeWithText("导入 TXT、EPUB 或 CBZ / CBR、PDF").performScrollTo().performClick()
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots","显示根目录","显示根文件夹") }
        ui.pickDownloadsRoot()
        ui.pickDocumentNode { it.text?.toString() == name }
    }

    private fun openShelf() {
        ui.waitUntil(45_000) { ui.onAllNodesWithTag("nav_shelf").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag("nav_shelf").performClick()
        val importLabel = "导入 TXT、EPUB 或 CBZ / CBR、PDF"
        ui.waitUntil(30_000) { ui.onAllNodesWithText(importLabel).fetchSemanticsNodes().isNotEmpty() ||
            ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty() }
        if (ui.onAllNodesWithText(importLabel).fetchSemanticsNodes().isEmpty()) ui.onNodeWithText("已缓存").performClick()
    }

    private fun read(label: String) {
        ui.waitUntil(35_000) { ui.onAllNodesWithTag("manga_detail_list").fetchSemanticsNodes().isNotEmpty() }
        val button = hasText(label, substring = true) and hasClickAction()
        ui.onNodeWithTag("manga_detail_list").performScrollToNode(button)
        ui.onNode(button and hasAnyAncestor(hasTestTag("manga_detail_list"))).performClick()
    }

    private fun frame(page: Int, rgb: Int) {
        val pager = ui.onNodeWithTag("manga_pager")
        ui.waitUntil("显示原第 ${page} 页并核对像素", 30_000) {
            if (ui.onAllNodesWithContentDescription("第 $page 页", useUnmergedTree = true)
                    .fetchSemanticsNodes().isEmpty()) return@waitUntil false
            val p = pager.captureToImage().toPixelMap()
            val samples = listOf(.30, .44, .57, .69).map { p[(it*p.width).toInt(),p.height/2].toArgb() }
            samples.any { abs(Color.red(it)-Color.red(rgb)) < 10 && abs(Color.green(it)-Color.green(rgb)) < 10 &&
                abs(Color.blue(it)-Color.blue(rgb)) < 10 }
        }
    }

    @Test fun pickerRejectsBrokenFileAndResumesSelectedComicWithoutNetwork() {
        assertEquals("启用隔离 AVD 飞行模式后运行", "1", Shell.run("settings get global airplane_mode_on").trim())
        val prefs = ReaderPrefs.load(ctx)
        ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = true, wideSpreads = false))
        val sample = InstrumentationRegistry.getArguments().getString("cbrSample") ?: "harbor.cbr"
        require(sample in setOf("harbor.cbr", "harbor-rar4.cbr", "harbor-solid-rar4.cbr"))
        val bytes = inst.context.assets.open("cbr063/$sample").use { it.readBytes() }
        val corrupt = bytes.copyOf(150)
        val bad = document("cbr063-bad.cbr", corrupt)
        val good = document("cbr063-harbor.cbr", bytes)
        try {
            openShelf()
            pick(bad)
            ui.waitUntil(25_000) { ui.onAllNodesWithText("导入失败", substring = true).fetchSemanticsNodes().isNotEmpty() }
            assertArrayEquals(corrupt, resolver.openInputStream(bad)!!.use { it.readBytes() })
            pick(good)
            read("开始阅读")
            frame(1, Color.rgb(180,70,53))
            assertArrayEquals(bytes, resolver.openInputStream(good)!!.use { it.readBytes() })
            assertEquals(1, resolver.delete(good, null, null))
            ui.onNodeWithTag("manga_pager").performTouchInput { click(Offset(width*.9f,height*.5f)) }
            frame(2, Color.rgb(18,146,108))
            val gateway = EngineGateway(ctx)
            val endpoint = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            ui.waitUntil("记录原第 2 页", 15_000) {
                val reply = runBlocking { gateway.httpText(endpoint.port, "/api/manga/history") }
                val rows = JSONObject(reply.body).getJSONArray("history")
                (0 until rows.length()).any { rows.getJSONObject(it).optString("pos").endsWith(" P2") }
            }
            gateway.close()
            ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
            read("继续阅读")
            frame(2, Color.rgb(18,146,108))
            File(ctx.cacheDir,"cbr063-page2.png").outputStream().use { out ->
                inst.uiAutomation.takeScreenshot().compress(Bitmap.CompressFormat.PNG, 100, out)
            }
            ui.onNodeWithTag("manga_pager").performTouchInput { click(Offset(width*.9f,height*.5f)) }
            frame(3, Color.rgb(115,80,170))
        } finally {
            resolver.delete(bad, null, null)
            resolver.delete(good, null, null)
            ReaderPrefs.save(ctx, prefs)
        }
    }

    @Test fun largeSolidComicKeepsLastPageAcrossProcessRestart() {
        assertEquals("1", Shell.run("settings get global airplane_mode_on").trim())
        val cold = InstrumentationRegistry.getArguments().getString("cbrCold") == "true"
        // The default startup preference restores the last reading page on a cold launch.
        if (!cold) {
            openShelf()
            ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(horizontalPaging = true, wideSpreads = false))
            val bytes = inst.context.assets.open("cbr063/atlas-solid-rar4.cbr").use { it.readBytes() }
            val uri = document("cbr063-atlas.cbr", bytes)
            try {
                pick(uri)
                read("开始阅读")
                frame(1, Color.rgb(1, 0, 100))
                assertArrayEquals(bytes, resolver.openInputStream(uri)!!.use { it.readBytes() })
            } finally {
                resolver.delete(uri, null, null)
            }
            ui.tapReaderCenterAndShowControls()
            ui.onNodeWithTag("reader_progress_slider").performSemanticsAction(SemanticsActions.SetProgress) { it(1023f) }
        }
        frame(1024, Color.rgb(20, 200, 100))
        val gateway = EngineGateway(ctx)
        try {
            val endpoint = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            ui.waitUntil("保存最后一页", 15_000) {
                val raw = runBlocking { gateway.httpText(endpoint.port, "/api/manga/history") }
                val rows = JSONObject(raw.body).getJSONArray("history")
                (0 until rows.length()).any { rows.getJSONObject(it).optString("pos").endsWith(" P1024") }
            }
        } finally {
            gateway.close()
        }
    }
}
