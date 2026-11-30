package com.webnovel.mobile

import android.accessibilityservice.AccessibilityService
import android.graphics.BitmapFactory
import android.graphics.Color
import android.os.ParcelFileDescriptor
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.w3c.dom.Element
import java.io.File
import java.util.UUID
import java.util.zip.ZipFile
import javax.xml.parsers.DocumentBuilderFactory

/** #073, detail → system DocumentsUI → embedded converter → independent Downloads readback. */
@RunWith(AndroidJUnit4::class)
@OptIn(ExperimentalTestApi::class)
class MangaEinkExportUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val source = "xkcd"
    private val id = "ink-chart-" + UUID.randomUUID()
    private val title = "色阶校准-" + id.takeLast(12)
    private val plateId = "色板 A+B&项=%2F"
    private val plateName = "第2话"
    private val ctx get() = ui.activity.applicationContext
    private val automation get() = InstrumentationRegistry.getInstrumentation().uiAutomation
    private lateinit var engine: EngineGateway
    private lateinit var loader: coil.ImageLoader
    private lateinit var book: File
    private var outputName: String? = null
    private val options = hasTestTag("eink_options")
    private val save = hasText("选择保存位置")

    private fun open() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        engine = EngineGateway(ctx)
        val ep = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        loader = engineImageLoader(ctx, ep)
        book = File(ctx.filesDir, "runtime/manga/downloads/$source/$id")
        check(book.mkdirs())
        val chart = InstrumentationRegistry.getInstrumentation().context.assets
            .open("eink/rotation-alpha-chart.webp").use { it.readBytes() }
        val rows = JSONArray()
        fun chapter(key: String, name: String, count: Int) {
            val directory = File(book, key)
            check(directory.mkdir())
            File(directory, "0000.webp").writeBytes(chart)
            rows.put(JSONObject().put("id", key).put("name", name).put("download_page_count", count))
        }
        chapter("reference", "第1话", 1)
        chapter(plateId, plateName, 1)
        chapter("partial", "待补色板", 2)
        File(book, "_info.json").writeText(JSONObject().put("title", title).put("author", "仪表校准室")
            .put("page_direction", "rtl").put("chapters", rows).toString())
        ui.setContent { MaterialTheme {
            MangaDetailScreen(engine, ep, source, id, loader, {}, { _, _, _, _, _, _ -> }, {}, localCatalog = true)
        } }
        ui.waitUntilExactlyOneExists(hasTestTag("manga_detail_list"), 30_000)
        ui.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("manga_detail_more"))
        ui.onNodeWithTag("manga_detail_more").performClick()
        ui.onNodeWithText("墨水屏导出").performScrollTo().performClick()
        ui.waitUntilExactlyOneExists(save and isEnabled(), 30_000)
    }

    private fun option(text: String): SemanticsNodeInteraction {
        ui.onNode(options).performScrollToNode(hasText(text))
        return ui.onNode(hasText(text) and hasAnyAncestor(options))
    }

    private fun saveToDownloads(filename: String) {
        outputName = filename
        ui.onNode(save).performClick()
        ui.pickDocumentNode {
            it.className == "android.widget.ImageButton" &&
                it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹")
        }
        ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
            it.text?.toString()?.lowercase() in setOf("save", "保存") }
    }

    private fun readSaved(format: String, verify: (ZipFile) -> Unit) {
        ui.waitUntilExactlyOneExists(hasText("墨水屏导出完成") or hasText("墨水屏导出失败"), 60_000)
        ui.onNodeWithText("墨水屏导出完成").assertIsDisplayed()
        ui.onNodeWithText("已保存到所选位置 · $format", substring = true).assertIsDisplayed()
        val file = File.createTempFile("eink-chart-", ".zip", ctx.cacheDir)
        try {
            // UiAutomation tokenizes arguments directly. The fixture filename contains no spaces.
            val fd = automation.executeShellCommand("cat /sdcard/Download/$outputName")
            ParcelFileDescriptor.AutoCloseInputStream(fd).use { input ->
                file.outputStream().use { output -> input.copyTo(output) }
            }
            ZipFile(file).use(verify)
        } finally {
            file.delete()
        }
        ui.onNodeWithText("完成").performClick()
    }

    private fun xml(zip: ZipFile, name: String) = zip.getInputStream(zip.getEntry(name)).use {
        DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(it)
    }

    @Test fun defaultWholeCbzContainsBothCompleteGray16Plates() {
        open()
        for (text in listOf("1072 × 1448", "16 级灰度", "CBZ", "原书", "整册（所有完整下载的章节）")) {
            option(text).assertIsSelected()
        }
        option(plateName).assertIsNotSelected()
        ui.onNode(hasText("待补色板") and hasAnyAncestor(options)).assertDoesNotExist()
        saveToDownloads("$title-墨水屏.cbz")
        readSaved("CBZ") { zip ->
            val metadata = xml(zip, "ComicInfo.xml")
            assertEquals("YesAndRightToLeft", metadata.getElementsByTagName("Manga").item(0).textContent)
            val pages = zip.entries().asSequence().filter { it.name.endsWith(".png") }.toList()
            assertEquals(2, pages.size)
            for (entry in pages) {
                val bitmap = zip.getInputStream(entry).use { BitmapFactory.decodeStream(it) }
                assertEquals(1072, bitmap.width)
                assertEquals(1448, bitmap.height)
                val levels = mutableSetOf<Int>()
                for (x in 0 until bitmap.width step 7) for (y in 0 until bitmap.height step 7) {
                    val color = bitmap.getPixel(x, y)
                    assertEquals(Color.red(color), Color.green(color))
                    assertEquals(Color.green(color), Color.blue(color))
                    levels += Color.green(color)
                }
                assertTrue("灰度级数 ${levels.size}", levels.size in 5..16)
                bitmap.recycle()
            }
        }
    }

    @Test fun customColorEpubRotatesWebpAndFlattensTransparentAndTranslucentInk() {
        open()
        option("自定义").performClick()
        ui.onNodeWithTag("eink_宽").performTextReplacement("319")
        ui.onNode(save).assertIsNotEnabled()
        ui.onNodeWithTag("eink_宽").performTextReplacement("320")
        ui.onNodeWithTag("eink_高").performTextReplacement("4097")
        ui.onNode(save).assertIsNotEnabled()
        ui.onNodeWithTag("eink_高").performTextReplacement("640")
        for (text in listOf("彩色", "EPUB", "左至右", plateName)) option(text).performClick().assertIsSelected()
        saveToDownloads("$title-$plateName-墨水屏.epub")
        readSaved("EPUB") { zip ->
            assertEquals("application/epub+zip", zip.getInputStream(zip.getEntry("mimetype")).bufferedReader().use { it.readText() })
            val opf = zip.entries().asSequence().single { it.name.endsWith(".opf") }
            val spine = xml(zip, opf.name).getElementsByTagName("spine").item(0) as Element
            assertEquals("ltr", spine.getAttribute("page-progression-direction"))
            assertEquals(1, spine.getElementsByTagName("itemref").length)
            val png = zip.entries().asSequence().single { it.name.endsWith(".png") }
            val bitmap = zip.getInputStream(png).use { BitmapFactory.decodeStream(it) }
            assertEquals(320, bitmap.width)
            assertEquals(640, bitmap.height)
            // Landscape RGBA calibration chart, EXIF 6. After clockwise rotation the clear
            // quadrant is upper-left and the 50% blue quadrant is lower-left over white.
            assertEquals(Color.WHITE, bitmap.getPixel(80, 160))
            assertEquals(Color.RED, bitmap.getPixel(240, 160))
            assertEquals(Color.GREEN, bitmap.getPixel(240, 480))
            val blue = bitmap.getPixel(80, 480)
            assertEquals(255, Color.alpha(blue))
            assertEquals(255, Color.blue(blue))
            assertEquals(Color.red(blue), Color.green(blue))
            assertTrue("半透明蓝的纸底亮度 ${Color.red(blue)}", Color.red(blue) in 119..136)
            bitmap.recycle()
        }
    }

    @Test fun cancellingPickerRetainsSelectedPresetAndChapter() {
        open()
        option("758 × 1024").performClick()
        option("4 级灰度").performClick()
        option(plateName).performClick()
        ui.onNode(save).performClick()
        ui.waitUntil(15_000) { automation.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        check(automation.performGlobalAction(AccessibilityService.GLOBAL_ACTION_BACK))
        ui.waitUntilExactlyOneExists(hasText("已取消保存"), 15_000)
        for (text in listOf("758 × 1024", "4 级灰度", plateName)) option(text).assertIsSelected()
        ui.onNode(save).assertIsEnabled()
    }

    @Test fun missingSelectedChapterReportsFailureAndAllowsAnotherScope() {
        open()
        option(plateName).performClick()
        check(File(book, plateId).deleteRecursively())
        saveToDownloads("$title-$plateName-墨水屏.cbz")
        ui.waitUntilExactlyOneExists(hasText("墨水屏导出失败"), 30_000)
        ui.onNodeWithText("HTTP 404", substring = true).assertIsDisplayed()
        ui.onNodeWithText("墨水屏导出完成").assertDoesNotExist()
        ui.onNodeWithText("重新设置").performClick()
        option("整册（所有完整下载的章节）").performClick()
        ui.waitUntilExactlyOneExists(save and isEnabled(), 15_000)
    }

    @After fun cleanup() {
        ui.activityRule.scenario.close()
        outputName?.let { Shell.run("rm -f /sdcard/Download/$it") }
        if (::book.isInitialized) book.deleteRecursively()
        MangaReadCache.invalidate(source, id)
        if (::loader.isInitialized) releaseEngineImageLoader(loader)
        if (::engine.isInitialized) engine.close()
    }
}
