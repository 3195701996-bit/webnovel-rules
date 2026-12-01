package com.webnovel.mobile

import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performImeAction
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertCountEquals
import androidx.compose.ui.test.isDialog
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.performScrollToIndex
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.hasTestTag
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.LargeTest
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.junit.rules.TestName
import java.io.File

/**
 * **正文净化 + 已下载内容的重新净化**（用户反馈："导出的正文里有大量广告与无意义分隔符"）。
 *
 * 用合成书（不联网、确定性）验证：
 *   1. 接口：`POST /api/books/<key>/reclean` 先 dry-run 报数字（**不动文件**），
 *      再真净化：删掉广告行/分隔线，**作者正文一字不动**，章节标题保留；
 *   2. 幂等：跑第二遍 0 改动；
 *   3. 界面：详情页有「净化正文」入口，点一下出预检数字 + 二次确认，确认后显示实测结果。
 *
 * 真实样本来自用户导出的《在美漫当心灵导师的日子》：
 *   · `【新章节更新迟缓的问题，在能换源的app上终于有了解决之道，这里下载huanyuanap】`
 *   · `小书亭app`、`言情小说吧免费阅读`
 *   · 纯 `─` 分隔线（该书导出文件里有 5014 行——旧净化清不掉，且导出文件不会自动更新）
 */
@RunWith(AndroidJUnit4::class)
@LargeTest
class TextPurifyUiTest {

    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()
    @get:Rule val testName = TestName()

    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private lateinit var gateway: EngineGateway
    private lateinit var bookDir: File
    private var metadataFixture: com.chaquo.python.PyObject? = null

    private fun metadataExec(code: String) {
        val builtins = com.chaquo.python.Python.getInstance().getModule("builtins")
        if (metadataFixture == null) metadataFixture = builtins.callAttr("dict")
        builtins.callAttr("exec", code, metadataFixture)
    }

    private val key = "自检_purify"

    private fun liveServiceConnections(): Int {
        val output = InstrumentationRegistry.getInstrumentation().uiAutomation
            .executeShellCommand("dumpsys activity services ${ctx.packageName}")
        val text = android.os.ParcelFileDescriptor.AutoCloseInputStream(output).bufferedReader().use { it.readText() }
        return Regex("""ConnectionRecord\{([0-9a-f]+)[^\n]*LocalServerService""")
            .findAll(text).map { it.groupValues[1] }.distinct().count()
    }

    private fun ev(line: String) = println("PURIFY_EVIDENCE $line")

    private fun nodes(tag: String) = rule.onAllNodesWithTag(tag).fetchSemanticsNodes().size
    private fun texts(t: String, substring: Boolean = false) =
        rule.onAllNodesWithText(t, substring = substring).fetchSemanticsNodes().size

    private fun expandNovelTools() {
        rule.waitUntil(60_000) { nodes("novel_tools_toggle") > 0 }
        if (texts("更多工具") > 0) {
            rule.onAllNodesWithTag("novel_tools_toggle")[0].performScrollTo().performClick()
        }
    }

    private fun landscape() {
        rule.activityRule.scenario.onActivity {
            it.requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
        }
        rule.waitUntil(15_000) {
            rule.activity.resources.configuration.orientation == android.content.res.Configuration.ORIENTATION_LANDSCAPE
        }
    }

    private fun rotateOpenDialog() {
        val landscape = rule.activity.resources.configuration.orientation ==
            android.content.res.Configuration.ORIENTATION_LANDSCAPE
        val expected = if (landscape) android.content.res.Configuration.ORIENTATION_PORTRAIT
            else android.content.res.Configuration.ORIENTATION_LANDSCAPE
        rule.activityRule.scenario.onActivity {
            it.requestedOrientation = if (landscape)
                android.content.pm.ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
            else android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
        }
        rule.waitUntil(15_000) { rule.activity.resources.configuration.orientation == expected }
    }

