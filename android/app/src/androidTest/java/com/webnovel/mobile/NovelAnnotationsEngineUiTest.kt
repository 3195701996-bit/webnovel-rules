package com.webnovel.mobile

import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.text.TextLayoutResult
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID
import kotlin.math.roundToInt

class NovelAnnotationsEngineUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val book = SelfTestBook("批注验收_" + UUID.randomUUID())
    private val first = "📚甲乙😀"
    private val second = "𠀀潮水缓缓经过南岸。"
    private val quote = "乙😀\n𠀀潮"
    private val other = "山上的气象站记录了云量。"
    private val directory get() = File(ui.activity.filesDir, "runtime/books/${book.bookKey}")
    private lateinit var file: File
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var url: String

    @Before fun openFixture() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        book.create()
        val stateFile = File(directory, "_state.json")
        val state = JSONObject(stateFile.readText())
        val chapters = state.getJSONArray("chapters")
        url = chapters.getJSONObject(0).getString("url")
        val next = chapters.getJSONObject(1).getString("url")
        state.put("completed", JSONArray().put(url).put(next))
        stateFile.writeText(state.toString())
        file = File(directory, SelfTestBook.cacheKeyOf(url) + ".cache")
        writeFirst(listOf(first, second))
        File(directory, SelfTestBook.cacheKeyOf(next) + ".cache").writeText(other)
        gateway = EngineGateway(ui.activity.applicationContext)
        ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        click(SelfTestBook.BOOK_NAME)
        click("开始阅读")
        waitFor(body(first))
    }

    @After fun cleanup() {
        ui.activityRule.scenario.close()
        if (::gateway.isInitialized) gateway.close()
        if (::file.isInitialized) book.cleanupFixtureOnly()
    }

    private fun writeFirst(lines: List<String>) = file.writeText(lines.joinToString("\n"))
    private fun body(text: String) = hasText(text) and hasAnyAncestor(hasTestTag("novel_chapter_body"))
    private fun present(m: SemanticsMatcher) = ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty()
    private fun waitFor(m: SemanticsMatcher) = ui.waitUntil(25_000) { present(m) }
    private fun click(text: String) {
        val m = hasText(text) and hasClickAction() and isEnabled()
        waitFor(m)
        ui.onAllNodes(m)[0].performClick()
    }
    private fun notes() { click("书签/查找"); click("本书笔记") }
    private fun records(): List<BookAnnotation> = runBlocking { AnnotationApi(gateway, ep.port, book.bookKey).list() }
    private fun longPress() {
        val node = ui.onNode(body(first))
        val layouts = mutableListOf<TextLayoutResult>()
        node.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val center = layouts.single().getBoundingBox(first.indexOf('乙')).center
        node.performTouchInput { longClick(center, durationMillis = viewConfiguration.longPressTimeoutMillis + 160L) }
        click("划线并批注")
        ui.onNodeWithText("下一步").assertIsNotEnabled()
    }

    private fun makeSelection() {
        longPress()
        // Focus is at the actual pressed glyph. Extend across a paragraph break and both surrogate pairs.
        repeat(5) { Shell.run("input keycombination KEYCODE_SHIFT_LEFT KEYCODE_DPAD_RIGHT") }
        ui.onNodeWithTag("annotation_selection").assertTextEquals(quote)
    }

    private fun rotate(landscape: Boolean) {
        ui.activityRule.scenario.onActivity {
            it.requestedOrientation = if (landscape) ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
                else ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
        }
        val expected = if (landscape) Configuration.ORIENTATION_LANDSCAPE else Configuration.ORIENTATION_PORTRAIT
        ui.waitUntil(20_000) { ui.activity.resources.configuration.orientation == expected }
    }

    private fun assertSpan(line: String, expected: String, color: AnnotationColor) {
        waitFor(body(line))
        ui.waitUntil(15_000) {
            val rendered = ui.onNode(body(line)).fetchSemanticsNode().config[SemanticsProperties.Text].single()
            rendered.spanStyles.any { it.item.background == color.ink && rendered.text.substring(it.start, it.end) == expected }
        }
    }

    @Test fun realSelectionPersistsAcrossRotationEditAndDelete() {
        makeSelection()
        rotate(true)
        waitFor(hasTestTag("annotation_selection") and hasText(quote))
        rotate(false)
        click("下一步")
        click("玫红")
        ui.onNodeWithTag("annotation_note").performTextReplacement("两段潮汐记录")
        rotate(true)
        waitFor(hasText("两段潮汐记录"))
        rotate(false)
        click("保存")
        assertSpan(first, "乙😀", AnnotationColor.Rose)
        assertSpan(second, "𠀀潮", AnnotationColor.Rose)
        val entry = records().single()
        assertEquals(NoteRange(NoteEdge(0, 2), NoteEdge(1, 2), quote), entry.range)
        assertEquals("两段潮汐记录", entry.note)
        ui.onNodeWithContentDescription("返回").performClick()
        click("继续阅读 第 1 章")
        assertSpan(first, "乙😀", AnnotationColor.Rose)
        click("下一章")
        waitFor(body(other))
        notes()
        waitFor(hasText("两段潮汐记录"))
        click("本章")
        waitFor(hasText("本章还没有笔记"))
        click("本书")
        click("修改")
        click("绿色")
        ui.onNodeWithTag("annotation_note").performTextReplacement("复核潮水")
        click("保存")
        waitFor(hasText("复核潮水"))
        val updated = records().single()
        assertNotEquals(entry.revision, updated.revision)
        assertEquals(entry.id, updated.id)
        click("回到原文")
        assertSpan(second, "𠀀潮", AnnotationColor.Green)
        click("返回原阅读位置")
        waitFor(body(other))
        notes()
        click("删除")
        click("取消")
        assertEquals(1, records().size)
        click("删除")
        click("删除笔记")
        waitFor(hasText("本书还没有笔记"))
        assertTrue(records().isEmpty())
    }

    @Test fun uniqueRelocationAndAmbiguousConflictKeepOrigin() {
        val chapter = runBlocking { EngineData.chapter(gateway.httpText(ep.port, book.chapter1Url).body)!! }
        runBlocking {
            AnnotationApi(gateway, ep.port, book.bookKey).create(chapter,
                NoteRange(NoteEdge(0, 2), NoteEdge(1, 2), quote), AnnotationColor.Blue, "修订前")
        }
        click("下一章")
        waitFor(body(other))
        val revised = listOf("新版勘测记录。", first, second)
        writeFirst(revised)
        notes()
        click("回到原文")
        assertSpan(first, "乙😀", AnnotationColor.Blue)
        assertSpan(second, "𠀀潮", AnnotationColor.Blue)
        click("返回原阅读位置")
        waitFor(body(other))
        writeFirst(revised + listOf(first, second))
        notes()
        click("回到原文")
        waitFor(hasText("核对", substring = true))
        Shell.run("input keyevent KEYCODE_BACK")
        waitFor(body(other))
        ui.onNodeWithTag("novel_reader_title").assertTextEquals(SelfTestBook.CHAPTER2_NAME)
        assertEquals(1, records().size)
    }

    @Test fun staleCreateEditAndDeleteKeepCurrentTextAndOtherWritersNote() {
        makeSelection()
        click("下一步")
        writeFirst(listOf("新加的一段", first, second))
        click("保存")
        waitFor(hasText("核对", substring = true))
        assertTrue(records().isEmpty())
        click("重选原文")
        click("取消")
        writeFirst(listOf(first, second))
        val api = AnnotationApi(gateway, ep.port, book.bookKey)
        val chapter = runBlocking { EngineData.chapter(gateway.httpText(ep.port, book.chapter1Url).body)!! }
        runBlocking { api.create(chapter, NoteRange(NoteEdge(0, 2), NoteEdge(1, 2), quote), AnnotationColor.Blue, "原备注") }
        notes()
        click("修改")
        val old = records().single()
        runBlocking { api.update(old, AnnotationColor.Rose, "另一端的修订") }
        click("保存")
        waitFor(hasText("核对", substring = true))
        click("取消")
        waitFor(hasText("另一端的修订"))
        click("删除")
        val newer = records().single()
        runBlocking { api.update(newer, AnnotationColor.Green, "另一端的定稿") }
        click("删除笔记")
        waitFor(hasText("核对", substring = true))
        click("刷新笔记")
        waitFor(hasText("另一端的定稿"))
        assertEquals(AnnotationColor.Green, records().single().color)
        click("关闭")
        assertSpan(first, "乙😀", AnnotationColor.Green)
    }

    @Test fun rotatingDuringCreateChecksTheCommittedNoteWithoutResubmitting() {
        makeSelection()
        click("下一步")
        ui.onNodeWithTag("annotation_note").performTextReplacement("旋转时在途")
        // Delay only this fixture's reply after SQLite commits the real selection.
        val python = Python.getInstance()
        val fixture = python.getModule("types").callAttr("ModuleType", "annotation_rotation_fixture")
        fixture.put("book", book.bookKey)
        python.getModule("builtins").callAttr("exec", """
            from threading import Event
            from app import app
            routes = app.view_functions
            endpoint = "novel_annotations.create_mark"
            original = routes[endpoint]
            committed, release = Event(), Event()
            def delayed(book_key):
                response = original(book_key)
                if book_key == book:
                    committed.set()
                    release.wait(30)
                return response
        """.trimIndent(), fixture.get("__dict__"))
        val routes = fixture.get("routes")!!.asMap()
        val endpoint = fixture.get("endpoint")!!
        try {
            routes[endpoint] = fixture.get("delayed")
            click("保存")
            assertTrue(fixture.get("committed")!!.callAttr("wait", 6).toBoolean())
            rotate(true)
            waitFor(hasText("核对保存结果"))
        } finally {
            fixture.get("release")!!.callAttr("set")
            routes[endpoint] = fixture.get("original")
        }
        click("查看本书笔记")
        waitFor(hasText("旋转时在途"))
        assertEquals("同一次保存只可生成一条", 1, records().size)
        rotate(false)
        click("关闭")
        assertSpan(first, "乙😀", AnnotationColor.Yellow)
    }

    @Test fun nativeTouchSelectionCanBeCancelledWithoutWriting() {
        longPress()
        // Long press the first line of the native selector through the system input dispatcher.
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        fun selector(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
            if (node == null) return null
            if (node.contentDescription == "选择划线原文" && node.text?.contains(first) == true) return node
            return (0 until node.childCount).firstNotNullOfOrNull { selector(node.getChild(it)) }
        }
        ui.waitUntil(10_000) { selector(automation.rootInActiveWindow) != null }
        val bounds = Rect()
        selector(automation.rootInActiveWindow)!!.getBoundsInScreen(bounds)
        val density = ui.activity.resources.displayMetrics.density
        val x = bounds.left + (28 * density).roundToInt()
        val y = bounds.top + (12 * density).roundToInt()
        Shell.run("input swipe $x $y $x $y 700")
        waitFor(hasText("下一步") and isEnabled())
        click("下一步")
        click("重选原文")
        click("取消")
        waitFor(body(first))
        assertTrue(records().isEmpty())
    }
}
