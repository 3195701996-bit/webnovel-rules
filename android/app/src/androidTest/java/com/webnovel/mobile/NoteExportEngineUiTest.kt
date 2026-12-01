package com.webnovel.mobile

import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.os.Build
import android.os.ParcelFileDescriptor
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
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID

class NoteExportEngineUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val run = UUID.randomUUID().toString().take(8)
    private val book = SelfTestBook("qa047-$run")
    private val title = "Harbor-$run"
    private val folder = "Notes047-$run"
    private val base = "/sdcard/Documents/$folder"
    private val opening = "潮位𠀀与风向，café e\u0301。".repeat(90)
    private val ending = "次日海流😀向南，观测仍在继续。".repeat(65) + "【最后一道灯号】"
    private val longQuote = "$opening\n$ending"
    private val tail = "同章末段记录"
    private val shortQuote = "西岸灯塔的晨光"
    private val privateNote = "仅自己可见的观测想法"
    private lateinit var engine: EngineGateway
    private lateinit var api: AnnotationApi
    private lateinit var long: BookAnnotation
    private lateinit var later: BookAnnotation
    private lateinit var short: BookAnnotation
    private var seeded = false

    @Before fun setup() {
        assumeTrue(InstrumentationRegistry.getArguments().getString("noteExportFixture") == "true" &&
            Shell.run("getprop ro.kernel.qemu").trim() == "1")
        book.create()
        seeded = true
        val directory = File(ui.activity.filesDir, "runtime/books/${book.bookKey}")
        val file = File(directory, "_state.json")
        val state = JSONObject(file.readText())
        state.getJSONObject("book").put("name", title)
        val chapters = state.getJSONArray("chapters")
        val a = chapters.getJSONObject(0).getString("url")
        val b = chapters.getJSONObject(1).getString("url")
        file.writeText(state.put("completed", JSONArray().put(a).put(b)).toString())
        File(directory, SelfTestBook.cacheKeyOf(a) + ".cache").writeText("$longQuote\n$tail")
        File(directory, SelfTestBook.cacheKeyOf(b) + ".cache").writeText(shortQuote)
        Shell.run("mkdir -p $base")
        engine = EngineGateway(ui.activity.applicationContext)
        runBlocking {
            val ep = (engine.connect() as EngineState.Ready).endpoint
            api = AnnotationApi(engine, ep.port, book.bookKey)
            val first = EngineData.chapter(engine.httpText(ep.port, book.chapter1Url).body)!!
            val second = EngineData.chapter(engine.httpText(ep.port, bookPath(book.bookKey, "/chapter/2")).body)!!
            assertEquals(listOf(opening, ending, tail), first.paragraphs)
            // Store in reverse reading order to catch output sorted by insertion or tap order.
            api.create(second, NoteRange(NoteEdge(0, 0), NoteEdge(0, shortQuote.length), shortQuote),
                AnnotationColor.Green, "第二章私记")
            api.create(first, NoteRange(NoteEdge(2, 0), NoteEdge(2, tail.length), tail), AnnotationColor.Rose, "")
            api.create(first, NoteRange(NoteEdge(0, 0), NoteEdge(1, ending.codePointCount(0, ending.length)), longQuote),
                AnnotationColor.Blue, privateNote)
            val marks = api.list()
            long = marks.single { it.range.quote == longQuote }
            later = marks.single { it.range.quote == tail }
            short = marks.single { it.range.quote == shortQuote }
        }
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        wait(hasTestTag("book_detail_list"))
    }

    @After fun cleanup() {
        if (seeded) {
            ui.activityRule.scenario.close()
            if (::engine.isInitialized) engine.close()
            book.cleanupFixtureOnly()
            Shell.run("rm -rf $base")
        }
    }

    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun click(label: String) {
        val node = wait(hasText(label) and hasClickAction() and isEnabled())
        if (label in listOf("预览 Markdown", "预览 PNG", "保存文件", "系统分享") || label.startsWith("保存全部")) {
            node.assertIsDisplayed().performTouchInput { click(center) }
        } else node.performClick()
    }
    private fun inList(tag: String, target: SemanticsMatcher): SemanticsNodeInteraction {
        wait(hasTestTag(tag)).performScrollToNode(target)
        return ui.onNode(target)
    }
    private fun detail() {
        ui.novelTool(hasTestTag("detail_note_export")).performClick()
        wait(hasTestTag("note_export_choices"))
    }
    private fun choice(mark: BookAnnotation) = inList("note_export_choices", hasTestTag("note_export_${mark.id}"))
    private fun thoughts() = inList("note_export_choices", hasText("包含个人想法") and hasClickAction())
    private fun references(vararg marks: BookAnnotation) = marks.associate { it.id to it.revision }
    private val automation get() = InstrumentationRegistry.getInstrumentation().uiAutomation
    private fun waitForAppWindow() {
        val app = InstrumentationRegistry.getInstrumentation().targetContext.packageName
        ui.waitUntil("App window resumed after the system panel", 20_000) {
            automation.rootInActiveWindow?.packageName?.toString() == app &&
                ui.activityRule.scenario.state == androidx.lifecycle.Lifecycle.State.RESUMED
        }
    }
    private fun cancelSystemPanel() {
        Shell.run("input keyevent KEYCODE_BACK")
        waitForAppWindow()
    }
    private fun picker() {
        ui.waitUntil("System document picker", 20_000) {
            automation.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true
        }
    }
    private fun destination(tree: Boolean = false) {
        picker()
        // CreateDocument can reopen the directory just granted by OpenDocumentTree.
        // The toolbar/breadcrumb names the current folder; a folder tile alone does not.
        fun inDestination() = automation.rootInActiveWindow?.findAccessibilityNodeInfosByText(folder).orEmpty().any { node ->
            node.text?.toString() == folder && generateSequence(node) { it.parent }.any {
                it.viewIdResourceName?.substringAfterLast('/') in setOf("toolbar", "dir_path", "breadcrumb")
            }
        }
        if (!inDestination()) {
            if (!tree) {
                ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
                ui.pickDocumentNode { node ->
                    node.text?.toString() in setOf(Build.MODEL, "Internal storage", "内部存储空间") &&
                        generateSequence(node) { it.parent }.any { it.viewIdResourceName?.endsWith("/roots_list") == true }
                }
            }
            ui.pickDocumentNode { it.text?.toString() == "Documents" }
            ui.pickDocumentNode { it.text?.toString() == folder }
        }
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
            it.text?.toString()?.lowercase() in setOf("use this folder", "使用此文件夹", "save", "保存") }
        // The folder button and the subsequent permission dialog can both be button1.
        if (tree) ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("allow", "允许") }
        waitForAppWindow()
    }
    private fun bytes(filename: String): ByteArray {
        require(filename.matches(Regex("[\\p{L}0-9.-]+")))
        return ParcelFileDescriptor.AutoCloseInputStream(automation.executeShellCommand("cat $base/$filename")).use { it.readBytes() }
    }
    private fun systemShareAndReturn() {
        click("系统分享")
        ui.waitUntil("Android chooser", 20_000) {
            val window = automation.rootInActiveWindow?.packageName?.toString()
            window != null && window != InstrumentationRegistry.getInstrumentation().targetContext.packageName &&
                Shell.run("dumpsys activity activities").lineSequence().any {
                    ("mResumedActivity" in it || "topResumedActivity" in it) && "ChooserActivity" in it
                }
        }
        cancelSystemPanel()
        wait(hasTestTag("note_export_preview"))
    }

    @Test fun markdownFromDetailUsesPickerAndKeepsInputOnCancelAndConflict() {
        detail()
        thoughts().assertIsOff()
        listOf(short, later, long).forEach { choice(it).performClick() }
        ui.onNodeWithText("预览 PNG").assertIsNotEnabled()
        click("预览 Markdown")
        val expected = runBlocking { api.export(references(short, later, long), false) }
        inList("note_export_preview", hasText("# $title"))
        click("保存文件")
        picker()
        cancelSystemPanel()
        wait(hasText("已取消保存"))
        wait(hasTestTag("note_export_preview"))
        assertTrue(Shell.run("ls -A $base").isBlank())
        click("保存文件")
        destination()
        wait(hasText("已保存文件"))
        val read = bytes(expected.filename).toString(Charsets.UTF_8)
        assertEquals(expected.markdown, read)
        assertTrue(read.contains("> $opening\n>\n> $ending"))
        assertTrue(read.indexOf(opening) < read.indexOf(tail) && read.indexOf(tail) < read.indexOf(shortQuote))
        for (hidden in listOf(privateNote, "第二章私记", long.url, book.bookKey, long.revision, long.id)) assertFalse(read.contains(hidden))
        systemShareAndReturn()
        click("返回")
        thoughts().performClick()
        click("预览 Markdown")
        wait(hasTestTag("note_export_preview"))
        inList("note_export_preview", hasText("> $privateNote")).assertExists()
        runBlocking { api.update(long, AnnotationColor.Green, "另一端的新修订") }
        click("保存文件")
        wait(hasText("笔记已变化，请刷新并核对所选条目。"))
        click("刷新笔记列表")
        choice(long).assertIsOn()
        choice(short).assertIsOn()
        choice(later).assertIsOn()
        thoughts().assertIsOn()
        ui.onNodeWithText("预览 Markdown").assertIsNotEnabled()
        inList("note_export_choices", hasText("采用此修订") and hasClickAction()).performClick()
        click("预览 Markdown")
        inList("note_export_preview", hasText("> 另一端的新修订")).assertExists()
        assertEquals("Conflict must not overwrite previous file", read, bytes(expected.filename).toString(Charsets.UTF_8))
        android.util.Log.i("NoteExport047", "Three ordered excerpts, ${read.toByteArray().size} Markdown bytes; picker cancellation and HTTP conflict preserved input")
    }

    @Test fun readerExportsEveryMeasuredPngPageAndOpensOnlySystemChooser() {
        assertTrue("Run the card export on a narrow phone", ui.activity.resources.configuration.screenWidthDp <= 360)
        ui.novelInfoNode(hasText("开始阅读") and hasClickAction()).performClick()
        click("书签/查找")
        click("本书笔记")
        click("导出笔记")
        wait(hasTestTag("note_export_choices"))
        choice(long).performClick()
        thoughts().performClick()
        click("预览 PNG")
        val exported = runBlocking { api.export(references(long), true) }
        val artifact = NoteArtifact(exported, NoteFormat.PNG)
        val card = artifact.card!!
        assertTrue(card.pages >= 3)
        wait(hasText("第 1/${card.pages} 张"))
        click("下一张")
        wait(hasText("第 2/${card.pages} 张"))
        click("保存全部 ${card.pages} 张")
        picker()
        cancelSystemPanel()
        wait(hasText("已取消保存"))
        wait(hasText("第 2/${card.pages} 张"))
        click("保存全部 ${card.pages} 张")
        destination(tree = true)
        wait(hasText("已保存 ${card.pages} 张 PNG"))
        // Independent continuous drawing: compare every body pixel across exported files,
        // including the final glyph, paragraph break, fallback characters and opted-in note.
        assertEquals("$title\n${long.title}\n\n$longQuote\n\n我的想法\n$privateNote", card.layout.text.toString())
        assertEquals(card.layout.text.toString(), (0 until card.pages).joinToString("") { card.pageText(it) })
        val width = card.layout.width
        val reference = Bitmap.createBitmap(width, card.layout.height, Bitmap.Config.ARGB_8888)
        reference.eraseColor(NoteCard.PAPER)
        card.layout.draw(Canvas(reference))
        var cursor = 0
        try {
            repeat(card.pages) { index ->
                val raw = bytes(artifact.name(index))
                val png = BitmapFactory.decodeByteArray(raw, 0, raw.size) ?: error("Missing PNG page ${index + 1}")
                assertEquals(NoteCard.WIDTH, png.width)
                assertEquals(NoteCard.HEIGHT, png.height)
                assertEquals(card.top(index), cursor)
                val height = card.bottom(index) - cursor
                assertTrue(height in 1..NoteCard.BODY_HEIGHT)
                val want = IntArray(width * height)
                val actual = IntArray(want.size)
                reference.getPixels(want, 0, width, 0, cursor, width, height)
                png.getPixels(actual, 0, width, NoteCard.MARGIN, NoteCard.TOP, width, height)
                assertTrue("Empty card body", actual.any { it != NoteCard.PAPER })
                assertTrue("Card ${index + 1} clipped or misplaced a line", want.contentEquals(actual))
                cursor += height
                png.recycle()
            }
            assertEquals(reference.height, cursor)
        } finally { reference.recycle() }
        val chooser = artifact.chooser(ui.activity)
        assertEquals(Intent.ACTION_CHOOSER, chooser.action)
        @Suppress("DEPRECATION") val send = chooser.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)!!
        assertEquals(Intent.ACTION_SEND_MULTIPLE, send.action)
        assertEquals("image/png", send.type)
        assertEquals(card.pages, send.clipData!!.itemCount)
        assertNull(send.component)
        assertNull(send.getStringExtra(Intent.EXTRA_TEXT))
        assertTrue(send.flags and Intent.FLAG_GRANT_READ_URI_PERMISSION != 0)
        assertEquals(0, send.flags and Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        repeat(card.pages) { i ->
            val uri = send.clipData!!.getItemAt(i).uri
            assertEquals("content", uri.scheme)
            assertTrue(ui.activity.contentResolver.openInputStream(uri)!!.use { it.readBytes() }.contentEquals(bytes(artifact.name(i))))
        }
        android.util.Log.i("NoteExport047", "Read ${card.pages} PNGs, matched ${width}×${card.layout.height} continuous text pixels")
        systemShareAndReturn()
        click("返回")
        choice(long).performClick()
        choice(short).performClick()
        thoughts().performClick()
        click("预览 PNG")
        wait(hasText("第 1/1 张"))
        click("保存文件")
        destination()
        wait(hasText("已保存文件"))
        val single = runBlocking { NoteArtifact(api.export(references(short), false), NoteFormat.PNG) }
        val raw = bytes(single.name(0))
        val png = BitmapFactory.decodeByteArray(raw, 0, raw.size)
        val expectedImage = single.card!!.render(0)
        try { assertTrue(png.sameAs(expectedImage)) } finally { png.recycle(); expectedImage.recycle() }
    }
}
