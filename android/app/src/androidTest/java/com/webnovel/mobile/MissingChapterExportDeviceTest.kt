package com.webnovel.mobile

import android.os.ParcelFileDescriptor
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipInputStream

class MissingChapterExportDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            val context = InstrumentationRegistry.getInstrumentation().targetContext
            assumeTrue(context.packageName.endsWith(".missingqa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderExport120")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx = inst.targetContext
    private val id = "missing120-" + UUID.randomUUID().toString().take(8)
    private val book = SelfTestBook(id, id)
    private val directory = File(OfflineStore.runtimeDir(ctx), "books/$id")
    private val gateway by lazy { EngineGateway(ctx) }
    private val managed by lazy { ManagedEpubs(ctx) }
    private fun url(n: Int) = "urn:export120:$n"
    private fun cache(n: Int) = File(directory, OfflineStore.cacheKeyOf(url(n)) + ".cache")

    @Before fun openBook() {
        book.create()
        val state = File(directory, "_state.json")
        val catalog = JSONArray()
        val completed = JSONArray()
        for (n in 1..71) {
            val name = if (n == 71) "推书《测试作品》" else "第${n}章"
            catalog.put(JSONObject().put("url", url(n)).put("name", name)
                .put("volume", "潮位").put("volume_id", "tide"))
            if (n != 42 && n != 70) {
                cache(n).writeText(if (n == 71) "《测试作品》\n求帮忙追读！" else "这是章节 $n 的正文。")
                completed.put(url(n))
            }
        }
        state.writeText(JSONObject(state.readText()).put("chapters", catalog).put("completed", completed)
            .put("failed", JSONObject().put(url(42), "private-fixture-detail")).toString())
        val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        ui.setContent { MaterialTheme { BookDetailScreen(gateway, ep, id, {}, { _, _, _ -> }, localCatalog = true) } }
    }

    @After fun cleanup() {
        ui.runOnUiThread {
            androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry.getInstance()
                .getActivitiesInStage(androidx.test.runner.lifecycle.Stage.RESUMED)
                .filter { it is EpubUpdateActivity || it is VolumeExportActivity }.forEach { it.finish() }
        }
        for (doc in managed.ids().filter { managed.label(it).startsWith(id) }) managed.delete(doc)
        Shell.run("rm -f /sdcard/Download/$id-阅读版.txt /sdcard/Download/$id-分卷.zip")
        gateway.close()
        book.cleanupFixtureOnly()
    }

    private fun waitNode(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 30_000) {
            ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onNode(m)
    }
    private fun button(tag: String) = waitNode(hasTestTag(tag))
    private fun option(tag: String) = button("reader_edition_$tag").performScrollTo()
    private fun edition(epub: Boolean) {
        ui.novelTool(hasTestTag("reader_edition_button")).performClick()
        if (epub) option("format_epub").performClick()
        option("omit").performClick()
        option("keep_missing").assertIsOff()
    }
    private fun preview(available: Int, placeholders: Int) {
        button("reader_edition_confirm").performClick()
        waitNode(hasText("正文 $available 章 · 缺章占位 $placeholders 项"))
    }

    private fun pickerRoot(localEpub: Boolean) {
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        if (localEpub) ui.pickDocumentNode { node ->
            node.text?.toString() == "本应用 EPUB" && generateSequence(node) { it.parent }.any {
                it.viewIdResourceName?.substringAfterLast('/') == "roots_list"
            }
        } else ui.pickDownloadsRoot()
    }
    private fun pickerSave() = ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
        it.text?.toString()?.lowercase() in setOf("save", "保存") }
    private fun downloads(suffix: String) = ParcelFileDescriptor.AutoCloseInputStream(
        inst.uiAutomation.executeShellCommand("cat /sdcard/Download/$id-$suffix")).use { it.readBytes() }

    private fun unzip(bytes: ByteArray) = ZipInputStream(bytes.inputStream()).use { zip ->
        buildMap<String, ByteArray> {
            while (true) { val entry = zip.nextEntry ?: break; put(entry.name, zip.readBytes()) }
        }
    }
    private fun epubPages(raw: ByteArray): List<String> {
        val files = unzip(raw)
        val records = JSONObject(files.getValue("META-INF/webnovel-edition.json").decodeToString()).getJSONArray("chapters")
        return List(records.length()) {
            files.getValue("EPUB/" + records.getJSONObject(it).getString("cid") + ".xhtml").decodeToString()
        }
    }
    private fun assertPlaceholders(txt: String) {
        assertTrue(txt.indexOf("这是章节 41 的正文") >= 0)
        assertTrue(txt.indexOf("这是章节 41 的正文") < txt.indexOf("本章下载失败"))
        assertTrue(txt.indexOf("本章下载失败") < txt.indexOf("这是章节 43 的正文"))
        assertTrue(txt.contains("本章尚无已下载的正文"))
        assertFalse(txt.contains("推书")); assertFalse(txt.contains("private-fixture-detail"))
    }

    @Test fun txtPreviewAndSaveAndMailConfirmation() {
        edition(false)
        preview(68, 0)
        option("keep_missing").performClick()
        button("reader_edition_confirm").assertTextContains("生成预览")
        preview(68, 2)
        button("reader_edition_confirm").performClick()
        pickerRoot(false); pickerSave()
        waitNode(hasText("已导出", substring = true))
        assertPlaceholders(downloads("阅读版.txt").decodeToString())
        edition(false)
        option("keep_missing").performClick()
        button("reader_mail_open").performScrollTo().performClick()
        ui.waitUntil("投递确认页使用所选占位选项", 30_000) {
            readerMailPage()?.let { readerMailScript(it,
                "location.search.includes('keep_missing=1') && document.body.innerText.includes('含 2 个缺章占位')") == "true" } == true
        }
    }

    @Test fun checkedEpubAndInPlaceUpdateRetainOnlyUnrepairedPlaceholder() {
        edition(true)
        option("keep_missing").performClick()
        preview(68, 2)
        option("check").performClick()
        waitNode(hasText("结构检查通过，共 70 章。"))
        button("reader_edition_confirm").performClick()
        pickerRoot(true); pickerSave()
        waitNode(hasText("已导出", substring = true))
        val doc = managed.ids().single { managed.label(it).startsWith(id) }
        val original = managed.data(doc).readBytes()
        val pages = epubPages(original)
        assertEquals(70, pages.size)
        assertTrue(pages[41].contains("本章下载失败")); assertTrue(pages[69].contains("本章尚无已下载的正文"))
        cache(42).writeText("第42章重新下载的正文。")
        edition(true)
        option("keep_missing").performClick()
        preview(69, 1)
        button("epub_update_entry").performScrollTo().performClick()
        button("epub_update_pick").performClick()
        pickerRoot(true)
        ui.pickDocumentNode { it.text?.toString() == managed.label(doc) }
        button("epub_update_confirm").performClick()
        waitNode(hasText("已更新原文档", substring = true))
        val second = managed.data(doc).readBytes()
        val updated = epubPages(second)
        assertEquals(70, updated.size)
        assertTrue(updated[41].contains("第42章重新下载的正文"))
        assertFalse(updated[41].contains("〔缺章〕"))
        assertTrue(updated[69].contains("本章尚无已下载的正文"))
        assertArrayEquals(original, ctx.contentResolver.openInputStream(managed.uri(ManagedEpubs.PREVIOUS + doc))!!.use { it.readBytes() })
        // A second update repairs the last gap and moves chapter 42 to the front.
        val stateFile = File(directory, "_state.json")
        val state = JSONObject(stateFile.readText())
        val catalog = state.getJSONArray("chapters")
        val moved = JSONArray().put(catalog.getJSONObject(41))
        for (i in 0 until catalog.length()) if (i != 41) moved.put(catalog.getJSONObject(i))
        stateFile.writeText(state.put("chapters", moved).toString())
        cache(70).writeText("最后补回的潮汐表。")
        val uri = managed.uri(doc)
        runBlocking {
            val files = EpubUpdateFiles(ctx, id, "clean=1&omit_promotions=1&keep_missing=1")
            val ep = (gateway.connect() as EngineState.Ready).endpoint
            val changes = files.preview(uri, ep)
            assertTrue(changes.reordered)
            assertEquals(listOf(UpdateRow(70, "第70章")), changes.revised)
            val staged = files.prepare(uri, changes, ep)
            try { managed.replace(uri, changes.sha, staged) } finally { staged.file.delete() }
        }
        val third = unzip(managed.data(doc).readBytes())
        val manifest = JSONObject(third.getValue("META-INF/webnovel-edition.json").decodeToString())
        val history = manifest.getJSONArray("history")
        assertEquals(2, history.length())
        fun sha(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
        assertEquals(sha(original), history.getJSONObject(0).getString("parent_sha256"))
        assertEquals(sha(second), history.getJSONObject(1).getString("parent_sha256"))
        val journal = third.getValue("EPUB/revisions.xhtml").decodeToString()
        for ((number, body) in listOf(42 to "第42章重新下载的正文", 70 to "最后补回的潮汐表")) {
            assertTrue(journal.contains("href=\"chapter-$number.xhtml\""))
            assertTrue(third.getValue("EPUB/chapter-$number.xhtml").decodeToString().contains(body))
        }
        assertEquals("chapter-42", manifest.getJSONArray("chapters").getJSONObject(0).getString("cid"))
        assertArrayEquals(second, managed.data(ManagedEpubs.PREVIOUS + doc).readBytes())
    }

    @Test fun selectedVolumeSavesBothFormatsWithMissingChapters() {
        ui.novelTool(hasText("按卷与格式导出")).performClick()
        val list = button("volume_export_list")
        fun select(label: String) {
            val target = hasText(label) and hasClickAction()
            list.performScrollToNode(target)
            ui.onNode(target).performClick()
        }
        ui.waitUntil("卷目录", 30_000) { runCatching { list.performScrollToNode(hasText("1. 潮位")) }.isSuccess }
        for (label in listOf("1. 潮位", "TXT", "EPUB", "略过已判定的推广章", "保留缺章占位", "核对分卷预览")) select(label)
        waitNode(hasText("核对分卷成品"))
        list.performScrollToNode(hasText("正文 68 章 · 缺章占位 2 项"))
        select("选择保存位置")
        pickerRoot(false); pickerSave()
        waitNode(hasText("已保存 2 个分卷文件", substring = true))
        val files = unzip(downloads("分卷.zip"))
        assertEquals(2, files.size)
        assertPlaceholders(files.filterKeys { it.endsWith(".txt") }.values.single().decodeToString())
        val pages = epubPages(files.filterKeys { it.endsWith(".epub") }.values.single())
        assertEquals(70, pages.size)
        assertTrue(pages[41].contains("本章下载失败")); assertTrue(pages[69].contains("本章尚无已下载的正文"))
    }
}
