package com.webnovel.mobile

import android.view.KeyEvent
import android.net.Uri
import androidx.activity.compose.setContent
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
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
import java.net.Socket
import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicReference
import kotlin.concurrent.thread

class NovelJumpHistoryUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()
    private lateinit var server: ServerSocket
    private lateinit var gateway: EngineGateway
    private val titles = listOf("基准站手记", "水准测线", "断面复核", "观测附表")
    @Volatile private var order = titles.indices.toList()
    @Volatile private var revised = -1
    @Volatile private var legacyId = -1
    private val progress = AtomicReference<JSONObject>()
    private val quote = "校准读数"
    private val revisionNote = "修订版补入一项高程复核。"
    private val prefix = "📐" + "逐段复核水准测点的归算坐标。".repeat(40)
    private fun url(id: Int) = if (id == legacyId) "" else "local://survey/section?id=$id&sheet=1"
    private fun revision(id: Int) = "edition-$id-" + if (id == revised) "2" else "1"
    private fun line(id: Int, p: Int) = when {
        p == 9 && id in 0..1 -> (1..120).joinToString("") { "${titles[id]}的测点 ${it}，" }
        p == 25 && id == 2 -> prefix + quote + "。"
        else -> "${titles[id]}第 ${p + 1} 组观测值。"
    }

    private class HeldRead(val url: String) {
        val entered = CountDownLatch(1)
        val release = CountDownLatch(1)
        val finished = CountDownLatch(1)
    }
    private val hold = AtomicReference<HeldRead>()

    @Before fun start() {
        server = ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"))
        gateway = EngineGateway(rule.activity)
        thread(isDaemon = true) {
            while (!server.isClosed) try {
                val socket = server.accept()
                thread(isDaemon = true) { try { socket.use(::serve) } catch (_: IOException) { } }
            } catch (_: IOException) { }
        }
    }

    @After fun stop() {
        hold.get()?.release?.countDown()
        rule.activityRule.scenario.onActivity { it.setContent { } }
        gateway.close()
        server.close()
    }

    private fun chapter(id: Int, toc: List<Int>): JSONObject {
        val index = toc.indexOf(id) + 1
        val lines = (0..(if (id == 3) 1 else 36)).map { line(id, it) }
        val text = if (id == revised) listOf(revisionNote) + lines else lines
        return JSONObject().put("index", index).put("total", toc.size).put("name", titles[id])
            .put("url", url(id)).put("revision", revision(id)).put("downloaded", true)
            .put("reading_units", JSONObject().put("cjk_chars", 200).put("words", 5))
            .put("next", if (index < toc.size) index + 1 else JSONObject.NULL)
            .put("content", text.joinToString("\n"))
    }

    private fun location(id: Int, p: Int, start: Int, text: String) = JSONObject()
        .put("index", order.indexOf(id) + 1).put("url", url(id)).put("revision", revision(id))
        .put("title", titles[id]).put("paragraph", p).put("start", start).put("quote", text)

    private fun response(uri: Uri, body: String): Pair<Int, JSONObject> {
        val route = uri.path.orEmpty().removePrefix("/api/books/survey")
        val toc = order
        fun anchor(id: Int, p: Int, label: String) = JSONObject().put("index", toc.indexOf(id) + 1)
            .put("url", url(id)).put("revision", revision(id)).put("paragraph", p).put("label", label)
        val data = when {
            route == "" -> JSONObject().put("chapters", JSONArray(toc.map { id ->
                anchor(id, -1, titles[id]).put("name", titles[id]).put("downloaded", true).apply {
                    if (id == legacyId) remove("url")
                }
            }))
            route == "/publication-navigation" -> JSONObject()
                .put("pages", JSONArray().put(anchor(3, 1, "测绘第九页")))
                .put("landmarks", JSONArray().put(anchor(2, -1, "复核入口")))
            route.startsWith("/chapter/") -> {
                val expected = uri.getQueryParameter("chapter_url")
                val id = if (expected == null) toc.getOrNull(route.substringAfterLast('/').toInt() - 1)
                    else toc.singleOrNull { expected.isNotBlank() && url(it) == expected }
                if (id == null) return 409 to JSONObject()
                chapter(id, toc)
            }
            route == "/bookmarks" -> JSONObject().put("items", JSONArray().put(
                location(1, 12, 0, line(1, 12)).put("id", "survey-mark")))
            route == "/text-search" -> JSONObject().put("items", JSONArray().put(
                location(2, 25, prefix.codePointCount(0, prefix.length), quote)))
                .put("searched", 4).put("total", 4).put("missing", 0)
            route == "/locations/resolve" -> {
                val anchor = JSONObject(body).getJSONObject("anchor")
                val id = toc.single { url(it) == anchor.getString("url") }
                JSONObject().put("count", 1).put("items", JSONArray().put(anchor)).put("chapter", chapter(id, toc))
            }
            route == "/progress" -> {
                if (body.isNotBlank()) progress.set(JSONObject(body))
                JSONObject().put("ok", true)
            }
            else -> return 404 to JSONObject()
        }
        return 200 to data
    }

    private fun serve(socket: Socket) {
        val input = socket.getInputStream().bufferedReader(Charsets.ISO_8859_1)
        val uri = Uri.parse(input.readLine()?.split(' ')?.getOrNull(1) ?: return)
        var length = 0
        while (true) {
            val header = input.readLine().orEmpty()
            if (header.isEmpty()) break
            if (header.startsWith("Content-Length:", true)) length = header.substringAfter(':').trim().toInt()
        }
        val payload = CharArray(length)
        var pos = 0
        while (pos < length) {
            val count = input.read(payload, pos, length - pos)
            if (count < 0) return
            pos += count
        }
        val body = String(String(payload).toByteArray(Charsets.ISO_8859_1), Charsets.UTF_8)
        val (code, data) = response(uri, body)
        val gate = hold.get()?.takeIf { uri.getQueryParameter("chapter_url") == it.url && it.entered.count > 0 }
        try {
            if (gate != null) {
                gate.entered.countDown()
                gate.release.await() // Also released by @After if a UI assertion fails.
            }
            val bytes = data.toString().toByteArray()
            val head = "HTTP/1.1 $code Result\r\nContent-Type: application/json\r\nContent-Length: ${bytes.size}\r\nConnection: close\r\n\r\n"
            socket.getOutputStream().apply { write(head.toByteArray()); write(bytes); flush() }
        } finally {
            gate?.finished?.countDown()
        }
    }

    private fun open(short: Boolean = false) {
        val ep = EngineEndpoint("fixture", server.localPort, "")
        rule.activityRule.scenario.onActivity { activity -> activity.setContent {
            MaterialTheme {
                var reading by remember { mutableStateOf(true) }
                if (reading) {
                    val saved = remember { progress.get() }
                    NovelReaderScreen(gateway, ep, "survey", saved?.optInt("idx") ?: 1, saved?.optInt("pct") ?: 0,
                        onBack = { reading = false }, startUrl = saved?.optString("chapter_url") ?: url(0),
                        cachedOnly = short, timeBudgetMinutes = if (short) 5 else null)
                } else Button(onClick = { reading = true }) { Text("续读测绘手记") }
            }
        } }
        waitFor(bodyMatcher and hasText(line(0, 0)))
    }

    private val body get() = rule.onNodeWithTag("novel_chapter_body")
    private val bodyMatcher get() = hasAnyAncestor(hasTestTag("novel_chapter_body"))
    private fun waitFor(matcher: SemanticsMatcher) {
        rule.waitUntil(10_000) { rule.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }
    private fun click(text: String) {
        waitFor(hasText(text))
        rule.onNodeWithText(text).performClick()
    }
    private fun history() = rule.onNodeWithContentDescription("最近跳转").performClick()
    private fun historyAction(tag: String) {
        history()
        rule.onNodeWithTag("novel_jump_$tag").performClick()
    }
    private fun toc(id: Int, preview: Boolean = false) {
        click("目录")
        if (preview) click("临时翻阅已下载章节")
        val row = hasText(titles[id]) and hasAnyAncestor(hasTestTag("toc_list"))
        waitFor(row)
        rule.onNode(row).performClick()
    }
    private fun top(text: String) = with(rule.density) {
        rule.onNode(bodyMatcher and hasText(text)).getUnclippedBoundsInRoot().top.toPx()
    }
    private fun layout(text: String): TextLayoutResult {
        val found = mutableListOf<TextLayoutResult>()
        rule.onNode(bodyMatcher and hasText(text)).performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(found) }
        return found.single()
    }
    private val originGeometry = mutableMapOf<Int, String>()
    private fun geometry(text: String): String {
        val measured = layout(text)
        return "viewport=${body.getUnclippedBoundsInRoot()}, paragraph=${top(text)}, " +
            "textSize=${measured.size}, firstLine=${measured.getLineTop(0)}..${measured.getLineBottom(0)}"
    }
    private fun insideLongParagraph(id: Int, lineNumber: Int): Float {
        val text = line(id, 9)
        body.performScrollToIndex(10)
        val edge = top(text)
        val amount = layout(text).getLineTop(lineNumber) + 4f
        body.performSemanticsAction(SemanticsActions.ScrollBy) { it(0f, amount) }
        val actual = top(text)
        assertEquals("从段内一行的中间离开", edge - amount, actual, 2f)
        originGeometry[id] = geometry(text)
        return actual
    }
    private fun expectParagraph(id: Int, p: Int) = waitFor(bodyMatcher and hasText(line(id, p)))

    @Test fun recapRecoveryDoesNotResizeTheCanvasWhenDirectoryCoversReading() {
        open()
        // This HTTP fixture has no matching on-disk edition: wait for the
        // genuine recap recovery action rather than replacing the recorder.
        waitFor(hasTestTag("recap_record_retry"))
        val departure = insideLongParagraph(0, 7)
        val viewport = body.getUnclippedBoundsInRoot()
        click("目录")
        waitFor(hasTestTag("toc_list"))
        assertEquals("回顾提示隐去后正文画布不应变高", viewport, body.getUnclippedBoundsInRoot())
        assertEquals(departure, top(line(0, 9)), 2f)
        click("关闭")
        waitFor(hasTestTag("recap_record_retry"))
        assertEquals("回顾提示恢复后正文画布不应缩小", viewport, body.getUnclippedBoundsInRoot())
        assertEquals(departure, top(line(0, 9)), 2f)
    }

    @Test fun controllerPagesChaptersAndJumpBackUseDistinctActions() {
        open()
        fun scroll(): Float {
            val axis = body.fetchSemanticsNode().config[androidx.compose.ui.semantics.SemanticsProperties.VerticalScrollAxisRange]
            return rule.runOnIdle { axis.value() }
        }

        ControllerInput.move(y = 0.25f)
        assertEquals(0f, scroll(), 0f)
        ControllerInput.move(y = 0.9f)
        rule.waitUntil { scroll() > 0f }
        val first = scroll()
        ControllerInput.move(y = 0.5f)
        ControllerInput.move(y = 0.85f)
        assertEquals(first, scroll(), 0f)
        ControllerInput.move()
        ControllerInput.move(hatY = 1f)
        rule.waitUntil { scroll() > first }
        ControllerInput.move()

        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_R1, repeats = 3)
        expectParagraph(1, 0)
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_A)
        waitFor(hasTestTag("toc_list"))
        ControllerInput.press(KeyEvent.KEYCODE_DPAD_DOWN)
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_B)
        rule.onNodeWithTag("toc_list").assertDoesNotExist()
        expectParagraph(1, 0)
        history()
        rule.onNodeWithTag("novel_jump_row_0").assertDoesNotExist()
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_B)
        toc(3)
        expectParagraph(3, 0)
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_B, repeats = 2)
        expectParagraph(1, 0)
        toc(2)
        expectParagraph(2, 0)
        ControllerInput.press(KeyEvent.KEYCODE_BACK)
        expectParagraph(1, 0)
        ControllerInput.press(KeyEvent.KEYCODE_BUTTON_B)
        waitFor(hasText("续读测绘手记"))
    }

    @Test fun searchAndDirectoryReturnToActualDeparturesAndBranchFromSelectedRow() {
        open()
        val a = insideLongParagraph(0, 7)
        toc(1)
        expectParagraph(1, 0)
        val b = insideLongParagraph(1, 11)
        click("书签/查找")
        waitFor(hasText("1 枚书签"))
        rule.onNode(hasSetTextAction()).performTextInput(quote)
        click("查找")
        val hit = hasTestTag("read_loc_25_${prefix.codePointCount(0, prefix.length)}")
        waitFor(hasText("已列出 1 处", substring = true))
        rule.onNodeWithTag("location_rows").performScrollToNode(hit)
        rule.onNode(hit).performClick()
        val result = line(2, 25)
        expectParagraph(2, 25)
        val foundTop = top(result)
        val textLayout = layout(result)
        val hitY = textLayout.getLineTop(textLayout.getLineForOffset(prefix.length))
        body.performScrollToIndex(26)
        assertEquals("含补充字符的命中行确实位于阅读边缘", top(result) - hitY, foundTop, 2f)
        val departureLine = textLayout.getLineForOffset(prefix.length) - 3
        assertTrue(departureLine > 0)
        body.performSemanticsAction(SemanticsActions.ScrollBy) { it(0f, textLayout.getLineTop(departureLine) + 4f) }
        val c = top(result)
        assertTrue("回退前已读到命中行以外的位置", c > foundTop + 2f)

        historyAction("back")
        expectParagraph(1, 9)
        assertEquals("原位置 ${originGeometry[1]}；恢复 ${geometry(line(1, 9))}", b, top(line(1, 9)), 2f)
        historyAction("back")
        expectParagraph(0, 9)
        assertEquals(a, top(line(0, 9)), 2f)
        historyAction("forward")
        expectParagraph(1, 9)
        assertEquals(b, top(line(1, 9)), 2f)
        historyAction("forward")
        expectParagraph(2, 25)
        assertEquals("前进应返回离开时的行", c, top(result), 2f)

        history()
        rule.onNodeWithTag("novel_jump_row_2").assertIsSelected()
        rule.onNodeWithTag("novel_jump_row_3").assertDoesNotExist()
        rule.onNodeWithTag("novel_jump_row_0").performClick()
        expectParagraph(0, 9)
        toc(3, preview = true)
        waitFor(hasText("从这章开始读") and isEnabled())
        click("从这章开始读")
        expectParagraph(3, 0)
        history()
        rule.onNodeWithTag("novel_jump_row_1").assertIsSelected()
        rule.onNodeWithTag("novel_jump_row_2").assertDoesNotExist()
        rule.onNodeWithTag("novel_jump_forward").assertIsNotEnabled()
        click("关闭")
        click("上一章")
        expectParagraph(2, 0)
        body.performScrollToIndex(15)
        waitFor(hasText("3 / 4 · 38%"))
        rule.onNodeWithContentDescription("返回").performClick()
        click("续读测绘手记")
        expectParagraph(2, 14)
        waitFor(hasText("3 / 4 · 38%"))
        history()
        rule.onNodeWithTag("novel_jump_row_0").assertDoesNotExist()
        assertEquals(url(2), progress.get().getString("chapter_url"))
    }

    @Test fun normalReadingAndPreviewCancelStayOutOfHistoryAndShortPageReturnsToBookmark() {
        open()
        rule.onAllNodesWithText("下一章")[0].performClick()
        expectParagraph(1, 0)
        click("上一章")
        expectParagraph(0, 0)
        body.performScrollToIndex(7)
        toc(2, preview = true)
        click("回到原处")
        history()
        rule.onNodeWithTag("novel_jump_row_0").assertDoesNotExist()
        click("关闭")

        click("书签/查找")
        waitFor(hasText("1 枚书签"))
        val mark = hasTestTag("read_loc_12_0")
        rule.onNodeWithTag("location_rows").performScrollToNode(mark)
        rule.onNode(mark).performClick()
        expectParagraph(1, 12)
        val edge = top(line(1, 12))
        click("目录")
        click("纸书页码")
        click("测绘第九页")
        expectParagraph(3, 1)
        assertEquals("短章末段应可放到阅读边缘", edge, top(line(3, 1)), 2f)
        click("目录")
        click("书内导航")
        click("复核入口")
        expectParagraph(2, 0)
        click("返回原阅读位置")
        expectParagraph(3, 1)
        click("返回原阅读位置")
        expectParagraph(1, 12)
        assertEquals(edge, top(line(1, 12)), 2f)
        history()
        rule.onNodeWithTag("novel_jump_row_1").assertIsSelected()
        rule.onNodeWithTag("novel_jump_forward").assertIsEnabled()
    }

    @Test fun oldOrdinalResolvesByUrlAndFailedOrCancelledVisitsLeaveTheTrailUsable() {
        open()
        toc(1)
        expectParagraph(1, 0)
        order = listOf(3, 2, 1, 0)
        revised = 0
        historyAction("back")
        waitFor(hasText("章节内容或位置已变化，请重新选择。"))
        rule.onNodeWithTag("novel_jump_row_1").assertIsSelected()
        order = listOf(3, 2, 1)
        rule.onNodeWithTag("novel_jump_back").performClick()
        waitFor(hasText("原章节已移除或无法唯一定位，请重新选择。"))
        order = listOf(3, 2, 1, 0)
        revised = -1
        rule.onNodeWithTag("novel_jump_back").performClick()
        expectParagraph(0, 0)
        waitFor(hasText("4 / 4", substring = true))

        val gate = HeldRead(url(1))
        hold.set(gate)
        history()
        rule.onNodeWithTag("novel_jump_row_0").assertIsSelected()
        rule.onNodeWithTag("novel_jump_row_1").assert(hasText(titles[1]))
        rule.onNodeWithTag("novel_jump_forward").assertIsEnabled().performClick()
        // The click schedules a LaunchedEffect. Drive Compose frames while waiting for its HTTP request.
        rule.waitUntil(5_000) { gate.entered.count == 0L }
        rule.onNodeWithTag("novel_jump_forward").assertIsNotEnabled()
        click("关闭")
        toc(2)
        expectParagraph(2, 0)
        assertEquals("新跳转完成前，旧响应应仍在夹具中", 1L, gate.finished.count)
        gate.release.countDown()
        rule.waitUntil(5_000) { gate.finished.count == 0L }
        history()
        rule.onNodeWithTag("novel_jump_row_1").assertIsSelected().assert(hasText(titles[2]))
        rule.onNodeWithTag("novel_jump_row_2").assertDoesNotExist()
        rule.onNodeWithTag("novel_jump_forward").assertIsNotEnabled()
    }

    @Test fun previewConfirmationRechecksTheRevisionAndKeepsTheOriginalReadingPosition() {
        open()
        val departure = insideLongParagraph(0, 8)
        toc(2, preview = true)
        waitFor(hasText(line(2, 0)))
        revised = 2
        waitFor(hasText("从这章开始读") and isEnabled())
        click("从这章开始读")
        waitFor(hasText("章节内容或位置已变化，请重新选择。"))
        click("关闭")
        click("回到原处")
        assertEquals(departure, top(line(0, 9)), 2f)
        history()
        rule.onNodeWithTag("novel_jump_row_0").assertDoesNotExist()
    }

    @Test fun oneChapterWithoutUrlOpensFromDirectoryAndPreviewByOrdinal() {
        order = listOf(0)
        legacyId = 0
        open()
        body.performScrollToIndex(24)
        revised = 0
        toc(0)
        waitFor(bodyMatcher and hasText(revisionNote))
        body.performScrollToIndex(24)
        val departure = top(line(0, 22))

        toc(0, preview = true)
        waitFor(hasText(revisionNote) and hasAnyAncestor(isDialog()))
        click("回到原处")
        assertEquals(departure, top(line(0, 22)), 2f)
        toc(0, preview = true)
        waitFor(hasText(revisionNote) and hasAnyAncestor(isDialog()))
        revised = -1
        click("从这章开始读")
        expectParagraph(0, 0)
        rule.onNode(bodyMatcher and hasText(revisionNote)).assertDoesNotExist()
        history()
        waitFor(hasText("最近跳转"))
        rule.onNodeWithTag("novel_jump_row_0").assertDoesNotExist()
        rule.onNodeWithTag("novel_jump_back").assertDoesNotExist()
        rule.onNodeWithTag("novel_jump_forward").assertDoesNotExist()
    }

    @Test fun openingUrlLessRowPreservesAnExistingForwardBranch() {
        legacyId = 3
        open()
        toc(1)
        expectParagraph(1, 0)
        historyAction("back")
        expectParagraph(0, 0)
        toc(3)
        expectParagraph(3, 0)
        history()
        rule.onNodeWithTag("novel_jump_row_0").assertIsSelected().assert(hasText(titles[0]))
        rule.onNodeWithTag("novel_jump_row_1").assert(hasText(titles[1]))
        rule.onNodeWithTag("novel_jump_row_2").assertDoesNotExist()
        rule.onNodeWithTag("novel_jump_forward").assertIsEnabled().performClick()
        expectParagraph(1, 0)
        historyAction("back")
        expectParagraph(0, 0)
    }

    @Test fun timeBudgetReaderRetainsItsSingleChapterControls() {
        open(short = true)
        body.performScrollToIndex(10)
        rule.onNodeWithContentDescription("最近跳转").assertDoesNotExist()
        rule.onNodeWithText("目录").assertDoesNotExist()
        rule.onNodeWithText("书签/查找").assertDoesNotExist()
        rule.onAllNodesWithText("下一章").assertCountEquals(0)
        rule.onNodeWithContentDescription("返回").performClick()
        waitFor(hasText("续读测绘手记"))
        assertEquals(url(0), progress.get().getString("chapter_url"))
        assertTrue(progress.get().getInt("pct") > 0)
    }
}
