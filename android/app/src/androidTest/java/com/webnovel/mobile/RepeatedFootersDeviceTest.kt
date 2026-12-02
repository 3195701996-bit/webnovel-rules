package com.webnovel.mobile

import android.content.ContentValues
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.os.ParcelFileDescriptor
import android.provider.MediaStore
import android.util.Log
import android.util.Xml
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipFile
import org.xmlpull.v1.XmlPullParser

class RepeatedFootersDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val engine by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private lateinit var key: String
    private val label = "Footer142-" + UUID.randomUUID().toString().take(8)
    private val footer = "河口测绘局蓝铜版校记"
    private val oath = "我愿忠实记录每次观测"
    private val base get() = bookPath(key, "/reclean")
    private val dir get() = File(ctx.filesDir, "runtime/books/$key")

    private fun get(path: String) = runBlocking { engine.httpText(ep.port, path).parsed() }
    private fun waitNode(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 30_000) {
            ui.onAllNodes(matcher).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onAllNodes(matcher).onFirst()
    }
    private fun tap(label: String) = waitNode(hasText(label) and hasClickAction() and isEnabled()).performClick()
    private fun scroll(tag: String, matcher: SemanticsMatcher): SemanticsNodeInteraction {
        waitNode(hasTestTag(tag)).performScrollToNode(matcher)
        return waitNode(matcher and hasAnyAncestor(hasTestTag(tag)))
    }

    @Before fun create() {
        Assume.assumeTrue(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
        val source = (1..100).joinToString("\n\n") { n ->
            buildList {
                add("第${n}章 水位测量")
                if (n in 81..92) add(oath)
                add("第 $n 次测量已记入海图。")
                if (n == 93) add(footer) // identical wording inside a paragraph sequence
                add("潮位计读数为 ${n + 40} 厘米。")
                if (n <= 80) add(footer)
            }.joinToString("\n")
        }
        val metadata = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, "$label.txt")
            put(MediaStore.MediaColumns.MIME_TYPE, "text/plain")
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = requireNotNull(ctx.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, metadata))
        try {
            ctx.contentResolver.openOutputStream(uri)!!.use { it.write(source.toByteArray()) }
            key = runBlocking { (importDocument(ctx, ep, uri) as Dest.Detail).key }
        } finally { ctx.contentResolver.delete(uri, null, null) }
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(get(bookPath(key)).getString("name"))
        ui.novelTool(hasTestTag("repeated_footers")).performClick()
    }

    @After fun cleanup() {
        if (!::key.isInitialized) return
        ui.activityRule.scenario.close()
        dir.deleteRecursively()
        for (ext in listOf("txt", "epub")) Shell.run("rm -f /sdcard/Download/$label-阅读版.$ext")
        engine.close()
    }

    private fun rotate(orientation: Int, expected: Int) {
        ui.activityRule.scenario.onActivity { it.requestedOrientation = orientation }
        ui.waitUntil(15_000) { ctx.resources.configuration.orientation == expected }
    }

    private fun saveAndCheck(format: String, kept: Set<Int>) {
        if (format == "epub") waitNode(hasTestTag("reader_edition_format_epub")).performScrollTo().performClick()
        tap("生成预览")
        tap("保存阅读版")
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" }
        val path = "/sdcard/Download/$label-阅读版.$format"
        ui.waitUntil("系统目标文件已写入", 30_000) {
            (Shell.run("stat -c %s $path").trim().toLongOrNull() ?: 0) > 0
        }
        val saved = hasText("已导出 ", substring = true)
        ui.waitUntil("导出完成", 30_000) {
            runCatching { ui.onNodeWithTag("novel_detail_tools").performScrollToNode(saved) }.isSuccess
        }
        val temp = File.createTempFile("footer-export-", ".$format", ctx.cacheDir)
        try {
            ParcelFileDescriptor.AutoCloseInputStream(inst.uiAutomation.executeShellCommand("cat $path")).use { input ->
                temp.outputStream().use(input::copyTo)
            }
            val chapters: List<List<String>> = if (format == "txt") {
                val result = mutableListOf<MutableList<String>>()
                val heading = Regex("""第(\d+)章 水位测量""")
                temp.readLines().map { it.trim().removePrefix("\uFEFF") }.filter(String::isNotEmpty).forEach { line ->
                    val hit = heading.matchEntire(line)
                    if (hit != null) {
                        assertEquals(result.size + 1, hit.groupValues[1].toInt())
                        result.add(mutableListOf())
                    } else result.last().add(line)
                }
                result
            } else ZipFile(temp).use { zip -> (1..100).map { n ->
                zip.getInputStream(zip.getEntry("EPUB/chapter-$n.xhtml")).use { input ->
                    val xml = Xml.newPullParser().apply { setInput(input, "UTF-8") }
                    buildList<String> {
                        while (xml.next() != XmlPullParser.END_DOCUMENT) {
                            if (xml.eventType == XmlPullParser.START_TAG && xml.name == "p") add(xml.nextText().trim())
                        }
                    }
                }
            } }
            assertEquals(100, chapters.size)
            chapters.forEachIndexed { i, lines ->
                val n = i + 1
                assertTrue("$format chapter $n", "第 $n 次测量已记入海图。" in lines)
                assertEquals("$format footer $n", n in kept, lines.last() == footer)
                assertEquals("$format interior $n", if (n == 93) 1 else 0, lines.drop(1).dropLast(1).count { it == footer })
                assertEquals("$format oath $n", n in 81..92, lines.first() == oath)
            }
            val all = chapters.flatten()
            assertEquals(kept.size + 1, all.count { it == footer })
            assertEquals(12, all.count { it == oath })
            Log.i("RepeatedFooterQA", "$format chapters=100 edge=${kept.size} interior=1 oaths=12 bytes=${temp.length()}")
        } finally { temp.delete() }
    }

    @Test fun inspectAcrossPagesCleanExportAndRestore() = cleanExportAndRestore(keepFirstAndLast = true)

    @Test fun cleanAllEightyExportAndRestore() = cleanExportAndRestore(keepFirstAndLast = false)

    private fun cleanExportAndRestore(keepFirstAndLast: Boolean) {
        val kept = if (keepFirstAndLast) setOf(1, 80) else emptySet()
        val removed = 80 - kept.size
        val originalImport = File(dir, "original.txt").readBytes()
        val chapters = get(bookPath(key)).getJSONArray("chapters")
        assertEquals(100, chapters.length())
        val caches = (0 until chapters.length()).map { i ->
            File(dir, OfflineStore.cacheKeyOf(chapters.getJSONObject(i).getString("url")) + ".cache")
        }
        val originals = caches.map(File::readBytes)
        waitNode(hasText("已扫描 100 章，找到 2 组章首或章末重复行。"))
        tap(oath)
        waitNode(hasText("81 · 第81章 水位测量 · 章首"))
        waitNode(hasText("下文　第 81 次测量已记入海图。"))
        tap("返回")
        tap(footer)
        waitNode(hasText("1 · 第1章 水位测量 · 章末"))
        waitNode(hasText("上文　潮位计读数为 41 厘米。"))
        if (keepFirstAndLast) {
            val listing = get("$base/repeated?page=1")
            val group = listing.getJSONArray("items").getJSONObject(0).getString("id")
            val hits = "$base/repeated/$group?revision=${listing.getString("revision")}"
            val first = get("$hits&page=1").getJSONArray("items").getJSONObject(0).getString("id")
            val lastPage = get("$hits&page=1").getInt("pages")
            val lastRows = get("$hits&page=$lastPage").getJSONArray("items")
            val last = lastRows.getJSONObject(lastRows.length() - 1).getString("id")
            scroll("footer_rows", hasTestTag("footer_keep_$first")).performClick()
            tap("末页")
            scroll("footer_rows", hasTestTag("footer_keep_$last")).performClick()
            rotate(ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE, Configuration.ORIENTATION_LANDSCAPE)
        }
        tap("预览移除 $removed 处")
        if (keepFirstAndLast) rotate(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT, Configuration.ORIENTATION_PORTRAIT)
        assertTrue(caches.indices.all { originals[it].contentEquals(caches[it].readBytes()) })
        tap("确认移除 $removed 处")
        waitNode(hasText("已处理 $removed 章，移除 $removed 行。"))
        waitNode(hasText("全文 TXT 已重建"))
        val batch = get("$base/batches").getJSONArray("items").getJSONObject(0)
        assertEquals(removed, batch.getInt("chapter_count"))
        caches.forEachIndexed { i, file ->
            val expected = if (i + 1 <= 80 && i + 1 !in kept) originals[i].decodeToString().lineSequence().filter { it != footer }.joinToString("\n")
                else originals[i].decodeToString()
            assertEquals("chapter ${i + 1}", expected.trimEnd(), file.readText().trimEnd())
        }
        tap("导出阅读版 TXT / EPUB")
        saveAndCheck("txt", kept)
        ui.novelTool(hasTestTag("reader_edition_button")).performClick()
        saveAndCheck("epub", kept)
        assertArrayEquals(originalImport, File(dir, "original.txt").readBytes())
        ui.novelTool(hasTestTag("reclean_history")).performClick()
        scroll("clean_batch_list", hasTestTag("clean_batch_" + batch.getString("id"))).performClick()
        scroll("clean_batch_list", hasText("预览整批回退") and hasClickAction()).performClick()
        tap("确认回退 $removed 章")
        waitNode(hasText("本次回退 $removed 章", substring = true))
        caches.forEachIndexed { i, file -> assertArrayEquals("restored chapter ${i + 1}", originals[i], file.readBytes()) }
        assertArrayEquals(originalImport, File(dir, "original.txt").readBytes())
        Log.i("RepeatedFooterQA", "restored=$removed originalCaches=100 originalImport=identical")
    }

    @Test fun staleReviewAndUnwritableExportRequireExplicitRecovery() {
        tap(footer)
        tap("预览移除 80 处")
        val url = get(bookPath(key)).getJSONArray("chapters").getJSONObject(0).getString("url")
        val first = File(dir, OfflineStore.cacheKeyOf(url) + ".cache")
        val amended = first.readText().replace("41 厘米", "42 厘米")
        first.writeText(amended)
        tap("确认移除 80 处")
        waitNode(hasText("重新查找") and hasClickAction())
        assertEquals(amended, first.readText())
        assertEquals(0, get("$base/batches").getJSONArray("items").length())
        val protected = File(ctx.filesDir, "runtime/novel_cleaning_exceptions.json")
        val previous = protected.takeIf(File::isFile)?.readBytes()
        val recorded = previous?.let { JSONObject(it.decodeToString()) } ?: JSONObject()
        val id = MessageDigest.getInstance("SHA-256").digest(url.toByteArray()).joinToString("") { "%02x".format(it) }
        protected.writeText(recorded.put(key, JSONArray().put(id)).toString())
        try {
            finishAfterConflict(first, amended)
        } finally {
            if (previous == null) protected.delete() else protected.writeBytes(previous)
        }
    }

    private fun finishAfterConflict(first: File, amended: String) {
        tap("重新查找")
        waitNode(hasText("已扫描 99 章，找到 2 组章首或章末重复行。"))
        tap(footer)
        tap("预览移除 79 处")
        val output = File(dir, "book.txt")
        if (output.isFile) check(output.delete())
        check(output.mkdir())
        tap("确认移除 79 处")
        waitNode(hasText("全文 TXT 尚未重建"))
        assertEquals(amended, first.readText())
        tap("查看本次清洗")
        scroll("clean_batch_list", hasText("全文导出待重建", substring = true))
        check(output.delete())
        scroll("clean_batch_list", hasText("核对并重建全文导出") and hasClickAction()).performClick()
        tap("确认重建全文导出")
        ui.waitUntil(20_000) { output.isFile && footer in output.readText() && oath in output.readText() }
    }
}
