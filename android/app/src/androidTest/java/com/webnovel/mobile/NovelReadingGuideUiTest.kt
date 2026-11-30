package com.webnovel.mobile

import android.content.Context
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.text.TextLayoutResult
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.IOException
import java.net.InetAddress
import java.net.ServerSocket

class NovelReadingGuideUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()
    private lateinit var server: ServerSocket
    private lateinit var gateway: EngineGateway
    private lateinit var previousType: ReaderPrefs
    private var previousMode: String? = null
    private var previousPosition: Int? = null

    @Volatile private var savedPercent = 0
    private val titles = listOf("港区海图校核", "潮位基准复核")
    private val longText = (1..100).joinToString("") { "测站${it}号的基线方位与实测值逐项复核。" }
    private val quote = "水准点偏移"
    private fun line(chapter: Int, n: Int) = when {
        chapter == 1 && n == 0 -> longText
        chapter == 2 && n == 20 -> "${quote}的复测结果录入校核表。"
        else -> "第${chapter}组测线记录 ${n + 1}。"
    }
    private fun chapter(index: Int) = JSONObject().put("name", titles[index - 1]).put("index", index)
        .put("downloaded", true).put("url", "local://survey/$index").put("revision", "r$index")
        .put("total", 2).put("next", if (index == 1) 2 else JSONObject.NULL)
        .put("content", (0..55).joinToString("\n") { line(index, it) })

    private fun response(path: String): JSONObject? {
        val result = JSONObject().put("title", titles[1]).put("paragraph", 20).put("start", 0).put("quote", quote)
        return when (path.substringBefore('?')) {
            "/api/books/survey/chapter/1" -> chapter(1)
            "/api/books/survey/chapter/2" -> chapter(2)
            "/api/books/survey" -> JSONObject().put("chapters", JSONArray(listOf(chapter(1), chapter(2))))
            "/api/books/survey/publication-navigation" -> JSONObject().put("pages", JSONArray()).put("landmarks", JSONArray())
            "/api/books/survey/progress" -> JSONObject().put("ok", true)
            "/api/books/survey/bookmarks" -> JSONObject().put("items", JSONArray())
            "/api/books/survey/text-search" -> JSONObject().put("items", JSONArray().put(result))
                .put("searched", 2).put("missing", 0).put("total", 2)
            "/api/books/survey/locations/resolve" -> JSONObject().put("items", JSONArray().put(result))
                .put("count", 1).put("chapter", chapter(2))
            else -> null
        }
    }

    @Before fun openReader() {
        assertEquals("仅在模拟器执行", "1", Shell.run("getprop ro.kernel.qemu").trim())
        val ctx = rule.activity.applicationContext
        val sp = ctx.getSharedPreferences("novel_reading_guide", Context.MODE_PRIVATE)
        previousMode = sp.getString("mode", null)
        previousPosition = if (sp.contains("position")) sp.getInt("position", 0) else null
        previousType = ReaderPrefs.load(ctx)
        ReaderPrefs.save(ctx, ReaderPrefs())
        sp.edit().remove("mode").remove("position").apply()

        server = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
        Thread {
            while (!server.isClosed) try {
                server.accept().use { socket ->
                    val input = socket.getInputStream().bufferedReader(Charsets.ISO_8859_1)
                    val path = input.readLine()?.split(' ')?.getOrNull(1) ?: return@use
                    var length = 0
                    while (true) {
                        val header = input.readLine().orEmpty()
                        if (header.isEmpty()) break
                        if (header.startsWith("Content-Length:", ignoreCase = true))
                            length = header.substringAfter(':').trim().toInt()
                    }
                    val payload = CharArray(length)
                    input.readFully(payload)
                    if (path.endsWith("/progress") && length > 0) {
                        val json = String(String(payload).toByteArray(Charsets.ISO_8859_1), Charsets.UTF_8)
                        val progress = JSONObject(json)
                        if (progress.optInt("idx") == 1) savedPercent = progress.getInt("pct")
                    }
                    val json = response(path)
                    val bytes = (json ?: JSONObject()).toString().toByteArray()
                    val head = "HTTP/1.1 ${if (json == null) 404 else 200} Result\r\n" +
                        "Content-Type: application/json\r\nContent-Length: ${bytes.size}\r\nConnection: close\r\n\r\n"
                    socket.getOutputStream().apply { write(head.toByteArray()); write(bytes); flush() }
                }
            } catch (_: IOException) { }
        }.apply { isDaemon = true; start() }

        gateway = EngineGateway(ctx)
        rule.activityRule.scenario.onActivity { activity ->
            activity.setContent { MaterialTheme {
                NovelReaderScreen(gateway, EngineEndpoint("survey", server.localPort, ""), "survey", 1, 0, {})
            } }
        }
        waitFor(hasText(longText))
    }

    private fun java.io.Reader.readFully(chars: CharArray) {
        var offset = 0
        while (offset < chars.size) {
            val count = read(chars, offset, chars.size - offset)
            if (count < 0) throw java.io.EOFException()
            offset += count
        }
    }

    @After fun cleanup() {
        if (::gateway.isInitialized) gateway.close()
        if (::server.isInitialized) server.close()
        if (::previousType.isInitialized) {
            val ctx = rule.activity.applicationContext
            ReaderPrefs.save(ctx, previousType)
            val edit = ctx.getSharedPreferences("novel_reading_guide", Context.MODE_PRIVATE).edit()
                .putString("mode", previousMode)
            previousPosition?.let { edit.putInt("position", it) } ?: edit.remove("position")
            edit.apply()
        }
    }

    private val body get() = rule.onNodeWithTag("novel_chapter_body")
    private fun settings() = rule.onNodeWithContentDescription("阅读设置").performClick()
    private fun mode(label: String) = rule.onNodeWithText(label).performScrollTo().performClick()
    private fun close() = rule.onNodeWithText("关闭").performClick()
    private fun waitFor(matcher: SemanticsMatcher) {
        rule.waitUntil(10_000) { rule.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }

    /** Compare the rendered paragraph's state to its own wrapped glyph layout in screen coordinates. */
    private fun rulerLine(percent: Int): Int {
        val text = rule.onNodeWithText(longText)
        val layouts = mutableListOf<TextLayoutResult>()
        text.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val bounds = body.getUnclippedBoundsInRoot()
        val y = with(rule.density) {
            (bounds.top + (bounds.bottom - bounds.top) * (percent / 100f) - text.getUnclippedBoundsInRoot().top).toPx()
        }
        val line = layouts.single().getLineForVerticalPosition(y)
        text.assert(hasStateDescription("标尺在段内第 ${line + 1} 行"))
        return line
    }

    @Test fun rulerTracksWrappedLinesAfterAdjustmentScrollingAndFontChange() {
        settings()
        rule.onNodeWithText("关闭辅助").assertIsSelected()
        mode("行标尺")
        fun setPosition(value: Int) {
            rule.onNodeWithContentDescription("标尺位置").performScrollTo()
                .performSemanticsAction(SemanticsActions.SetProgress) { it(value.toFloat()) }
        }
        setPosition(25)
        close()
        // Bring the long paragraph to the leading edge, independent of title height.
        body.performScrollToIndex(1)
        val upper = rulerLine(25)
        settings()
        setPosition(80)
        close()
        assertTrue(rulerLine(80) > upper)
        val beforeScroll = rulerLine(80)
        body.performTouchInput { click(center) }
        assertEquals(beforeScroll, rulerLine(80))
        body.performTouchInput {
            swipe(center, center.copy(y = center.y - height * 0.27f), durationMillis = 500)
        }
        assertTrue(rulerLine(80) > beforeScroll)
        settings()
        rule.onNodeWithTag("novel_font_size").performScrollTo()
            .performSemanticsAction(SemanticsActions.SetProgress) { it(24f) }
        close()
        rulerLine(80)
        val reloaded = NovelGuideSettings(rule.activity).value
        assertEquals(NovelGuidePrefs(NovelGuideMode.Line, 80), reloaded)
        settings()
        mode("关闭辅助")
        close()
        rule.onNodeWithText(longText).assert(SemanticsMatcher.keyNotDefined(SemanticsProperties.StateDescription))
        assertEquals(NovelGuideMode.Off, NovelGuideSettings(rule.activity).value.mode)
    }

    @Test fun focusStepsFollowsScrollAndSurvivesSearchTocAndChapterChanges() {
        settings()
        mode("行标尺")
        mode("逐段聚焦")
        close()
        fun focused(text: String) {
            waitFor(hasStateDescription("当前聚焦段落") and hasText(text))
            rule.onNode(hasStateDescription("当前聚焦段落")).assertTextEquals(text)
        }
        focused(longText)
        rule.onNodeWithText("上一段").assertIsNotEnabled()
        rule.onNodeWithText("下一段").performClick()
        focused(line(1, 1))
        rule.onNodeWithText("上一段").performClick()
        focused(longText)
        body.performScrollToIndex(13)
        focused(line(1, 12))
        waitFor(hasText("1 / 2 · ", substring = true))
        rule.waitUntil(8_000) { savedPercent in 20..23 }
        rule.onNodeWithText("书签/查找").performClick()
        waitFor(hasText("本书还没有书签"))
        rule.onNode(hasSetTextAction()).performTextInput(quote)
        rule.onNodeWithText("查找").performClick()
        waitFor(hasText("已列出 1 处", substring = true))
        val read = hasTestTag("read_loc_20_0")
        rule.onNodeWithTag("location_rows").performScrollToNode(read)
        rule.onNode(read).performClick()
        focused(line(2, 20))
        rule.onNodeWithText(line(2, 20)).assertIsDisplayed()
        rule.onNodeWithText("目录").performClick()
        waitFor(hasTestTag("toc_list"))
        rule.onNode(hasText(titles[0]) and hasAnyAncestor(hasTestTag("toc_list"))).performClick()
        focused(longText)
        rule.onNodeWithText("下一章").performClick()
        focused(line(2, 0))
        settings()
        mode("关闭辅助")
        close()
        rule.onNodeWithText("下一段").assertDoesNotExist()
        rule.onNode(hasStateDescription("当前聚焦段落")).assertDoesNotExist()
    }
}
