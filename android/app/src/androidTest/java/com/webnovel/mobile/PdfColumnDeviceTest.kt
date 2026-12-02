package com.webnovel.mobile

import android.content.ContentValues
import android.graphics.Bitmap
import android.graphics.Color
import android.provider.MediaStore
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import java.io.File

class PdfColumnDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".pdfqa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderPdf151")
        }
    }
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val names = listOf("左上", "左下", "右上", "右下")
    private val colors = listOf("d6eaf4", "f2d8b9", "c5e8cc", "ecd0df", "d6cffa", "b6e7df", "f6e6ac", "cbd7eb")

    private fun pixel(x: Double, y: Double, expected: String) {
        val pixels = ui.onNodeWithTag("pdf_page").captureToImage().toPixelMap()
        val w = minOf(pixels.width.toDouble(), pixels.height * 2.0 / 3)
        val h = w * 1.5
        val p = pixels[((pixels.width - w)/2 + w*x).toInt(), ((pixels.height-h)/2 + h*y).toInt()].toArgb()
        assertEquals(Color.parseColor("#$expected"), p)
    }

    private fun quadrant(n: Int) {
        val label = "第 ${n / 4 + 1} / 2 页 · ${names[n % 4]}"
        ui.waitUntil(label, 30_000) { ui.onAllNodesWithText(label).fetchSemanticsNodes().isNotEmpty() }
        pixel(.5, .70, colors[n])
    }

    private fun capture(name: String) {
        File(ctx.cacheDir, "pdf151-$name.png").outputStream().use {
            inst.uiAutomation.takeScreenshot().compress(Bitmap.CompressFormat.PNG, 100, it)
        }
    }

    @Test fun openFromPickerFollowColumnsInspectChartAndReopen() {
        assertEquals("1", Shell.run("settings get global airplane_mode_on").trim())
        val resolver = ctx.contentResolver
        val bytes = inst.context.assets.open("pdf151/two-columns.pdf").use { it.readBytes() }
        val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, "pdf151-estuary.pdf")
            put(MediaStore.MediaColumns.MIME_TYPE, "application/pdf")
        }))
        try {
            resolver.openOutputStream(uri)!!.use { it.write(bytes) }
            val name = resolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)!!.use {
                assertTrue(it.moveToFirst()); it.getString(0)
            }
            ui.waitUntil(50_000) { ui.onAllNodesWithTag("nav_shelf").fetchSemanticsNodes().isNotEmpty() }
            ui.onNodeWithTag("nav_shelf").performClick()
            val label = "导入 TXT、EPUB 或 CBZ / CBR、PDF"
            ui.waitUntil(30_000) { ui.onAllNodesWithText(label).fetchSemanticsNodes().isNotEmpty() ||
                ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty() }
            if (ui.onAllNodesWithText(label).fetchSemanticsNodes().isEmpty()) ui.onNodeWithText("已缓存").performClick()
            ui.onNodeWithText(label).performScrollTo().performClick()
            ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots","显示根目录","显示根文件夹") }
            ui.pickDownloadsRoot()
            ui.pickDocumentNode { it.text?.toString() == name }
            ui.waitUntil(35_000) { ui.onAllNodesWithText("第 1 / 2 页 · 整页").fetchSemanticsNodes().isNotEmpty() }
            assertArrayEquals(bytes, resolver.openInputStream(uri)!!.use { it.readBytes() })
            assertEquals(1, resolver.delete(uri, null, null))
            ui.onNodeWithText("双栏阅读").performClick()
            quadrant(0)
            ui.onNodeWithText("上一步").assertIsNotEnabled()
            for (n in 1..7) { ui.onNodeWithText("下一步").performClick(); quadrant(n) }
            ui.onNodeWithText("下一步").assertIsNotEnabled()
            for (n in 6 downTo 2) { ui.onNodeWithText("上一步").performClick(); quadrant(n) }
            ui.onNodeWithText("查看整页").performClick()
            pixel(.12, .545, "176b72"); pixel(.88, .545, "176b72")
            for ((x, y) in listOf(.25 to 295, .5 to 288, .75 to 292)) pixel(x, 1 - y/600.0, "ffd15c")
            pixel(.25, .85, colors[1]); pixel(.75, .85, colors[3])
            capture("whole")
            ui.onNodeWithText("下一步").assertIsNotEnabled()
            ui.onNodeWithText("返回原栏").performClick()
            quadrant(2)
            capture("column")
            ui.onNodeWithText("返回书架").performClick()
            ui.waitUntil(30_000) {
                ui.onAllNodesWithTag("shelf_cached_list").fetchSemanticsNodes().isNotEmpty() ||
                    ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty()
            }
            if (ui.onAllNodesWithTag("shelf_cached_list").fetchSemanticsNodes().isEmpty())
                ui.onNodeWithText("已缓存").performClick()
            ui.onNodeWithTag("shelf_cached_list").performScrollToNode(hasText(name.substringBeforeLast('.')))
            ui.onNodeWithText(name.substringBeforeLast('.')).performClick()
            quadrant(2)
            ui.activityRule.scenario.recreate()
            quadrant(2)
        } finally { resolver.delete(uri, null, null) }
    }
}
