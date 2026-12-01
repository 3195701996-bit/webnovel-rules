package com.webnovel.mobile

import android.graphics.Bitmap
import android.net.Uri
import android.content.ContentValues
import android.provider.MediaStore
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.After
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.math.abs

/** Dedicated emulator. The optional original CBL is staged in its Downloads by the acceptance run. */
@OptIn(ExperimentalTestApi::class)
class MangaReadListDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private fun node(match: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(match.description, 30_000) { ui.onAllNodes(match).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(match)
    }
    private fun click(text: String) = node(hasText(text) and isEnabled()).performClick()
    private fun row(i: Int, button: String) = node(hasText(button) and hasAnyAncestor(hasTestTag("read_list_row_$i"))).performClick()
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }

    private fun importBook(ep: EngineEndpoint, index: Int, series: String, number: Int, volume: Int, color: Int): String {
        val file = File.createTempFile("reading-list", ".cbz", ctx.cacheDir)
        try {
            ZipOutputStream(file.outputStream()).use { zip ->
                zip.putNextEntry(ZipEntry("ComicInfo.xml").apply { time = 0L })
                zip.write("<ComicInfo><Title>Atlas $index</Title><Series>$series</Series><Number>$number</Number><Volume>$volume</Volume><Year>1992</Year></ComicInfo>".toByteArray())
                zip.closeEntry()
                for (p in 1..2) {
                    zip.putNextEntry(ZipEntry("$p.png").apply { time = 0L })
                    val image = Bitmap.createBitmap(160, 240, Bitmap.Config.ARGB_8888)
                    image.eraseColor(color + p - 1)
                    assertTrue(image.compress(Bitmap.CompressFormat.PNG, 100, zip))
                    image.recycle()
                    zip.closeEntry()
                }
            }
            return runBlocking {
                uploadDocument(ctx, ep, Uri.fromFile(file), "/api/manga/import?filename=Atlas-$index.cbz").getString("key")
            }
        } finally { file.delete() }
    }

    private val documents = mutableListOf<Uri>()
    @After fun removeTestDocuments() {
        for (uri in documents) ctx.contentResolver.delete(uri, null, null)
    }
    private fun document(filename: String, xml: String): String {
        val resolver = ctx.contentResolver
        val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, filename)
            put(MediaStore.MediaColumns.MIME_TYPE, "application/octet-stream")
        }))
        documents.add(uri)
        requireNotNull(resolver.openOutputStream(uri)).use { it.write(xml.toByteArray()) }
        return requireNotNull(resolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)).use {
            check(it.moveToFirst())
            it.getString(0)
        }
    }

    private fun pick(name: String) {
        click("导入 ComicRack 清单")
        val system = InstrumentationRegistry.getInstrumentation().uiAutomation
        ui.waitUntil(10_000) { system.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        system.waitForIdle(300, 5_000)
        val visible = system.rootInActiveWindow?.findAccessibilityNodeInfosByText(name).orEmpty()
        if (visible.none { it.text?.toString() == name }) {
            ui.pickDocumentNode { it.className == "android.widget.ImageButton" && it.contentDescription?.toString() in
                setOf("Show roots", "显示根目录", "显示根文件夹") }
            system.waitForIdle(300, 5_000)
            ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
        }
        ui.pickDocumentNode { it.text?.toString() == name }
    }
    private fun artwork(color: Int) {
        val pager = node(hasTestTag("manga_pager"))
        ui.waitUntil("实际显示的归档页图", 25_000) {
            val bmp = pager.captureToImage().toPixelMap()
            val rgb = bmp[bmp.width / 2, bmp.height / 2].toArgb()
            listOf(0, 8, 16).all { abs(((rgb ushr it) and 255) - ((color ushr it) and 255)) < 6 }
        }
    }
    private fun screenshot(name: String) {
        val folder = File(ctx.getExternalFilesDir(null), "read-list-015").apply { mkdirs() }
        File(folder, "$name.png").outputStream().use {
            ui.onRoot().captureToImage().asAndroidBitmap().compress(Bitmap.CompressFormat.PNG, 100, it)
        }
    }

    @Test fun chooseExactEditionAndRecoverFromConcurrentEdit() {
        assertEquals("仅限专用模拟器", "1", Shell.run("getprop ro.kernel.qemu").trim())
        val gateway = EngineGateway(ctx)
        val name = "Harbor Twins"
        try {
            val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            val api = ReadListApi(gateway, ep.port)
            importBook(ep, 11, name, 7, 1992, 0xff593b70.toInt())
            val wanted = importBook(ep, 12, name, 7, 1992, 0xff3c617e.toInt())
            val xml = """<ReadingList><Name>Twin editions</Name><Books>
                <Book Series="$name" Number="7" Volume="1992" Year="1992"/></Books></ReadingList>"""
            val filename = document("Twins015.cbl", xml)
            ui.openCachedShelf()
            click("收藏")
            click("阅读清单")
            pick(filename)
            node(hasText("同名或卷次待确认"))
            val id = runBlocking { api.index() }.single { it.second == "Twin editions" }.first
            val before = runBlocking { api.load(id) }
            assertEquals(2, before.entries.single().candidates.size)
            fun select() {
                click("核对版本")
                node(hasText(wanted, substring = true) and hasClickAction()).performClick()
            }
            select()
            // Independent writer changes the revision after our local selection.
            runBlocking { api.save(before.copy(name = "Revised twins")) }
            click("保存顺序与版本")
            node(hasText("草稿已保留", substring = true))
            node(hasText("Atlas 12", substring = true))
            click("放弃草稿")
            click("放弃并重新加载")
            node(hasText("Revised twins"))
            select()
            ui.activityRule.scenario.recreate()
            node(hasText("保存顺序与版本"))
            click("保存顺序与版本")
            node(hasText("编辑清单"))
            val saved = runBlocking { api.load(id) }
            assertEquals(wanted, saved.entries.single().book!!.target.comic)
            assertNull(saved.position)
        } finally { gateway.close() }
    }

    @Test fun systemDocumentCrossSeriesDecodeAndReorder() {
        assertEquals("仅限专用模拟器", "1", Shell.run("getprop ro.kernel.qemu").trim())
        val gateway = EngineGateway(ctx)
        val prefs = ReaderPrefs.load(ctx)
        try {
            ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = true, wideSpreads = false))
            val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            val api = ReadListApi(gateway, ep.port)
            val real = InstrumentationRegistry.getArguments().getString("originalCbl") == "true"
            val first = if (real) "Ghost Rider" else "Harbor Survey"
            val second = if (real) "Ghost Rider/Blaze: Spirits of Vengeance" else "Harbor Soundings"
            val name = if (real) "ReadList015.cbl" else {
                val xml = """<ReadingList><Name>Harbor atlas order</Name><Books>
                    <Book Series="$first" Number="28" Volume="1990" Year="1992"/>
                    <Book Series="$second" Number="1" Volume="1992" Year="1992"/>
                    <Book Series="$first" Number="31" Volume="1990" Year="1992"/>
                    </Books></ReadingList>"""
                document("Survey015.cbl", xml)
            }
            val red = 0xff9e4b31.toInt()
            val green = 0xff347c68.toInt()
            val one = importBook(ep, 1, first, 28, 1990, red)
            val two = importBook(ep, 2, second, 1, 1992, green)
            ui.openCachedShelf()
            click("收藏")
            click("阅读清单")
            pick(name)
            node(hasText("编辑清单"))
            val id = runBlocking { api.index() }.single { it.second.contains(if (real) "Midnight Sons" else "Harbor atlas order") }.first
            fun current() = runBlocking { api.load(id) }
            val doc = current()
            val a = doc.entries[0]
            val b = doc.entries[1]
            assertEquals(listOf(one, two), doc.entries.take(2).map { it.book!!.target.comic })
            assertEquals(if (real) 4 else 1, doc.entries.count { it.status == "missing" })
            assertNull(doc.position)
            row(0, "阅读本册")
            artwork(red)
            ui.waitUntil(8_000) { current().position == a.id }
            screenshot("first-volume")
            val pages = File(ctx.filesDir, "runtime/manga/downloads/local_cbz/$two").walkTopDown()
                .filter { it.isFile && it.parentFile?.name?.startsWith("ch_") == true && it.extension == "png" }.toList()
            assertEquals(2, pages.size)
            val originals = pages.associateWith { it.readBytes() }
            try {
                // Keep the PNG signature so the local catalog can still locate the issue.
                // Coil must attempt the file and reject it before the cursor can move.
                originals.forEach { (file, bytes) -> file.writeBytes(bytes.copyOf(16)) }
                ui.tapReaderCenterAndShowControls()
                click("目录")
                click("清单下一册")
                node(hasText("第 1 页加载失败", substring = true))
                assertEquals(a.id, current().position)
            } finally { originals.forEach { (file, bytes) -> file.writeBytes(bytes) } }
            click("重试这一页")
            artwork(green)
            ui.waitUntil(8_000) { current().position == b.id }
            screenshot("second-volume")
            ui.tapReaderCenterAndShowControls()
            click("目录")
            click("清单下一册")
            node(hasText("下一册缺册", substring = true))
            click("返回清单")
            click("编辑清单")
            row(0, "下移")
            click("保存顺序与版本")
            node(hasText("编辑清单"))
            assertEquals(b.id, current().entries.first().id)
            screenshot("saved-order")
            back()
            pick(name)
            node(hasText("继续上次卷册"))
            assertEquals(1, runBlocking { api.index() }.count { it.first == id })
            assertEquals(b.id, current().position)
            click("继续上次卷册")
            artwork(green)
        } finally {
            ReaderPrefs.save(ctx, prefs)
            gateway.close()
        }
    }
}
