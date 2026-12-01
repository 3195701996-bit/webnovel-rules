package com.webnovel.mobile

import android.accessibilityservice.AccessibilityService
import android.graphics.Bitmap
import android.os.ParcelFileDescriptor
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import org.w3c.dom.Element
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.UUID
import java.util.zip.ZipInputStream
import javax.xml.parsers.DocumentBuilderFactory

/** Detail → native selector → DocumentsUI → independent disk read of both nested editions. */
@OptIn(ExperimentalTestApi::class)
class VolumeExportDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val automation get() = inst.uiAutomation
    private val id = "volume072-" + UUID.randomUUID().toString().take(8)
    private val novel = SelfTestBook(id, id)
    private val list = hasTestTag("volume_export_list")
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private lateinit var directory: File
    private var loader: coil.ImageLoader? = null
    private val output get() = "/sdcard/Download/$id-分卷.zip"

    @Before fun setup() {
        Assume.assumeTrue(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
    }

    private fun openNovel() {
        novel.create()
        directory = File(OfflineStore.runtimeDir(ctx), "books/$id")
        val state = File(directory, "_state.json")
        val urls = JSONArray()
        val rows = JSONArray()
        for (i in 0..3) {
            val url = "urn:estuary:$i"
            val name = if (i == 3) "缺页记录" else "同名"
            rows.put(JSONObject().put("url", url).put("name", name)
                .put("volume", if (i < 2) "北岸" else "南岸").put("volume_id", if (i < 2) "n" else "s"))
            if (i < 3) {
                urls.put(url)
                File(directory, OfflineStore.cacheKeyOf(url) + ".cache").writeText("潮位记录编号$i，观测完成。")
            }
        }
        state.writeText(JSONObject(state.readText()).put("chapters", rows).put("completed", urls).toString())
        ui.setContent { MaterialTheme { BookDetailScreen(gateway, ep, id, {}, { _, _, _ -> }, localCatalog = true) } }
        ui.novelTool(hasText("按卷与格式导出")).performClick()
        waitForChoices("1. 北岸")
    }

    private fun openManga(): List<ByteArray> {
        directory = File(ctx.filesDir, "runtime/manga/downloads/xkcd/$id")
        check(directory.mkdirs())
        val rows = JSONArray()
        val images = (0..3).map { i ->
            val key = "sheet-$i"
            val folder = File(directory, key)
            check(folder.mkdir())
            val bitmap = Bitmap.createBitmap(48, 64, Bitmap.Config.ARGB_8888)
            bitmap.eraseColor(android.graphics.Color.rgb(i * 44, 70, 120))
            val page = ByteArrayOutputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it); it.toByteArray() }
            bitmap.recycle()
            File(folder, "0000.png").writeBytes(page)
            rows.put(JSONObject().put("id", key).put("name", "第${i + 1}话")
                .put("group", listOf("Vol.1", "Vol.1", "Vol.2", "Vol.3")[i])
                .put("download_page_count", if (i == 3) 2 else 1))
            page
        }
        File(directory, "_info.json").writeText(JSONObject().put("title", id)
            .put("page_direction", "rtl").put("chapters", rows).toString())
        val imagesLoader = engineImageLoader(ctx, ep)
        loader = imagesLoader
        ui.setContent { MaterialTheme {
            MangaDetailScreen(gateway, ep, "xkcd", id, imagesLoader, {}, { _, _, _, _, _, _ -> }, {}, localCatalog = true)
        } }
        ui.waitUntilExactlyOneExists(hasTestTag("manga_detail_list"), 30_000)
        ui.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("manga_detail_more"))
        ui.onNodeWithTag("manga_detail_more").performClick()
        ui.onNodeWithText("按卷与格式导出").performScrollTo().performClick()
        waitForChoices("1. Vol.1")
        return images
    }

    private fun awaitNode(matcher: SemanticsMatcher, timeout: Long = 30_000) {
        ui.waitUntil(matcher.description, timeout) {
            ui.onAllNodes(matcher).fetchSemanticsNodes(atLeastOneRootRequired = false).size == 1
        }
    }

    private fun waitForChoices(first: String) {
        awaitNode(list)
        ui.waitUntil(30_000) { runCatching { row(first) }.isSuccess }
    }

    private fun row(text: String): SemanticsNodeInteraction {
        val matcher = hasText(text)
        ui.onNode(list).performScrollToNode(matcher)
        return ui.onNode(matcher and hasAnyAncestor(list))
    }

    private fun choose(vararg names: String) {
        for (name in names) row(name).performClick().assertIsOn()
        row("核对分卷预览").performClick()
        ui.waitUntilExactlyOneExists(hasText("核对分卷成品"), 30_000)
    }

    private fun pickDownloads() {
        row("选择保存位置").performClick()
        ui.pickDocumentNode {
            it.className == "android.widget.ImageButton" &&
                it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹")
        }
        ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
            it.text?.toString()?.lowercase() in setOf("save", "保存") }
    }

    private fun screenshot(name: String) {
        if (InstrumentationRegistry.getArguments().getString("volumeEvidence") != "1") return
        inst.waitForIdleSync()
        automation.waitForIdle(750, 8_000)
        val image = checkNotNull(automation.takeScreenshot())
        File(ctx.cacheDir, "$name.png").outputStream().use { image.compress(Bitmap.CompressFormat.PNG, 100, it) }
        image.recycle()
    }

    private fun readPackage(name: String): Map<String, ByteArray> {
        awaitNode(hasText("已保存 4 个分卷文件", substring = true), 60_000)
        val bytes = ParcelFileDescriptor.AutoCloseInputStream(automation.executeShellCommand("cat $output")).use { it.readBytes() }
        if (InstrumentationRegistry.getArguments().getString("volumeEvidence") == "1") File(ctx.cacheDir, "$name.zip").writeBytes(bytes)
        return unzip(bytes).also { assertEquals(4, it.size) }
    }

    private fun unzip(bytes: ByteArray): Map<String, ByteArray> = ZipInputStream(bytes.inputStream()).use { zip ->
        buildMap {
            while (true) {
                val entry = zip.nextEntry ?: break
                assertNull(put(entry.name, zip.readBytes()))
            }
        }
    }

    private fun xml(bytes: ByteArray) =
        DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(bytes.inputStream())

    private fun spine(epub: Map<String, ByteArray>): List<ByteArray> {
        assertEquals("application/epub+zip", epub.getValue("mimetype").decodeToString())
        val opf = xml(epub.getValue("EPUB/package.opf"))
        val items = opf.getElementsByTagName("item")
        val hrefs = (0 until items.length).map { items.item(it) as Element }
            .associate { it.getAttribute("id") to it.getAttribute("href") }
        val spine = opf.getElementsByTagName("spine").item(0) as Element
        assertEquals("rtl", spine.getAttribute("page-progression-direction"))
        val refs = spine.getElementsByTagName("itemref")
        return (0 until refs.length).map {
            val ref = refs.item(it) as Element
            epub.getValue("EPUB/" + hrefs.getValue(ref.getAttribute("idref")))
        }
    }

    @Test fun novelDuplicateTitlesAndMissingBodySurvivePickerCancellationAndReadback() {
        openNovel()
        row("核对分卷预览").assertIsNotEnabled()
        choose("1. 北岸", "2. 南岸", "TXT", "EPUB", "EPUB 竖排")
        row("部分导出，缺正文的章节已列在相应文件下。").assertIsDisplayed()
        row("组合包内共 4 个文件").assertIsDisplayed()
        screenshot("novel-preview")
        ui.runOnUiThread {
            ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
                .filterIsInstance<VolumeExportActivity>().single().recreate()
        }
        awaitNode(hasText("核对分卷成品"))
        row("选择保存位置").performClick()
        ui.waitUntil(15_000) { automation.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        assertTrue(automation.performGlobalAction(AccessibilityService.GLOBAL_ACTION_BACK))
        awaitNode(list)
        row("选择保存位置").assertIsEnabled()
        pickDownloads()
        val files = readPackage("novel")
        for ((label, range) in listOf("北岸" to 0..1, "南岸" to 2..2)) {
            val group = files.filterKeys { label in it }
            val text = group.filterKeys { it.endsWith(".txt") }.values.single().decodeToString()
            assertFalse(text.replace("\r\n", "").contains('\n'))
            val pages = spine(unzip(group.filterKeys { it.endsWith(".epub") }.values.single()))
            assertEquals(range.count(), pages.size)
            for ((page, i) in pages.zip(range.toList())) {
                assertTrue("潮位记录编号$i" in xml(page).documentElement.textContent)
                assertTrue("潮位记录编号$i" in text)
            }
            assertEquals(range.count(), Regex("潮位记录编号").findAll(text).count())
        }
    }

    @Test fun mangaCompleteVolumesOriginalCbzAndFixedLayoutSpine() {
        val images = openManga()
        row("3. Vol.3").assertIsNotEnabled()
        screenshot("manga-ranges")
        choose("1. Vol.1", "2. Vol.2", "原图 CBZ", "固定版式 EPUB")
        screenshot("manga-preview")
        pickDownloads()
        val files = readPackage("manga")
        for ((label, range) in listOf("Vol.1" to 0..1, "Vol.2" to 2..2)) {
            val group = files.filterKeys { label in it }
            val cbz = unzip(group.filterKeys { it.endsWith(".cbz") }.values.single())
            assertTrue(cbz.containsKey("ComicInfo.xml"))
            val originals = cbz.filterKeys { it.endsWith(".png") }.values.toList()
            val epub = unzip(group.filterKeys { it.endsWith(".epub") }.values.single())
            val pages = spine(epub)
            assertEquals(range.count(), pages.size)
            assertEquals(range.count(), originals.size)
            for ((index, i) in range.withIndex()) {
                assertArrayEquals(images[i], originals[index])
                val img = xml(pages[index]).getElementsByTagName("img").item(0) as Element
                assertArrayEquals(images[i], epub.getValue("EPUB/" + img.getAttribute("src")))
            }
        }
    }

    @Test fun novelModifiedAfterPreviewRequiresReloadAndFreshConfirmation() {
        openNovel()
        choose("1. 北岸", "TXT")
        File(directory, OfflineStore.cacheKeyOf("urn:estuary:0") + ".cache").appendText("正文已修订。")
        pickDownloads()
        awaitNode(hasText("重新读取目录"))
        assertEquals("0", Shell.run("stat -c %s $output").trim())
        row("重新读取目录").performClick()
        waitForChoices("1. 北岸")
        row("1. 北岸").assertIsOn()
        row("TXT").assertIsOn()
        for (i in 0..1) check(File(directory, OfflineStore.cacheKeyOf("urn:estuary:$i") + ".cache").delete())
        row("核对分卷预览").performClick()
        ui.waitUntilExactlyOneExists(hasText("有卷册没有可导出的正文，请调整范围。"), 30_000)
        row("缺正文 · 第1项 同名").assertIsDisplayed()
        row("选择保存位置").assertIsNotEnabled()
    }

    @After fun cleanup() {
        if (!::ep.isInitialized) return
        ui.runOnUiThread {
            ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
                .filterIsInstance<VolumeExportActivity>().forEach { it.finish() }
        }
        ui.activityRule.scenario.close()
        if (novel.exists()) novel.cleanupFixtureOnly()
        if (::directory.isInitialized && directory.exists()) directory.deleteRecursively()
        Shell.run("rm -f $output")
        loader?.let(::releaseEngineImageLoader)
        gateway.close()
    }
}
