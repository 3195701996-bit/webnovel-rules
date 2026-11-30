package com.webnovel.mobile

import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.semantics.SemanticsActions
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
import java.util.concurrent.atomic.AtomicBoolean

class PublicationNavigationUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()
    private lateinit var server: ServerSocket
    private lateinit var previousPrefs: ReaderPrefs
    private val titles = listOf("调查记录", "分析资料", "附录题签")
    private val longText = (1..160).joinToString("") { "观测点${it}的测量记录。" }
    private val failCatalogOnce = AtomicBoolean(false)
    @Volatile private var staleChapter = 0
    @Volatile private var wrongUrlChapter = 0
    @Volatile private var emptyCatalog = false

    private fun url(index: Int) = "local://fixture/part-$index"
    private fun revision(index: Int) = index.toString().repeat(64)
    private fun line(index: Int, paragraph: Int) =
        if (index == 1 && paragraph == 10) longText else "第${index}组样本的记录 ${paragraph}。"

    @Before fun setup() {
        assertEquals("模拟器专用", "1", Shell.run("getprop ro.kernel.qemu").trim())
        previousPrefs = ReaderPrefs.load(rule.activity)
        ReaderPrefs.save(rule.activity, ReaderPrefs())
        server = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
        Thread {
            while (!server.isClosed) try {
                server.accept().use { socket ->
                    val input = socket.getInputStream().bufferedReader()
                    val path = input.readLine().split(' ')[1]
                    while (!input.readLine().isNullOrEmpty()) { }
                    val (code, json) = response(path)
                    val bytes = json.toString().toByteArray()
                    socket.getOutputStream().apply {
                        write("HTTP/1.1 $code Result\r\nContent-Type: application/json\r\nContent-Length: ${bytes.size}\r\nConnection: close\r\n\r\n".toByteArray())
                        write(bytes)
                        flush()
                    }
                }
            } catch (_: IOException) { }
        }.apply { isDaemon = true; start() }
    }

    @After fun cleanup() {
        if (::server.isInitialized) server.close()
        if (::previousPrefs.isInitialized) ReaderPrefs.save(rule.activity, previousPrefs)
    }

    private fun response(path: String): Pair<Int, JSONObject> {
        val uri = android.net.Uri.parse(path)
        val route = uri.path?.removePrefix("/api/books/fixture")
        fun entry(label: String, index: Int, paragraph: Int) = JSONObject()
            .put("label", label).put("index", index).put("url", url(index))
            .put("revision", revision(index)).put("paragraph", paragraph)
        return when {
            route == "/publication-navigation" -> {
                if (failCatalogOnce.getAndSet(false)) return 503 to JSONObject()
                val pages = JSONArray()
                val landmarks = JSONArray()
                if (!emptyCatalog) {
                    pages.put(entry("42", 2, 3)).put(entry("iv-A", 2, 39)).put(entry("iv-A", 2, 39))
                    landmarks.put(entry("附录入口", 3, -1)).put(entry("调查记录", 1, -1))
                }
                200 to JSONObject().put("pages", pages).put("landmarks", landmarks)
            }
            route == "" -> 200 to JSONObject().put("chapters", JSONArray(titles.mapIndexed { i, name ->
                JSONObject().put("name", name).put("url", url(i + 1)).put("index", i + 1).put("downloaded", true)
            }))
            route?.startsWith("/chapter/") == true -> {
                val index = route.substringAfterLast('/').toInt()
                val requested = uri.getQueryParameter("chapter_url")
                if (requested != null && requested != url(index)) return 409 to JSONObject()
                val name = titles[index - 1]
                val lines = if (index == 3) emptyList() else (0..39).map { line(index, it) }
                val chapter = JSONObject().put("index", index).put("name", name).put("total", titles.size)
                    .put("url", if (wrongUrlChapter == index) "local://replacement" else url(index))
                    .put("revision", if (staleChapter == index) "0".repeat(64) else revision(index))
                    .put("downloaded", true).put("skip_title", true)
                    .put("content", (listOf(name) + lines).joinToString("\n"))
                if (index < titles.size) chapter.put("next", index + 1)
                200 to chapter
            }
            route == "/progress" -> 200 to JSONObject().put("ok", true)
            else -> 404 to JSONObject()
        }
    }

    private fun openReader() {
        val gateway = EngineGateway(rule.activity)
        rule.activityRule.scenario.onActivity { activity -> activity.setContent {
            MaterialTheme {
                NovelReaderScreen(gateway, EngineEndpoint("fixture", server.localPort, ""), "fixture", 1, 0, {})
            }
        } }
        waitText(line(1, 0))
    }

    private fun waitText(text: String) {
        rule.waitUntil(10_000) { rule.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty() }
    }

    private fun click(text: String) {
        waitText(text)
        rule.onNodeWithText(text).performClick()
    }

    private val body get() = rule.onNodeWithTag("novel_chapter_body")
    private fun bodyText(text: String) = rule.onNode(hasText(text) and
        hasAnyAncestor(hasTestTag("novel_chapter_body")))
    private fun topPx(text: String) = with(rule.density) { bodyText(text).getUnclippedBoundsInRoot().top.toPx() }
    private fun layout(text: String): TextLayoutResult {
        val layouts = mutableListOf<TextLayoutResult>()
        bodyText(text).performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        return layouts.single()
    }

    @Test fun filteredPageLandsOnLastParagraphAndReturnsToReflowedLine() {
        openReader()
        body.performScrollToIndex(11) // title + ten preceding paragraphs
        val edge = topPx(longText)
        val before = layout(longText)
        val scroll = before.getLineTop(9) + 3
        body.performSemanticsAction(SemanticsActions.ScrollBy) { it(0f, scroll) }
        val clipped = edge - topPx(longText)
        val firstLine = before.getLineForVerticalPosition(clipped)
        assertTrue("起点应在长段落内部", firstLine >= 8)
        val character = before.getLineStart(firstLine)
        val partial = clipped - before.getLineTop(firstLine)

        click("目录")
        click("纸书页码")
        rule.onNodeWithTag("publication_filter").performTextReplacement("IV-")
        rule.onNodeWithText("42").assertDoesNotExist()
        click("iv-A")
        waitText("返回原阅读位置")
        val last = line(2, 39)
        bodyText(last).assertIsDisplayed()
        assertEquals("目标末段应位于阅读边缘", edge, topPx(last), 2f)

        rule.onNodeWithContentDescription("阅读设置").performClick()
        rule.onNodeWithTag("novel_font_size").performSemanticsAction(SemanticsActions.SetProgress) { it(24f) }
        click("关闭")
        bodyText(last).assertIsDisplayed()
        click("返回原阅读位置")
        waitText(longText)
        bodyText(longText).assertIsDisplayed()
        val after = layout(longText)
        assertEquals(24f, after.layoutInput.style.fontSize.value, 0f)
        val expectedClip = after.getLineTop(after.getLineForOffset(character)) + partial
        assertEquals("字号变化后应恢复到含原字符的行及其裁切位置", expectedClip, edge - topPx(longText), 2f)
        rule.onNodeWithText("返回原阅读位置").assertDoesNotExist()
    }

    @Test fun retryAndHeadingOnlyLandmarkRejectStaleDestinationAndReturn() {
        failCatalogOnce.set(true)
        openReader()
        val original = line(1, 18)
        body.performScrollToIndex(19)
        val edge = topPx(original)
        click("目录")
        click("重新加载目录导航")
        click("书内导航")
        rule.onAllNodes(hasText("调查记录") and hasAnyAncestor(hasTestTag("publication_rows"))).assertCountEquals(0)
        wrongUrlChapter = 3
        click("附录入口")
        waitText("章节内容或位置已变化，请重新选择。")
        wrongUrlChapter = 0
        click("重试")
        waitText("返回原阅读位置")
        bodyText("附录题签").assertIsDisplayed()
        assertEquals(edge, topPx("附录题签"), 2f)

        staleChapter = 1
        click("返回原阅读位置")
        waitText("章节内容或位置已变化，请重新选择。")
        click("关闭")
        bodyText("附录题签").assertIsDisplayed()
        staleChapter = 0
        click("返回原阅读位置")
        waitText(original)
        assertEquals("返程重试应保留原位置", edge, topPx(original), 2f)
    }

    @Test fun emptyNavigationKeepsOrdinaryTocUsable() {
        emptyCatalog = true
        openReader()
        click("目录")
        waitText("目录（3 章）")
        rule.onNodeWithText("纸书页码").assertDoesNotExist()
        rule.onNodeWithText("书内导航").assertDoesNotExist()
        rule.onNodeWithText(titles[1]).performClick()
        waitText(line(2, 0))
        bodyText(line(2, 0)).assertIsDisplayed()
    }
}