    private fun recoveryScreenshot(name: String) {
        rule.waitForIdle()
        // Compose semantics can settle before the system's rotation animation.
        // Require a quiet accessibility window before capturing rendered pixels.
        InstrumentationRegistry.getInstrumentation().uiAutomation.waitForIdle(1_000, 5_000)
        rule.waitForIdle()
        val screenshot = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
            ?: error("无法获取恢复页截图")
        try {
            val file = File(requireNotNull(ctx.externalCacheDir), "selftest-recovery-$name.png")
            file.outputStream().use { output ->
                assertTrue(screenshot.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, output))
            }
            ev("recovery screenshot=${file.absolutePath}")
        } finally { screenshot.recycle() }
    }

    private val adLine = "【新章节更新迟缓的问题，在能换源的app上终于有了解决之道，" +
        "这里下载huanyuanap】"

    @Before
    fun setUp() {
        val descriptor = InstrumentationRegistry.getInstrumentation().uiAutomation
            .executeShellCommand("getprop ro.kernel.qemu")
        val qemu = android.os.ParcelFileDescriptor.AutoCloseInputStream(descriptor)
            .bufferedReader().use { it.readText().trim() }
        assertTrue("合成净化测试只能运行于专用模拟器", qemu == "1")
        val booksDir = File(ctx.filesDir, "runtime/books")
        bookDir = File(booksDir, key)
        bookDir.deleteRecursively()
        require(bookDir.mkdirs()) { "无法创建合成书目录：$bookDir" }
        val promotionFixture = testName.methodName in setOf("ui_promotionReviewCanBeCancelledWithoutWriting",
            "ui_readerEditionPreviewInvalidatesOptionsAndStreamsWithoutCacheWrites")
        File(bookDir, "_state.json").writeText(
            JSONObject().apply {
                put("book", JSONObject().apply {
                    put("name", BOOK_NAME); put("author", "自检")
                    put("source_uid", "selftest")
                    put("book_url", "https://selftest.invalid/purify/")
                })
                put("chapters", JSONArray().apply {
                    put(JSONObject().put("name", "第一章 干净").put("url", URL1))
                    put(JSONObject().put("name", if (promotionFixture) "推书《测试作品》" else "第二章 有广告")
                        .put("url", URL2))
                })
                put("completed", JSONArray().put(URL1).put(URL2))
                put("failed", JSONObject())
                put("updated_at", "2026-01-01T00:00:00")
            }.toString(), Charsets.UTF_8)
        // 第 1 章：干净（不该被改写）；第 2 章：带广告 + 分隔线 + 作者正文（必须保留）
        File(bookDir, cacheKeyOf(URL1) + ".cache")
            .writeText("第一章 干净\n\n这一章本来就是干净的，净化不该动它。", Charsets.UTF_8)
        File(bookDir, cacheKeyOf(URL2) + ".cache")
            .writeText(
                "第二章 有广告\n\n正文第一段，正常内容。\n" +
                    "─".repeat(30) + "\n" + adLine + "\n小书亭app\n" +
                    "全都给我去下国家反诈APP！！！\n他打开了那个app看了看。\n",
                Charsets.UTF_8)
        if (promotionFixture) {
            File(bookDir, cacheKeyOf(URL2) + ".cache")
                .writeText("推书《测试作品》\n\n《测试作品》\n求帮忙追读！", Charsets.UTF_8)
        }
        val thousand = testName.methodName == "ui_filterThousandCandidatesWithoutChangingTheBook"
        if (thousand || testName.methodName in setOf("ui_longRecoverySelectionPreviewCancelPreservesFiles",
                "ui_recoverySurvivesRotationAndRepeatedOpenWithoutWriting")) {
            val state = JSONObject(File(bookDir, "_state.json").readText())
            val chapters = JSONArray()
            val completed = JSONArray()
            for (index in 1..(if (thousand) 1000 else 100)) {
                val url = "https://selftest.invalid/purify/long/$index"
                chapters.put(JSONObject().put("name", "第${index}章 长目录测试").put("url", url))
                completed.put(url)
                val story = if (thousand) (1..20).joinToString("\n") { "第${index}章第${it}段，故事里的人继续寻找前面的路。" } else "剧情正文${index}。"
                File(bookDir, cacheKeyOf(url) + ".cache").writeText("第${index}章 长目录测试\n\n$story\n$adLine\n")
            }
            state.put("chapters", chapters).put("completed", completed)
            File(bookDir, "_state.json").writeText(state.toString())
        }

        gateway = EngineGateway(ctx)
        val st = runBlocking { gateway.connect() }
        assertTrue("引擎未就绪：$st", st is EngineState.Ready)
    }

    @After
    fun tearDown() {
        if (::gateway.isInitialized) gateway.close()
        if (metadataFixture != null) {
            metadataExec("api.get_by_uid = original_source\napi.SourceCrawler = original_crawler")
            metadataFixture = null
        }
        if (!::bookDir.isInitialized) return
        bookDir.deleteRecursively()
        File(ctx.filesDir, "runtime/trash").listFiles()
            ?.filter { it.name.startsWith(key) }?.forEach { it.deleteRecursively() }
        assertFalse("合成书目录未清理干净", bookDir.exists())
    }

    @Test
    fun api_dryRunThenPurify_keepsAuthorText() = runBlocking {
        val ep = gateway.currentEndpoint()!!
        val p2 = File(bookDir, cacheKeyOf(URL2) + ".cache")
        val before = p2.readText(Charsets.UTF_8)

        // 1) dry-run：报数字、不动文件
        val dry = gateway.httpPost(ep.port, "/api/books/$key/reclean?dry_run=1")
        assertTrue("dry-run 应 200：HTTP ${dry.code}", dry.ok)
        val d = JSONObject(dry.body)
        assertTrue("应标 dry_run", d.optBoolean("dry_run"))
        assertEquals("两章里只有第 2 章需要净化", 1, d.optInt("changed"))
        assertEquals("干净的第 1 章不该被改写", 1, d.optInt("already_clean"))
        assertTrue("必须报告删了几行垃圾：${d.optInt("removed_lines")}", d.optInt("removed_lines") >= 3)
        assertTrue("必须有样例供用户核对", d.optJSONArray("samples")!!.length() > 0)
        assertEquals("dry-run 不许改文件", before, p2.readText(Charsets.UTF_8))
        ev("预检：changed=${d.optInt("changed")} lines=${d.optInt("removed_lines")} " +
            "chars=${d.optInt("removed_chars")} 样例=${d.optJSONArray("samples")}")

        // 2) 真净化
        val run = gateway.httpPost(ep.port, "/api/books/$key/reclean", "{\"dry_run\":false}")
        assertTrue("净化应 200：HTTP ${run.code} ${run.body.take(80)}", run.ok)
        val r = JSONObject(run.body)
        assertFalse("不是 dry-run", r.optBoolean("dry_run"))
        assertEquals(1, r.optInt("changed"))
        val after = p2.readText(Charsets.UTF_8)
        assertFalse("广告行必须删掉", after.contains("huanyuanap"))
        assertFalse("无意义分隔线必须删掉", after.contains("─"))
        assertFalse("App 名广告行必须删掉", after.contains("小书亭"))
        assertTrue("正文段落必须保留", after.contains("正文第一段，正常内容。"))
        assertTrue("作者原话必须保留（含 APP 字样）", after.contains("全都给我去下国家反诈APP！！！"))
        assertTrue("正文里的 app 字样必须保留", after.contains("他打开了那个app看了看。"))
        assertTrue("章节标题必须保留", after.startsWith("第二章 有广告"))
        ev("净化后：${after.length} 字（原 ${before.length} 字）；广告/分隔线已清，作者正文保留")

        // 3) 幂等
        val again = JSONObject(
            gateway.httpPost(ep.port, "/api/books/$key/reclean?dry_run=1").body)
        assertEquals("跑第二遍必须 0 改动", 0, again.optInt("changed"))
        assertEquals(0, again.optInt("removed_lines"))
        ev("幂等：第二遍 changed=0")
        Unit
    }

    @Test
    fun localDocumentImportsAndExportsEpubOnDevice() = runBlocking {
        org.junit.Assume.assumeTrue(android.os.Build.VERSION.SDK_INT >= 29)
        val resolver = ctx.contentResolver
        val ep = gateway.currentEndpoint()!!
        val marker = java.util.UUID.randomUUID().toString()
        val meta = android.content.ContentValues().apply {
            put(android.provider.MediaStore.MediaColumns.DISPLAY_NAME, "本地导入测试-$marker.txt")
            put(android.provider.MediaStore.MediaColumns.MIME_TYPE, "text/plain")
            put(android.provider.MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = requireNotNull(resolver.insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, meta))
        val dest = File(ctx.cacheDir, "export-$marker.epub")
        var imported: String? = null
        try {
            requireNotNull(resolver.openOutputStream(uri)).use { stream ->
                stream.write("第一章 起点\n本地样本 $marker\n番外：终篇\n星空。".toByteArray(charset("GB18030")))
            }
            val importedDest = importDocument(ctx, ep, uri) as Dest.Detail
            val book = importedDest.key
            imported = book
            assertEquals(importedDest, importDocument(ctx, ep, uri))
            val detail = JSONObject(gateway.httpText(ep.port, "/api/books/$book").body)
            assertTrue(detail.getBoolean("local_import"))
            assertEquals(2, detail.getInt("done"))
            val base = "/api/books/$book/epub"
            val revision = JSONObject(gateway.httpText(ep.port, "$base/preview").body).getString("revision")
            Export.streamToUri(ctx, ep.port, ep.token, "$base?revision=$revision", android.net.Uri.fromFile(dest))
            java.util.zip.ZipFile(dest).use { zip ->
                val nav = zip.getInputStream(zip.getEntry("EPUB/nav.xhtml")).bufferedReader().use { it.readText() }
                assertTrue(nav.contains("终篇"))
                val first = zip.getInputStream(zip.getEntry("EPUB/chapter-1.xhtml")).bufferedReader().use { it.readText() }
                assertTrue(first.contains(marker))
            }
        } finally {
            resolver.delete(uri, null, null)
            dest.delete()
            imported?.let { File(ctx.filesDir, "runtime/books/$it").deleteRecursively() }
        }
        Unit
    }

    @Test
    fun downloadedNovelCanSaveItsSourceCoverFromPreview() {
        check(ctx.packageName.endsWith(".inboxqa"))
        val metadata = File(bookDir, "_state.json")
        val state = JSONObject(metadata.readText())
        state.getJSONObject("book").put("cover", "https://example.invalid/jacket.png")
        metadata.writeText(state.toString())
        val builtins = com.chaquo.python.Python.getInstance().getModule("builtins")
        val globals = builtins.callAttr("dict")
        builtins.callAttr("exec", """
from io import BytesIO
from PIL import Image
import engine.novel_cover as covers
fetch = covers._fetch
calls = []
def sample(url):
    assert url == 'https://example.invalid/jacket.png'
    calls.append(url)
    output = BytesIO()
    Image.new('RGB', (8, 12), 'blue').save(output, 'PNG')
    return output.getvalue()
covers._fetch = sample
        """.trimIndent(), globals)
        try {
            rule.openCachedShelf()
            rule.waitUntil(60_000) { texts(BOOK_NAME) > 0 }
            rule.onAllNodesWithText(BOOK_NAME)[0].performScrollTo().performClick()
            expandNovelTools()
            rule.onNodeWithTag("reader_edition_button").performScrollTo().performClick()
            rule.onNodeWithTag("reader_edition_format_epub").performScrollTo().performClick()
            rule.onNodeWithTag("reader_edition_confirm").performClick()
            rule.waitUntil(20_000) { texts("下载书源封面") > 0 }
            rule.onAllNodesWithText("下载书源封面")[0].performScrollTo().performClick()
            rule.waitUntil(20_000) { texts("含原书封面 · 正文插图 0 处 · 图像文件 1 个") > 0 }
            assertEquals("1", builtins.callAttr("eval", "len(calls)", globals).toString())
        } finally {
            builtins.callAttr("exec", "covers._fetch = fetch", globals)
        }
    }

    @Test
    fun importedEpubCoverAppearsInPreviewAndSavedPackage() {
        check(ctx.packageName.endsWith(".inboxqa"))
        val resolver = ctx.contentResolver
        val title = "封面验收-" + java.util.UUID.randomUUID()
        val meta = android.content.ContentValues().apply {
            put(android.provider.MediaStore.MediaColumns.DISPLAY_NAME, "$title.epub")
            put(android.provider.MediaStore.MediaColumns.MIME_TYPE, "application/epub+zip")
            put(android.provider.MediaStore.MediaColumns.IS_PENDING, 1)
        }
        val uri = requireNotNull(resolver.insert(android.provider.MediaStore.Downloads.EXTERNAL_CONTENT_URI, meta))
        val image = java.io.ByteArrayOutputStream().use { bytes ->
            val bitmap = android.graphics.Bitmap.createBitmap(8, 12, android.graphics.Bitmap.Config.ARGB_8888)
            try {
                bitmap.eraseColor(android.graphics.Color.BLUE)
                check(bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, bytes))
            } finally { bitmap.recycle() }
            bytes.toByteArray()
        }
        val dest = File(ctx.cacheDir, "$title.epub")
        var book: String? = null
        try {
            java.util.zip.ZipOutputStream(requireNotNull(resolver.openOutputStream(uri))).use { archive ->
                fun entry(path: String, data: ByteArray) {
                    archive.putNextEntry(java.util.zip.ZipEntry(path))
                    archive.write(data)
                    archive.closeEntry()
                }
                entry("META-INF/container.xml", """<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>""".toByteArray())
                entry("book.opf", """<package><metadata><title>$title</title></metadata><manifest>
                    <item id="c" href="cover.png" media-type="image/png" properties="cover-image"/>
                    <item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>
                    </manifest><spine><itemref idref="a"/></spine></package>""".toByteArray())
                val encoded = android.util.Base64.encodeToString(image, android.util.Base64.NO_WRAP)
                entry("a.xhtml", """<html><body><p>蓝色的海。</p><img src="data:image/png;base64,$encoded" alt="海"/>
                    <img src="https://example.invalid/shore.png" alt="海岸"/></body></html>""".toByteArray())
                entry("cover.png", image)
            }
            val ep = requireNotNull(gateway.currentEndpoint())
            val imported = runBlocking { importDocument(ctx, ep, uri) } as Dest.Detail
            book = imported.key
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            rule.waitUntil(60_000) { texts(title) > 0 }
            rule.onAllNodesWithText(title)[0].performScrollTo().performClick()
            expandNovelTools()
            rule.onNodeWithTag("reader_edition_button").performScrollTo().performClick()
            rule.onNodeWithTag("reader_edition_format_epub").performScrollTo().performClick()
            rule.onNodeWithTag("reader_edition_confirm").performClick()
            rule.waitUntil(30_000) { texts("含原书封面 · 正文插图 1 处 · 图像文件 1 个") > 0 }
            rule.waitUntil(5_000) { texts("另有 1 处插图仅保留文字说明。") > 0 }
            val path = "/api/books/$book/epub"
            val revision = JSONObject(runBlocking { gateway.httpText(ep.port, "$path/preview") }.body).getString("revision")
            runBlocking { Export.streamToUri(ctx, ep.port, ep.token, "$path?revision=$revision", android.net.Uri.fromFile(dest)) }
            java.util.zip.ZipFile(dest).use { archive ->
                val opf = archive.getInputStream(archive.getEntry("EPUB/package.opf")).use {
                    javax.xml.parsers.DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(it)
                }
                val items = opf.getElementsByTagName("item")
                val cover = (0 until items.length).map { items.item(it) as org.w3c.dom.Element }
                    .single { it.getAttribute("properties") == "cover-image" }.getAttribute("href")
                val raw = archive.getInputStream(archive.getEntry("EPUB/$cover")).use { it.readBytes() }
                assertTrue(image.contentEquals(raw))
                val decoded = android.graphics.BitmapFactory.decodeByteArray(raw, 0, raw.size)
                try { assertEquals(android.graphics.Color.BLUE, decoded.getPixel(0, 0)) } finally { decoded.recycle() }
            }
        } finally {
            dest.delete()
            resolver.delete(uri, null, null)
            book?.let { File(ctx.filesDir, "runtime/books/$it").deleteRecursively() }
        }
    }

    @Test
    fun verticalEpubSavesThroughSystemPicker() {
        val title = "QA-vertical-" + System.currentTimeMillis()
        val stateFile = File(bookDir, "_state.json")
        val state = JSONObject(stateFile.readText())
        state.getJSONObject("book").put("name", title).put("language", "ja")
        stateFile.writeText(state.toString())
        File(bookDir, cacheKeyOf(URL1) + ".cache").writeText("今日は12月。本文の終わり。")
        val outputPath = "/sdcard/Download/$title-阅读版.epub"
        val temp = File(ctx.cacheDir, "$title.epub")
        try {
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            rule.waitUntil(60_000) { texts(title) > 0 }
            rule.onAllNodesWithText(title)[0].performScrollTo().performClick()
            expandNovelTools()
            rule.onNodeWithTag("reader_edition_button").performScrollTo().performClick()
            assertEquals(0, nodes("reader_edition_vertical"))
            rule.onNodeWithTag("reader_edition_format_epub").performScrollTo().performClick()
            rule.onNodeWithTag("reader_edition_confirm").performClick()
            rule.waitUntil(30_000) { texts("保存阅读版") > 0 }
            rule.onNodeWithTag("reader_edition_vertical").performScrollTo().performClick()
            assertEquals(0, texts("保存阅读版"))
            rule.onNodeWithTag("reader_edition_confirm").performClick()
            rule.waitUntil(30_000) { texts("保存阅读版") > 0 }
            rule.onNodeWithTag("reader_edition_confirm").performClick()
            rule.pickDocumentNode { it.viewIdResourceName == "android:id/button1" }
            rule.waitUntil(30_000) { texts("已导出 ", substring = true) > 0 }
            val descriptor = InstrumentationRegistry.getInstrumentation().uiAutomation
                .executeShellCommand("cat $outputPath")
            android.os.ParcelFileDescriptor.AutoCloseInputStream(descriptor).use { input ->
                temp.outputStream().use { output -> input.copyTo(output) }
            }
            java.util.zip.ZipFile(temp).use { zip ->
                fun entry(name: String) = zip.getInputStream(zip.getEntry("EPUB/$name"))
                    .bufferedReader().use { it.readText() }
                assertTrue(entry("package.opf").contains("page-progression-direction=\"rtl\""))
                assertTrue(entry("vertical.css").contains("writing-mode: vertical-rl"))
                assertTrue(entry("chapter-1.xhtml").contains("class=\"tcy\">12</span>月"))
            }
        } finally {
            temp.delete()
            Shell.run("rm -f $outputPath")
        }
    }

    @Test
    fun ui_readerEditionPreviewInvalidatesOptionsAndStreamsWithoutCacheWrites() {
        val cache = File(bookDir, cacheKeyOf(URL2) + ".cache")
        val before = cache.readBytes()
        rule.openCachedShelf()
        rule.waitUntil(60_000) { texts(BOOK_NAME) > 0 }
        rule.onAllNodesWithText(BOOK_NAME)[0].performScrollTo().performClick()
        expandNovelTools()
        rule.waitUntil(60_000) { nodes("reader_edition_button") > 0 }
        landscape()
        rule.waitUntil(60_000) { nodes("reader_edition_button") > 0 }
        rule.onAllNodesWithTag("reader_edition_button")[0].performScrollTo().performClick()
        rule.onAllNodesWithTag("reader_edition_confirm")[0].assertIsDisplayed()
        rule.onAllNodesWithTag("reader_edition_cancel")[0].assertIsDisplayed()
        rule.onAllNodesWithTag("reader_edition_confirm")[0].performClick()
        rule.waitUntil(20_000) { texts("将导出 2 章", substring = true) > 0 }
        rule.onAllNodesWithTag("reader_edition_omit")[0].performScrollTo().performClick()
        rule.waitUntil(5_000) { texts("选项已变更", substring = true) > 0 }
        assertEquals(0, texts("保存阅读版"))
        rule.onAllNodesWithTag("reader_edition_confirm")[0].performClick()
        rule.waitUntil(20_000) { texts("将导出 1 章 · 排除 1 项", substring = true) > 0 }
        rule.onAllNodesWithTag("reader_edition_clean")[0].performScrollTo().performClick()
        rule.waitUntil(5_000) { texts("选项已变更", substring = true) > 0 }
        rule.onAllNodesWithTag("reader_edition_confirm")[0].performClick()
        rule.waitUntil(20_000) { texts("将导出 1 章 · 排除 1 项", substring = true) > 0 }
        rotateOpenDialog()
        rule.waitUntil(20_000) { nodes("reader_edition_confirm") > 0 }
        rule.onAllNodesWithTag("reader_edition_omit")[0].performScrollTo().assertIsOn()
        rule.onAllNodesWithTag("reader_edition_clean")[0].performScrollTo().assertIsOff()
        assertEquals("旋转后必须重新校验导出预览", 0, texts("保存阅读版"))
        rule.onAllNodesWithTag("reader_edition_confirm")[0].performClick()
        rule.waitUntil(20_000) { texts("将导出 1 章 · 排除 1 项", substring = true) > 0 }
        assertTrue(before.contentEquals(cache.readBytes()))
        val ep = gateway.currentEndpoint()!!
        val preview = runBlocking { gateway.httpText(ep.port, "/api/books/$key/txt/preview?clean=1&omit_promotions=1") }
        val revision = JSONObject(preview.body).getString("revision")
        val path = "/api/books/$key/txt?layout=reader&clean=1&omit_promotions=1&revision=$revision"
        val output = File(ctx.cacheDir, "reader_edition_selftest.txt")
        try {
            val uri = android.net.Uri.fromFile(output)
            runBlocking { Export.streamToUri(ctx, ep.port, ep.token, path, uri) }
            val exported = output.readBytes()
            assertTrue(output.readText().startsWith("第1章 干净"))
            assertFalse(output.readText().contains("推书"))
            assertTrue(before.contentEquals(cache.readBytes()))
            cache.appendText("\n后续修改。")
            val stale = runCatching { runBlocking { Export.streamToUri(ctx, ep.port, ep.token, path, uri) } }
            assertTrue("旧预览必须拒绝", stale.isFailure)
            assertTrue("HTTP409不能截断目标文件", exported.contentEquals(output.readBytes()))
        } finally { output.delete() }
    }

    @Test
    fun ui_metadataPreviewCancelStaleAndConfirmPreserveCatalog() {
        metadataExec("""
import server.novel_api as api
from types import SimpleNamespace
original_source = api.get_by_uid
original_crawler = api.SourceCrawler
def fixture_source(uid):
    return {'uid': 'selftest', 'bookSourceUrl': 'https://selftest.invalid'} if uid == 'selftest' else original_source(uid)
def fixture_crawler(source):
    if source.get('uid') == 'selftest':
        return SimpleNamespace(get_book=lambda *a, **k: SimpleNamespace(name='已确认测试书名', author='已确认作者'))
    return original_crawler(source)
api.get_by_uid = fixture_source
api.SourceCrawler = fixture_crawler
""".trimIndent())
        val original = bookDir.listFiles()!!.filter { it.isFile }.associate { it.name to it.readBytes().toList() }
        rule.openCachedShelf()
        rule.waitUntil(60_000) { texts(BOOK_NAME) > 0 }
        rule.onAllNodesWithText(BOOK_NAME)[0].performScrollTo().performClick()
        rule.waitUntil(30_000) { texts("查看完整目录") > 0 }
        rule.onAllNodesWithText("查看完整目录")[0].performClick()
        expandNovelTools()
        rule.waitUntil(60_000) { nodes("novel_metadata_button") > 0 }
        fun openAndPreview() {
            rule.onAllNodesWithTag("novel_metadata_button")[0].performScrollTo().performClick()
            rule.onAllNodesWithTag("novel_metadata_confirm")[0].performClick()
            rule.waitUntil(20_000) { texts("确认修改") > 0 }
        }
        openAndPreview()
        rotateOpenDialog()
        rule.waitUntil(20_000) { nodes("novel_metadata_confirm") > 0 }
        assertEquals("旋转不能保留旧书名修改授权", 0, texts("确认修改"))
        assertFalse("旋转不得自动提交元数据", File(bookDir, "_metadata.json").exists())
        rule.onAllNodesWithTag("novel_metadata_confirm")[0].performClick()
        rule.waitUntil(20_000) { texts("确认修改") > 0 }
        rule.onAllNodesWithTag("novel_metadata_cancel")[0].performClick()
        assertEquals(original, bookDir.listFiles()!!.filter { it.isFile }.associate { it.name to it.readBytes().toList() })
        openAndPreview()
        File(bookDir, "_state.json").appendText(" ")
        rule.onAllNodesWithTag("novel_metadata_confirm")[0].performClick()
        rule.waitUntil(20_000) { texts("HTTP 409", substring = true) > 0 }
        assertFalse(File(bookDir, "_metadata.json").exists())
        val afterChange = bookDir.listFiles()!!.filter { it.isFile }.associate { it.name to it.readBytes().toList() }
        rule.onAllNodesWithTag("novel_metadata_confirm")[0].performClick()
        rule.waitUntil(20_000) { texts("确认修改") > 0 }
        rule.onAllNodesWithTag("novel_metadata_confirm")[0].performClick()
        rule.waitUntil(20_000) { nodes("novel_metadata_cancel") == 0 && texts("已确认测试书名") > 0 }
        assertEquals(afterChange, bookDir.listFiles()!!.filter { it.isFile && it.name != "_metadata.json" }.associate { it.name to it.readBytes().toList() })
        assertEquals("已确认测试书名", JSONObject(File(bookDir, "_metadata.json").readText()).getJSONObject("metadata").getString("name"))
        assertEquals("已确认测试书名", OfflineStore.novelsFrom(OfflineStore.runtimeDir(ctx)).first { it.key == key }.name)
    }

    @Test
    fun ui_recoverySurvivesRotationAndRepeatedOpenWithoutWriting() {
        val ep = gateway.currentEndpoint()!!
        val cleaned = runBlocking {
            gateway.httpPost(ep.port, "/api/books/$key/reclean", "{\"dry_run\":false}")
        }
        assertTrue(cleaned.ok)
        val before = bookDir.walkTopDown().filter { it.isFile }
            .associate { it.relativeTo(bookDir).path to it.readBytes() }
        rule.openCachedShelf()
        rule.waitUntil(60_000) { texts(BOOK_NAME) > 0 }
        rule.onAllNodesWithText(BOOK_NAME)[0].performScrollTo().performClick()
        expandNovelTools()
        rule.activityRule.scenario.onActivity {
            it.requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
        }
        rule.waitUntil(15_000) {
            rule.activity.resources.configuration.orientation == android.content.res.Configuration.ORIENTATION_PORTRAIT
        }
        rule.waitUntil(20_000) { nodes("novel_recovery_button") > 0 }
        val initialBindings = liveServiceConnections()
        assertTrue(initialBindings > 0)
        repeat(6) { cycle ->
            ev("recovery rotation cycle=$cycle opening")
            val opener = rule.onAllNodesWithTag("novel_recovery_button")[0].performScrollTo().assertIsDisplayed()
            val openerTop = opener.getUnclippedBoundsInRoot().top.value
            opener.performClick()
            // Rotate immediately after opening, not only after the async listing is idle.
            rule.activityRule.scenario.onActivity {
                it.requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
            }
            rule.waitUntil(15_000) {
                rule.activity.resources.configuration.orientation == android.content.res.Configuration.ORIENTATION_LANDSCAPE
            }
            try {
                rule.waitUntil(20_000) { texts("请选择需要恢复的存档。") > 0 }
            } catch (failure: androidx.compose.ui.test.ComposeTimeoutException) {
                val visible = rule.onAllNodesWithTag("novel_recovery_status").fetchSemanticsNodes().map {
                    it.config[androidx.compose.ui.semantics.SemanticsProperties.Text].joinToString()
                }
                throw AssertionError("旋转后未恢复选择页。状态=$visible 详情页=${nodes("book_detail_list")}，第 ${cycle+1} 轮", failure)
            }
            rule.onNodeWithTag("novel_recovery_screen").assertIsDisplayed()
            rule.onAllNodes(isDialog()).assertCountEquals(0)
            rule.onAllNodesWithTag("book_detail_list").assertCountEquals(0)
            rule.onAllNodesWithTag("novel_recovery_select_all")[0].performScrollTo().performClick()
            rule.waitUntil(5_000) { texts("预览恢复（100）") > 0 }
            rule.onAllNodesWithTag("novel_recovery_confirm")[0].assertIsDisplayed().performClick()
            rule.waitUntil(20_000) { texts("确认恢复") > 0 }
            if (cycle == 0) recoveryScreenshot("landscape")
            // Selection survives a second recreation, but a write must still need
            // a fresh dry-run. This test never confirms restoration of any archive.
            rule.activityRule.scenario.onActivity {
                it.requestedOrientation = android.content.pm.ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
            }
            rule.waitUntil(15_000) {
                rule.activity.resources.configuration.orientation == android.content.res.Configuration.ORIENTATION_PORTRAIT
            }
            try {
                rule.waitUntil(20_000) { texts("请选择需要恢复的存档。") > 0 }
            } catch (failure: androidx.compose.ui.test.ComposeTimeoutException) {
                val visible = rule.onAllNodesWithTag("novel_recovery_status").fetchSemanticsNodes().map {
                    it.config[androidx.compose.ui.semantics.SemanticsProperties.Text].joinToString()
                }
                throw AssertionError("旋转后未恢复选择页。状态=$visible 详情页=${nodes("book_detail_list")}，第 ${cycle+1} 轮", failure)
            }
            rule.waitUntil(5_000) { texts("预览恢复（100）") > 0 }
            assertEquals("旋转不能恢复旧预览的写入授权", 0, texts("确认恢复"))
            if (cycle == 0) recoveryScreenshot("portrait")
            rule.onAllNodesWithTag("novel_recovery_list")[0].performScrollToIndex(100)
            rule.onAllNodesWithTag("novel_recovery_confirm")[0].assertIsDisplayed()
            if (cycle == 5) {
                rule.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
            } else rule.onAllNodesWithTag("novel_recovery_close")[0].assertIsDisplayed().performClick()
            rule.waitUntil(5_000) { nodes("novel_recovery_close") == 0 }
            rule.onNodeWithTag("book_detail_list").assertIsDisplayed()
            val returnedOpener = rule.onAllNodesWithTag("novel_recovery_button")[0].assertIsDisplayed()
            assertTrue("关闭管理页应保留详情滚动位置", kotlin.math.abs(
                returnedOpener.getUnclippedBoundsInRoot().top.value - openerTop) < 2f)
            ev("recovery rotation cycle=$cycle closed")
        }
        val after = bookDir.walkTopDown().filter { it.isFile }
            .associate { it.relativeTo(bookDir).path to it.readBytes() }
        assertEquals(before.keys, after.keys)
        before.forEach { (name, bytes) ->
            assertTrue("旋转与取消不得改写$name", bytes.contentEquals(after.getValue(name)))
        }
        val finalBindings = liveServiceConnections()
        assertTrue("横竖屏重建后服务连接从 $initialBindings 增至 $finalBindings", finalBindings <= initialBindings)
    }

    @Test
    fun ui_longRecoverySelectionPreviewCancelPreservesFiles() {
        val ep = gateway.currentEndpoint()!!
        val cleaned = runBlocking { gateway.httpPost(ep.port, "/api/books/$key/reclean", "{\"dry_run\":false}") }
        assertTrue(cleaned.ok)
        val listing = JSONObject(runBlocking { gateway.httpText(ep.port, "/api/books/$key/reclean/recovery") }.body)
        assertEquals(100, listing.getInt("count"))
        val lastId = listing.getJSONArray("items").getJSONObject(99).getString("id")
        val before = bookDir.walkTopDown().filter { it.isFile }.associate { it.relativeTo(bookDir).path to it.readBytes() }
        rule.openCachedShelf()
        rule.waitUntil(60_000) { texts(BOOK_NAME) > 0 }
        rule.onAllNodesWithText(BOOK_NAME)[0].performScrollTo().performClick()
        expandNovelTools()
        rule.waitUntil(60_000) { nodes("novel_recovery_button") > 0 }
        landscape()
        rule.waitUntil(60_000) { nodes("novel_recovery_button") > 0 }
        rule.onAllNodesWithTag("novel_recovery_button")[0].performScrollTo().performClick()
        rule.waitUntil(20_000) { nodes("novel_recovery_select_all") > 0 }
        // The control is composed while the HTTP listing is still loading and disabled.
        // Wait for successful data readiness, not merely the presence of the button.
        rule.waitUntil(20_000) { texts("请选择需要恢复的存档。") > 0 }
        rule.onAllNodesWithTag("novel_recovery_select_all")[0].performScrollTo().performClick()
        rule.waitUntil(5_000) { texts("预览恢复（100）") > 0 }
        rule.onAllNodesWithTag("novel_recovery_list")[0].performScrollToIndex(100)
        rule.onAllNodesWithTag("novel_recovery_pick_$lastId")[0].assertIsDisplayed()
        rule.onAllNodesWithTag("novel_recovery_confirm")[0].assertIsDisplayed().performClick()
        rule.waitUntil(20_000) { texts("确认恢复") > 0 }
        rule.onAllNodesWithTag("novel_recovery_close")[0].assertIsDisplayed().performClick()
        rule.waitUntil(5_000) { nodes("novel_recovery_close") == 0 }
        val after = bookDir.walkTopDown().filter { it.isFile }.associate { it.relativeTo(bookDir).path to it.readBytes() }
        assertEquals(before.keys, after.keys)
        before.forEach { (name, bytes) -> assertTrue("取消预览不得改写$name", bytes.contentEquals(after.getValue(name))) }
    }

    @Test
    fun ui_cleanThenRestoreOriginalWithExplicitPreview() {
        val cache = File(bookDir, cacheKeyOf(URL2) + ".cache")
        val original = cache.readBytes()
        val ep = gateway.currentEndpoint()!!
        runBlocking { gateway.httpPost(ep.port, "/api/books/$key/reclean", "{\"dry_run\":false}") }
        val cleaned = cache.readBytes()
        assertFalse(original.contentEquals(cleaned))
        val listing = runBlocking { gateway.httpText(ep.port, "/api/books/$key/reclean/recovery") }
        val identity = JSONObject(listing.body).getJSONArray("items").getJSONObject(0).getString("id")
        rule.openCachedShelf()
        rule.waitUntil(60_000) { texts(BOOK_NAME) > 0 }
        rule.onAllNodesWithText(BOOK_NAME)[0].performScrollTo().performClick()
        expandNovelTools()
        rule.waitUntil(60_000) { nodes("novel_recovery_button") > 0 }
        landscape()
        rule.waitUntil(60_000) { nodes("novel_recovery_button") > 0 }
        rule.onAllNodesWithTag("novel_recovery_button")[0].performScrollTo().performClick()
        rule.waitUntil(20_000) { texts("本地存档 1 项", substring = true) > 0 }
        rule.onNodeWithTag("novel_recovery_list").performScrollToNode(hasTestTag("novel_recovery_pick_$identity"))
        rule.onAllNodesWithTag("novel_recovery_confirm")[0].assertIsDisplayed()
        rule.onAllNodesWithTag("novel_recovery_close")[0].assertIsDisplayed()
        rule.waitUntil(10_000) { texts("请选择需要恢复的存档。") > 0 }
        val pick = rule.onAllNodesWithTag("novel_recovery_pick_$identity")[0].performScrollTo()
        pick.assertIsEnabled().assertIsDisplayed().performClick()
        rule.waitUntil(5_000) { texts("预览恢复（1）") > 0 }
        rule.onAllNodesWithTag("novel_recovery_confirm")[0].assertIsEnabled().performClick()
        rule.waitUntil(20_000) { texts("预览通过", substring = true) > 0 }
        assertTrue("恢复预览不应改文件", cleaned.contentEquals(cache.readBytes()))
        rule.onAllNodesWithTag("novel_recovery_confirm")[0].performClick()
        rule.waitUntil(20_000) { texts("已恢复 1 项", substring = true) > 0 }
        assertTrue("确认恢复必须逐字节还原原文", original.contentEquals(cache.readBytes()))
        assertTrue(File(bookDir, "book.txt").readText().contains("huanyuanap"))
    }

    @Test
    fun ui_filterThousandCandidatesWithoutChangingTheBook() {
        rule.openCachedShelf()
        rule.waitUntil(60_000) { texts(BOOK_NAME) > 0 }
        rule.onAllNodesWithText(BOOK_NAME)[0].performScrollTo().performClick()
        rule.waitUntil(30_000) { nodes("reclean_button") > 0 }
        val started = android.os.SystemClock.elapsedRealtime()
        rule.onAllNodesWithTag("reclean_button")[0].performScrollTo().performClick()
        rule.waitUntil(90_000) { texts("按章名或目录序号查找") > 0 }
        ev("1000章预览到可查找 " + (android.os.SystemClock.elapsedRealtime() - started) + " ms")
        rule.onAllNodesWithText("按章名或目录序号查找")[0].performTextInput("1000")
        rule.onAllNodesWithText("按章名或目录序号查找")[0].performImeAction()
        rule.waitUntil(30_000) { nodes("clean_keep_1000") > 0 }
        rule.onAllNodesWithTag("clean_keep_1000")[0].performScrollTo().performClick()
        rule.onAllNodesWithTag("clean_diff_1000")[0].performScrollTo().performClick()
        rule.waitUntil(30_000) { texts("本章生效规则", substring=true) > 0 }
        rule.onAllNodesWithText("返回章节列表")[0].performClick()
        rule.onAllNodesWithTag("clean_keep_1000")[0].performScrollTo().assertIsOn()
        rule.onAllNodesWithText("取消")[0].performClick()
        assertFalse(File(bookDir, ".reclean-originals").exists())
        assertTrue(File(bookDir, cacheKeyOf("https://selftest.invalid/purify/long/1000") + ".cache").readText().contains(adLine))
    }

    @Test
    fun ui_comparesActualChangeAndKeepsOneChapterAfterReopening() {
        val first = File(bookDir, cacheKeyOf(URL1) + ".cache")
        first.writeText("他笑着说：“我在给朋友推书。”\n桥边 www.example.com 雨停了。")
        val second = File(bookDir, cacheKeyOf(URL2) + ".cache")
        val before = second.readBytes()
        val keepFile = File(bookDir.parentFile!!.parentFile!!, "novel_cleaning_exceptions.json")
        val previous = keepFile.takeIf { it.exists() }?.readBytes()
        try {
            rule.openCachedShelf()
            rule.waitUntil(60_000) { texts(BOOK_NAME) > 0 }
            rule.onAllNodesWithText(BOOK_NAME)[0].performScrollTo().performClick()
            fun preview() {
                rule.waitUntil(30_000) { nodes("reclean_button") > 0 }
                rule.onAllNodesWithTag("reclean_button")[0].performScrollTo().performClick()
                rule.waitUntil(30_000) { nodes("reclean_preview_content") > 0 }
            }
            preview()
            rule.onAllNodesWithTag("clean_diff_1")[0].performScrollTo().performClick()
            rule.waitUntil(30_000) { texts("www.example.com", substring = true) > 0 }
            assertTrue(texts("行内广告", substring=true) > 0)
            rule.onAllNodesWithText("返回章节列表")[0].performClick()
            rule.onAllNodesWithTag("clean_keep_2")[0].performScrollTo().performClick()
            rule.onAllNodesWithTag("reclean_confirm")[0].performClick()
            rule.waitUntil(30_000) { texts("已净化 1 章", substring=true) > 0 }
            assertTrue(before.contentEquals(second.readBytes()))
            assertFalse(first.readText().contains("www.example.com"))
            assertTrue(File(bookDir, "book.txt").readText().contains("我在给朋友推书。"))
            val archive = File.createTempFile("clean-keep", ".zip", ctx.cacheDir)
            try {
                val expected = keepFile.readBytes()
                runBlocking {
                    Backup.create(ctx, android.net.Uri.fromFile(archive), appVersion = "clean-keep-test")
                    assertTrue(keepFile.delete())
                    Backup.restore(ctx, android.net.Uri.fromFile(archive))
                }
                assertTrue(expected.contentEquals(keepFile.readBytes()))
            } finally { archive.delete() }
            preview()
            rule.onAllNodesWithTag("clean_keep_2")[0].performScrollTo().assertIsOn()
            rule.onAllNodesWithText("取消")[0].performClick()
        } finally {
            if (previous == null) keepFile.delete() else keepFile.writeBytes(previous)
        }
    }

    @Test
    fun ui_promotionReviewCanBeCancelledWithoutWriting() {
        val cache = File(bookDir, cacheKeyOf(URL2) + ".cache")
        val before = cache.readBytes()
        rule.openCachedShelf()
        rule.waitUntil(60_000) { texts(BOOK_NAME) > 0 }
        rule.onAllNodesWithText(BOOK_NAME)[0].performScrollTo().performClick()
        rule.waitUntil(60_000) { nodes("reclean_button") > 0 }
        rule.onAllNodesWithTag("reclean_button")[0].performScrollTo().performClick()
        rule.waitUntil(60_000) { texts("发现 1 个疑似推广章节", substring = true) > 0 }
        rule.onAllNodesWithText("目录第 2 项 · 推书《测试作品》")[0].performScrollTo()
        assertTrue(texts("不会自动删除", substring = true) > 0)
        rule.onAllNodesWithText("取消")[0].performClick()
        rule.waitUntil(10_000) { nodes("reclean_preview_content") == 0 }
        assertTrue("取消预览不能修改缓存", before.contentEquals(cache.readBytes()))
        assertFalse("预览不能生成全文", File(bookDir, "book.txt").exists())
    }

    @Test
    fun ui_offersPurifyWithPreviewAndConfirm() {
        gateway = EngineGateway(ctx)
        runBlocking { gateway.connect() }
        // 仪器测试之间会保留 MainActivity 当前 tab；显式回到缓存书架，
        // 不依赖前一用例恰好停在默认页。
        rule.openCachedShelf()
        rule.waitUntil(60_000) { texts(BOOK_NAME) > 0 }
        rule.onAllNodesWithText(BOOK_NAME)[0].performScrollTo().performClick()
        rule.waitUntil(60_000) { nodes("reclean_button") > 0 }
        ev("详情页有「净化正文」入口")

        rule.onAllNodesWithTag("reclean_button")[0].performScrollTo().performClick()
        rule.waitUntil(60_000) { texts("净化已下载正文？") > 0 }
        val dialogTexts = texts("将重新净化", substring = true)
        assertTrue("确认框必须给出预检数字（将重新净化 N 章…）", dialogTexts > 0)
        ev("出现二次确认框，含预检数字")
        rule.onAllNodesWithTag("reclean_confirm")[0].performClick()
        rule.waitUntil(60_000) {
            texts("已净化", substring = true) > 0
        }
        val msg = rule.onAllNodesWithText("已净化", substring = true)[0]
            .fetchSemanticsNode().config.toString()
        ev("净化结果提示：${msg.take(160)}")
        // 界面上文案已生效（文件层面由另一个用例断言）
        Unit
    }

    companion object {
        const val BOOK_NAME = "自检净化书"
        const val URL1 = "https://selftest.invalid/purify/chapter-1.html"
        const val URL2 = "https://selftest.invalid/purify/chapter-2.html"

        fun cacheKeyOf(url: String): String =
            Regex("[^\\w\\u4e00-\\u9fff-]").replace(url, "_").takeLast(60)
    }
}
