package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.lifecycle.Lifecycle
import java.util.concurrent.atomic.AtomicLong
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.io.IOException
import java.net.InetAddress
import java.net.ServerSocket
import java.util.UUID

class NovelReadingTimeUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val id = UUID.randomUUID().toString()
    private val title = "水准路线闭合差"
    private val nextTitle = "岸线高程复算"
    private val url = "https://survey.invalid/断面?line=2&datum=黄海#复测"
    private val head = "水准测量".repeat(150) // 600 characters in one wrapped paragraph.
    private val body = (listOf(head) + List(100) { "depth datum" }).joinToString("\n")
    private lateinit var ctx: Context
    private lateinit var files: File
    private lateinit var gateway: EngineGateway
    private var server: ServerSocket? = null
    @Volatile private var chapterQuery: Uri? = null

    @Before fun prepare() {
        files = File(ui.activity.cacheDir, "reading-time-$id").apply { mkdirs() }
        ctx = object : ContextWrapper(ui.activity) {
            override fun getFilesDir() = files
            override fun getSharedPreferences(name: String, mode: Int): SharedPreferences =
                super.getSharedPreferences(if (name == "novel_reading_pace") id else name, mode)
        }
        gateway = EngineGateway(ui.activity.applicationContext)
    }

    @After fun cleanup() {
        ui.activityRule.scenario.close()
        server?.close()
        gateway.close()
        ctx.deleteSharedPreferences(id)
        files.deleteRecursively()
    }

    private fun show(content: @androidx.compose.runtime.Composable () -> Unit) {
        ui.setContent {
            CompositionLocalProvider(LocalContext provides ctx) { MaterialTheme { content() } }
        }
    }

    private fun serve(text: String = body, chapterUrl: String = url, reported: NovelReadingUnits = NovelReadingUnits(600, 200),
                      secondChapter: Boolean = false): Int {
        val listener = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
        server = listener
        Thread {
            while (!listener.isClosed) try {
                listener.accept().use { socket ->
                    val input = socket.getInputStream().bufferedReader(Charsets.ISO_8859_1)
                    val path = input.readLine()?.split(' ')?.getOrNull(1) ?: return@use
                    var length = 0
                    while (true) {
                        val header = input.readLine().orEmpty()
                        if (header.isEmpty()) break
                        if (header.startsWith("Content-Length:", true)) length = header.substringAfter(':').trim().toInt()
                    }
                    var left = length
                    while (left > 0 && input.read() >= 0) left--
                    val row = JSONObject().put("index", 1).put("name", title).put("url", chapterUrl)
                        .put("revision", "levelling-1").put("downloaded", true)
                    val next = JSONObject().put("index", 2).put("name", nextTitle).put("url", "${url}-B")
                        .put("revision", "levelling-2").put("downloaded", true)
                    if (secondChapter) row.put("next", 2)
                    val response = when (path.substringBefore('?')) {
                        "/api/books/survey/chapter/1" -> {
                            chapterQuery = Uri.parse(path)
                            row.put("total", if (secondChapter) 2 else 1).put("content", "$title\n\n$text").put("reading_units",
                                JSONObject().put("cjk_chars", reported.cjkChars).put("words", reported.words))
                        }
                        "/api/books/survey/chapter/2" -> next.put("total", 2).put("content", text)
                            .put("reading_units", JSONObject().put("cjk_chars", reported.cjkChars).put("words", reported.words))
                        "/api/books/survey" -> JSONObject().put("chapters", JSONArray().put(row).apply {
                            if (secondChapter) put(next)
                        })
                        "/api/books/survey/publication-navigation" -> JSONObject().put("landmarks", JSONArray())
                            .put("pages", JSONArray().put(row.put("label", "测绘附表 17").put("paragraph", 100)))
                        else -> JSONObject().put("ok", true)
                    }
                    val bytes = response.toString().toByteArray()
                    socket.getOutputStream().apply {
                        write("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ${bytes.size}\r\nConnection: close\r\n\r\n".toByteArray())
                        write(bytes)
                        flush()
                    }
                }
            } catch (_: IOException) { }
        }.apply { isDaemon = true; start() }
        return listener.localPort
    }

    private fun waitText(text: String) {
        ui.waitUntil(10_000) { ui.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty() }
    }

    @Test fun normalReaderRecalculatesAtWrappedLinesParagraphBoundariesAndEnd() {
        val port = serve()
        show { NovelReaderScreen(gateway, EngineEndpoint("survey", port, ""), "survey", 1, 0, {}) }
        waitText("本章约剩 3 分钟")
        ui.onNodeWithTag("novel_reading_time").performClick()
        ui.onNodeWithTag("reading_cjk_cpm").performTextReplacement("49")
        ui.onNodeWithText("保存速度").assertIsNotEnabled()
        ui.onNodeWithTag("reading_cjk_cpm").performTextReplacement("50")
        ui.onNodeWithTag("reading_wpm").performTextReplacement("200")
        ui.onNodeWithText("保存速度").performScrollTo().performClick()
        waitText("本章约剩 13 分钟")
        val list = ui.onNodeWithTag("novel_chapter_body")
        list.performScrollToIndex(1)
        list.performTouchInput { swipe(center, center.copy(y = center.y - height * .65f), durationMillis = 600) }
        ui.waitUntil(5000) { (2..12).any { ui.onAllNodesWithText("本章约剩 $it 分钟").fetchSemanticsNodes().isNotEmpty() } }
        list.performScrollToIndex(2)
        waitText("本章约剩 1 分钟")
        list.performScrollToIndex(102)
        waitText("本章剩余 0 分钟")
        assertEquals(NovelReadingPace(50, 200), NovelReadingPace.load(ctx))
    }

    @Test fun originalPageJumpToLastParagraphKeepsItsUnreadTextAndReturnRestoresTime() {
        val port = serve()
        show { NovelReaderScreen(gateway, EngineEndpoint("survey", port, ""), "survey", 1, 0, {}) }
        waitText("本章约剩 3 分钟")
        ui.onNodeWithText("目录").performClick()
        waitText("纸书页码")
        ui.onNodeWithText("纸书页码").performClick()
        ui.onNodeWithText("测绘附表 17").performClick()
        waitText("返回原阅读位置")
        waitText("本章约剩 1 分钟")
        ui.onNodeWithText("返回原阅读位置").performClick()
        waitText("本章约剩 3 分钟")
    }

    @Test fun diskReaderSkipsImagesSharesPaceAndExplainsSparseMeasurements() {
        val dir = File(files, "runtime/books/survey").apply { mkdirs() }
        val marker = "水深图".repeat(50)
        val picture = JSONObject().put("file", "a".repeat(64) + ".png").put("alt", "潮位图")
        val unavailable = "〔外部插图未收录：潮位复核曲线〕"
        val entry = JSONObject().put("name", title).put("url", url).put("images", JSONObject().put(marker, picture))
            .put("unavailable_images", JSONArray().put(unavailable))
        File(dir, "_state.json").writeText(JSONObject().put("chapters", JSONArray().put(entry)).toString())
        File(dir, OfflineStore.cacheKeyOf(url) + ".cache").writeText("$title\n\n$head\n$marker\n$unavailable\n" +
            List(100) { "depth datum" }.joinToString("\n"))
        NovelReadingPace(100, 200).save(ctx)
        show { OfflineNovelReaderScreen("survey", 1, {}) }
        waitText("本章约剩 7 分钟")
        val status = ui.onNodeWithTag("novel_reading_time")
        status.performClick()
        ui.onNodeWithText("开始本章实测").performScrollTo().performClick()
        ui.onNodeWithTag("offline_novel_body").performScrollToIndex(2)
        waitText("本章约剩 1 分钟")
        status.performClick()
        ui.onNodeWithText("样本不足 30 秒", substring = true).performScrollTo().assertIsDisplayed()
        ui.onNodeWithText("采用实测速率").assertDoesNotExist()
        ui.onNodeWithText("关闭").performClick()
        ui.onNodeWithTag("offline_novel_body").performScrollToIndex(102)
        waitText("本章剩余 0 分钟")
    }

    private fun waitForActiveSample() {
        val active = hasTestTag("novel_reading_time") and hasStateDescription("实测计时中")
        ui.waitUntil(10_000) { ui.onAllNodes(active).fetchSemanticsNodes().isNotEmpty() }
    }

    @Test fun backgroundAndSettingsTimeAreExcludedFromAppliedCalibration() {
        val now = AtomicLong(1000)
        val chapter = ChapterContent(1, title, true, body, null, null, 1, url = url)
        show {
            CompositionLocalProvider(LocalNovelReadingClock provides now::get) {
                OfflineShortChapterReader("survey", chapter, {})
            }
        }
        waitText("本章约剩 3 分钟")
        val status = ui.onNodeWithTag("novel_reading_time")
        status.performClick()
        ui.onNodeWithText("开始本章实测").performScrollTo().performClick()
        waitForActiveSample()
        now.addAndGet(15_000)
        ui.activityRule.scenario.moveToState(Lifecycle.State.CREATED)
        now.addAndGet(600_000)
        ui.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
        waitForActiveSample()
        now.addAndGet(45_000)
        ui.onNodeWithTag("offline_novel_body").performScrollToIndex(1)
        waitText("本章约剩 1 分钟")
        status.performClick()
        val summary = ui.onNodeWithTag("novel_calibration_summary")
        val expected = "本次前台阅读 60 秒，已读 600 字、0 词。"
        summary.performScrollTo().assertTextEquals(expected)
        now.addAndGet(300_000)
        ui.onNodeWithText("关闭").performClick()
        waitForActiveSample()
        status.performClick()
        summary.performScrollTo().assertTextEquals(expected)
        ui.onNodeWithText("采用实测速率").performScrollTo().performClick()
        assertEquals(NovelReadingPace(600, 200), NovelReadingPace.load(ctx))
    }

    @Test fun chapterJumpDiscardsTheFirstSampleAndExcludesTimeInTheCatalog() {
        val now = AtomicLong(1000)
        val port = serve(secondChapter = true)
        show {
            CompositionLocalProvider(LocalNovelReadingClock provides now::get) {
                NovelReaderScreen(gateway, EngineEndpoint("survey", port, ""), "survey", 1, 0, {})
            }
        }
        val status = ui.onNodeWithTag("novel_reading_time")
        val start = ui.onNodeWithText("开始本章实测")
        waitText("本章约剩 3 分钟")
        status.performClick()
        start.performScrollTo().performClick()
        waitForActiveSample()
        now.addAndGet(35_000)
        ui.onNodeWithTag("novel_chapter_body").performScrollToIndex(2)
        waitText("本章约剩 1 分钟")
        ui.onNodeWithText("目录").performClick()
        waitText(nextTitle)
        now.addAndGet(600_000)
        ui.onNodeWithText(nextTitle).performClick()
        waitText("本章约剩 3 分钟")
        status.performClick()
        start.performScrollTo().assertIsEnabled().performClick()
        waitForActiveSample()
        now.addAndGet(60_000)
        ui.onNodeWithTag("novel_chapter_body").performScrollToIndex(2)
        waitText("本章约剩 1 分钟")
        status.performClick()
        ui.onNodeWithTag("novel_calibration_summary").performScrollTo()
            .assertTextEquals("本次前台阅读 60 秒，已读 600 字、0 词。")
    }

    @Test fun selectedChapterUsesExactUrlAndRatesAndNeverOpensAReplacement() {
        val port = serve(chapterUrl = "https://survey.invalid/other")
        NovelReadingPace(275, 185).save(ctx)
        show { NovelReaderScreen(gateway, EngineEndpoint("survey", port, ""), "survey", 1, 0, {},
            startUrl = url, cachedOnly = true, timeBudgetMinutes = 5) }
        waitText("返回筛选结果")
        assertEquals(url, chapterQuery!!.getQueryParameter("chapter_url"))
        assertEquals("5", chapterQuery!!.getQueryParameter("time_budget"))
        assertEquals("275", chapterQuery!!.getQueryParameter("cjk_cpm"))
        assertEquals("185", chapterQuery!!.getQueryParameter("wpm"))
        ui.onNodeWithTag("short_chapter_unavailable").assertIsDisplayed()
        ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
        ui.onNodeWithText("在线获取本章").assertDoesNotExist()
    }
}
