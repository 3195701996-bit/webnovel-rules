package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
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
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.util.UUID
import java.util.zip.ZipFile
import javax.xml.parsers.DocumentBuilderFactory

/** #074. Production detail, embedded engine and DocumentsUI, with an offline survey atlas. */
@RunWith(AndroidJUnit4::class)
@OptIn(ExperimentalTestApi::class)
class MangaMetadataCbzExportUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val runId = UUID.randomUUID().toString()
    private var source = "xkcd"
    private val bookId = "delta-atlas-$runId"
    private val title = "潮位图志-${runId.take(12)}"
    private val series = "河口观测丛书"
    private val summary = "堤外潮位与断面测量记录"
    private val writer = "河口测绘室"
    private val volume = "测线+02%2F"
    private val episode = "断面 & 07"
    private val partial = "残页-09"
    private val ctx get() = ui.activity.applicationContext
    private lateinit var engine: EngineGateway
    private lateinit var loader: coil.ImageLoader
    private var book: File? = null
    private var outputName: String? = null
    private var legacyBook: File? = null

    private fun sheet(index: Int): ByteArray {
        val bitmap = Bitmap.createBitmap(96 + index, 128, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bitmap)
        canvas.drawColor(Color.rgb(239, 244, 231))
        val pen = Paint().apply {
            color = Color.rgb(40, 87, 108)
            strokeWidth = 2f
        }
        for (x in 4..90 step 8) {
            val y = 85 - (x * index % 30)
            canvas.drawLine(x.toFloat(), 98f, x.toFloat(), y.toFloat(), pen)
        }
        canvas.drawText("Gauge $index", 6f, 120f, pen)
        return ByteArrayOutputStream().use { output ->
            check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, output))
            bitmap.recycle()
            output.toByteArray()
        }
    }

    private val plates by lazy { (1..4).map(::sheet) }

    private fun openDialog(originalDirection: String, partialOnly: Boolean = false, splitVolume: Boolean = false, qaPackage: String = ".inboxqa") {
        check(ctx.packageName.endsWith(qaPackage) && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        engine = EngineGateway(ctx)
        val ep = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        loader = engineImageLoader(ctx, ep)
        if (splitVolume) source = "copymanga"
        val dir = File(ctx.filesDir, "runtime/manga/downloads/$source/$bookId")
        check(dir.mkdirs())
        book = dir
        val rows = JSONArray()
        fun unit(id: String, name: String, count: Int, vararg pages: Int) {
            val folder = File(dir, id)
            check(folder.mkdir())
            for (i in pages.indices.reversed()) {
                File(folder, i.toString().padStart(4, '0') + ".png").writeBytes(plates[pages[i] - 1])
            }
            rows.put(JSONObject().put("id", id).put("name", name).put("download_page_count", count))
        }
        unit(partial, "待补测断面", 2, 4)
        if (!partialOnly) {
            unit(episode, "第7话", 1, 3)
            unit(volume, "第2卷", 2, 1, 2)
        }
        File(dir, "_info.json").writeText(JSONObject().put("title", title).put("series", series)
            .put("author", writer).put("description", summary).put("page_direction", originalDirection)
            .put("chapters", rows).toString())
        if (splitVolume) {
            val legacy = File(ctx.filesDir, "runtime/manga/downloads/copymanga_web/$bookId")
            legacyBook = legacy
            val destination = File(legacy, volume)
            check(destination.mkdirs())
            File(dir, "_info.json").copyTo(File(legacy, "_info.json"))
            check(File(File(dir, volume), "0001.png").renameTo(File(destination, "0001.png")))
        }
        ui.setContent { MaterialTheme {
            MangaDetailScreen(engine, ep, source, bookId, loader, {}, { _, _, _, _, _, _ -> }, {},
                localCatalog = true)
        } }
        val detail = hasTestTag("manga_detail_list")
        ui.waitUntil("打开样书本地详情", 30_000) { ui.onAllNodes(detail).fetchSemanticsNodes().isNotEmpty() }
        ui.onNode(detail).performScrollToNode(hasTestTag("manga_detail_more"))
        ui.onNodeWithTag("manga_detail_more").performClick()
        ui.onNodeWithText("导出带书目信息的 CBZ").performScrollTo().performClick()
    }

    @Test fun readerMailConfirmsOnlySelectedLocalChapter() {
        org.junit.Assume.assumeTrue(ctx.packageName.endsWith(".readermailqa") &&
            Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderMail087")
        openDialog("rtl", qaPackage = ".readermailqa")
        val options = hasTestTag("metadata_cbz_options")
        ui.onNode(options).performScrollToNode(hasText("第7话"))
        ui.onNode(hasText("第7话") and hasAnyAncestor(options)).performClick()
        ui.onNode(options).performScrollToNode(hasText("发送到阅读器"))
        ui.onNode(hasText("发送到阅读器") and hasAnyAncestor(options)).performClick()
        ui.waitUntil("核对指定漫画章节与实际页数", 25_000) {
            val web = readerMailPage() ?: return@waitUntil false
            readerMailScript(web, "document.body.innerText.includes('CBZ 阅读副本 · 1 页') && " +
                "document.querySelector('h2')?.textContent.includes('第7话')") == "true"
        }
    }

    private fun export(label: String?, direction: String?, checkArchive: (ZipFile) -> Unit) {
        val options = hasTestTag("metadata_cbz_options")
        ui.waitUntil("从本地清单读到可导出的内容", 30_000) {
            ui.onAllNodes(hasText("选择保存位置") and isEnabled()).fetchSemanticsNodes().isNotEmpty()
        }
        ui.onNode(hasText("整册（所有完整下载的章节）") and hasAnyAncestor(options)).assertIsSelected()
        ui.onNodeWithText("原书").assertIsSelected()
        ui.onNode(hasText("待补测断面") and hasAnyAncestor(options)).assertDoesNotExist()
        direction?.let { ui.onNode(hasText(it) and hasAnyAncestor(options)).performClick() }
        label?.let {
            ui.onNode(options).performScrollToNode(hasText(it))
            ui.onNode(hasText(it) and hasAnyAncestor(options)).performClick().assertIsSelected()
        }
        // These fixture labels have no shell metacharacters or spaces.
        val filename = listOfNotNull(title, label, "书目版.cbz").joinToString("-")
        outputName = filename
        ui.onNodeWithText("选择保存位置").assertIsEnabled().performClick()
        ui.pickDocumentNode {
            it.className == "android.widget.ImageButton" && it.contentDescription?.toString() in
                setOf("Show roots", "显示根目录", "显示根文件夹")
        }
        ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
            it.text?.toString()?.lowercase() in setOf("save", "保存") }

        // Reopen the actual Downloads file independently of the engine and of its success message.
        val copy = File.createTempFile("metadata-cbz-", ".cbz", ctx.cacheDir)
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        try {
            ui.waitUntil("在下载目录读到完整 ZIP：$filename", 30_000) {
                val fd = automation.executeShellCommand("cat /sdcard/Download/$filename")
                ParcelFileDescriptor.AutoCloseInputStream(fd).use { input ->
                    copy.outputStream().use { input.copyTo(it) }
                }
                try {
                    ZipFile(copy).use { true }
                } catch (_: IOException) {
                    false // The SAF writer may not have flushed the ZIP central directory yet.
                }
            }
            ZipFile(copy).use(checkArchive)
        } finally {
            copy.delete()
        }
    }

    private fun verify(zip: ZipFile, chapter: String?, rtl: Boolean, vararg pages: Int) {
        val files = zip.entries().asSequence().filterNot { it.isDirectory }.toList()
        assertEquals(files.size, files.map { it.name }.distinct().size)
        assertEquals(pages.size + 1, files.size)
        val xml = zip.getInputStream(files.single { it.name == "ComicInfo.xml" }).use {
            DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(it).documentElement
        }
        fun field(tag: String) = xml.getElementsByTagName(tag).item(0)?.textContent
        assertEquals("ComicInfo", xml.tagName)
        assertEquals(listOfNotNull(title, chapter).joinToString(" · "), field("Title"))
        assertEquals(series, field("Series"))
        assertEquals(summary, field("Summary"))
        assertEquals(writer, field("Writer"))
        assertEquals(rtl, field("Manga") == "YesAndRightToLeft")
        assertEquals(if (chapter == "第2卷") "2" else null, field("Volume"))
        assertEquals(pages.size.toString(), field("PageCount"))
        val marks = xml.getElementsByTagName("Page")
        assertEquals(pages.size, marks.length)
        val images = files.filter { it.name.endsWith(".png") }
        assertEquals(pages.size, images.size)
        pages.forEachIndexed { i, plate ->
            val mark = marks.item(i) as Element
            assertEquals(i.toString(), mark.getAttribute("Image"))
            assertEquals((96 + plate).toString(), mark.getAttribute("ImageWidth"))
            assertEquals("128", mark.getAttribute("ImageHeight"))
            val bytes = zip.getInputStream(images[i]).use { it.readBytes() }
            assertArrayEquals("第 ${i + 1} 页", plates[plate - 1], bytes)
        }
    }

    @Test fun wholeBookUsesOriginalDirectionAndSkipsPartialChapter() {
        openDialog("rtl")
        export(null, null) { verify(it, null, true, 1, 2, 3) }
    }

    @Test fun completeVolumeUsesItsDiskIdAndLeftToRight() {
        openDialog("rtl")
        export("第2卷", "左至右") { verify(it, "第2卷", false, 1, 2) }
    }

    @Test fun completeEpisodeUsesItsDiskIdAndRightToLeft() {
        openDialog("ltr")
        export("第7话", "右至左") { verify(it, "第7话", true, 3) }
    }

    @Test fun volumeSplitAcrossTransportDirectoriesRemainsSelectableAndComplete() {
        openDialog("ltr", splitVolume = true)
        export("第2卷", null) { verify(it, "第2卷", false, 1, 2) }
    }

    @Test fun partialOnlyBookCannotOpenSavePicker() {
        openDialog("rtl", partialOnly = true)
        ui.waitUntil("读取只有残页的本地清单", 30_000) {
            ui.onAllNodesWithText("暂无完整下载的章节").fetchSemanticsNodes().isNotEmpty()
        }
        ui.onNode(hasText("待补测断面") and hasAnyAncestor(hasTestTag("metadata_cbz_options"))).assertDoesNotExist()
        ui.onNodeWithText("选择保存位置").assertIsNotEnabled()
    }

    @After fun cleanUp() {
        ui.activityRule.scenario.close()
        outputName?.let { Shell.run("rm -f /sdcard/Download/$it") }
        book?.deleteRecursively()
        legacyBook?.deleteRecursively()
        MangaReadCache.invalidate(source, bookId)
        if (::loader.isInitialized) releaseEngineImageLoader(loader)
        if (::engine.isInitialized) engine.close()
    }
}
