package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalContext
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
import java.io.File
import java.security.MessageDigest
import java.util.UUID

class OfflineNovelReadingGuideUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    private val book = "港区测深技术记录"
    private val key = "local_" + "4".repeat(64)
    private val chapters = listOf("港池布点", "旧版测线表", "潮位改算", "成果校验")
    private val observation = (1..100).joinToString("") { "测站 ${it} 的归算水位已与基准面核对。" }
    private val plate = "潮位曲线图"
    private lateinit var files: File
    private lateinit var gateway: EngineGateway
    private lateinit var prefs: SharedPreferences
    private var previousMode: String? = null
    private var previousPosition: Int? = null
    private val progress get() = File(files, "runtime/book_progress.json")
    private val body get() = rule.onNodeWithTag("offline_novel_body")

    private fun url(index: Int) = "local://harbour/sounding/$index"
    private fun record(index: Int, row: Int) = "测线 $index 的第 $row 个水深读数已校核。"

    @Before fun prepare() {
        assertEquals("磁盘夹具仅在模拟器运行", "1", Shell.run("getprop ro.kernel.qemu").trim())
        val ctx = rule.activity.applicationContext
        files = File(ctx.cacheDir, "offline-guide-${UUID.randomUUID()}")
        val dir = File(files, "runtime/books/$key")
        check(dir.mkdirs())
        val chart = makeChart(dir)
        val entries = JSONArray()
        chapters.forEachIndexed { n, title ->
            val index = n + 1
            val entry = JSONObject().put("name", title).put("url", url(index))
            if (index == 3) entry.put("images", JSONObject().put(plate, chart))
            entries.put(entry)
            if (index != 2) {
                val rows = (1..52).map { record(index, it) }
                val lines = if (index == 3) listOf(observation, plate) + rows else rows
                File(dir, OfflineStore.cacheKeyOf(url(index)) + ".cache")
                    .writeText(title + "\n\n" + lines.joinToString("\n"))
            }
        }
        File(dir, "_state.json").writeText(JSONObject().put("chapters", entries)
            .put("book", JSONObject().put("name", book).put("author", "港区测绘组")).toString())
        // The saved index predates a catalog reorder. The URL still identifies chapter three.
        progress.writeText(JSONObject().put(key, JSONObject().put("idx", 1).put("pct", 46)
            .put("chapter_url", url(3)).put("name", chapters[2])).toString())
        prefs = ctx.getSharedPreferences("novel_reading_guide", Context.MODE_PRIVATE)
        previousMode = prefs.getString("mode", null)
        previousPosition = if (prefs.contains("position")) prefs.getInt("position", 0) else null
        gateway = EngineGateway(ctx)
    }

    private fun makeChart(dir: File): JSONObject {
        val bitmap = Bitmap.createBitmap(160, 48, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bitmap)
        canvas.drawColor(Color.WHITE)
        val pen = Paint().apply { color = Color.BLUE; strokeWidth = 2f }
        listOf(33, 24, 14, 9, 16, 26, 36, 40, 34).zipWithNext().forEachIndexed { i, (a, b) ->
            canvas.drawLine(20f * i, a.toFloat(), 20f * (i + 1), b.toFloat(), pen)
        }
        val assets = File(dir, "assets").apply { mkdirs() }
        val file = File(assets, "7".repeat(64) + ".png")
        file.outputStream().use { check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)) }
        bitmap.recycle()
        return JSONObject().put("file", file.name).put("alt", plate).put("width", 160).put("height", 48)
    }

    @After fun cleanup() {
        if (::gateway.isInitialized) gateway.close()
        if (::prefs.isInitialized) {
            val edit = prefs.edit().putString("mode", previousMode)
            previousPosition?.let { edit.putInt("position", it) } ?: edit.remove("position")
            edit.apply()
        }
        if (::files.isInitialized) files.deleteRecursively()
    }

    private fun openFromDisk(mode: NovelGuideMode, position: Int = 35, resume: Boolean = true) {
        NovelGuideSettings(rule.activity).update(NovelGuidePrefs(mode, position))
        rule.activityRule.scenario.onActivity { activity ->
            val isolated = object : ContextWrapper(activity) { override fun getFilesDir() = files }
            activity.setContent {
                CompositionLocalProvider(LocalContext provides isolated) {
                    MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                        AppShell(gateway, EngineState.Failed("离线验收", "引擎未就绪"), "", onRetry = {})
                    }
                }
            }
        }
        waitFor(hasTestTag("offline_shelf"))
        rule.onNodeWithTag("offline_shelf").performScrollToNode(hasText(book))
        rule.onNodeWithText(book).performClick()
        waitFor(hasTestTag("book_detail_list"))
        if (resume) {
            rule.onNodeWithTag("disk_resume").performClick()
            // 46% of 54 paragraphs is index 24 (two leading paragraphs, then reading 23).
            waitFor(hasText(record(3, 23)))
            rule.onNodeWithText(record(3, 23)).assertIsDisplayed()
            body.performScrollToIndex(0)
        }
    }

    private fun waitFor(matcher: SemanticsMatcher) {
        rule.waitUntil(15_000) { rule.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }

    private fun settings() = rule.onNodeWithContentDescription("阅读辅助").performClick()
    private fun close() = rule.onNodeWithText("关闭").performClick()
    private fun focused(text: String) {
        waitFor(hasText(text) and hasStateDescription("当前聚焦段落"))
        rule.onNode(hasStateDescription("当前聚焦段落")).assertTextEquals(text)
    }

    private fun rulerLine(percent: Int): Int {
        val text = rule.onNodeWithText(observation)
        val layouts = mutableListOf<TextLayoutResult>()
        text.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val viewport = body.getUnclippedBoundsInRoot()
        val y = with(rule.density) {
            (viewport.top + (viewport.bottom - viewport.top) * (percent / 100f) -
                text.getUnclippedBoundsInRoot().top).toPx()
        }
        val line = layouts.single().getLineForVerticalPosition(y)
        text.assert(hasStateDescription("标尺在段内第 ${line + 1} 行"))
        return line
    }

    @Test fun resumesDiskChapterWithSharedRulerAndCanAdjustOrDisableIt() {
        val saved = progress.readBytes()
        openFromDisk(NovelGuideMode.Line, 25)
        waitFor(hasText(observation))
        rule.onNodeWithText(chapters[2]).assertIsDisplayed()
        val upper = rulerLine(25)
        settings()
        rule.onNodeWithText("行标尺").assertIsSelected()
        rule.onNodeWithContentDescription("标尺位置").performScrollTo()
            .performSemanticsAction(SemanticsActions.SetProgress) { it(80f) }
        close()
        val lower = rulerLine(80)
        assertTrue(lower > upper)
        body.performTouchInput { swipe(center, center.copy(y = center.y - height * .25f), 450) }
        assertTrue(rulerLine(80) > lower)
        settings()
        rule.onNodeWithText("关闭辅助").performScrollTo().performClick()
        close()
        rule.onNodeWithText(observation).assert(SemanticsMatcher.keyNotDefined(SemanticsProperties.StateDescription))
        assertEquals(NovelGuidePrefs(NovelGuideMode.Off, 80), NovelGuideSettings(rule.activity).value)
        assertArrayEquals(saved, progress.readBytes())
    }

    private fun snapshot() = files.walkTopDown().filter {
        it.isFile && it != File(files, "runtime/recent_widget_position.json")
    }.associate {
        it.relativeTo(files).path to MessageDigest.getInstance("SHA-256").digest(it.readBytes()).toList()
    }

    @Test fun focusSkipsPlateAndChapterControlsFollowDownloadedIndices() {
        val original = snapshot()
        openFromDisk(NovelGuideMode.Off)
        waitFor(hasText(observation))
        settings()
        rule.onNodeWithText("逐段聚焦").performScrollTo().performClick()
        close()
        focused(observation)
        rule.onNodeWithText("上一段").assertIsNotEnabled()
        rule.onNodeWithText("下一段").performClick()
        focused(record(3, 1))
        rule.onNodeWithText("上一段").performClick()
        focused(observation)
        body.performScrollToIndex(1)
        waitFor(hasContentDescription(plate))
        rule.onNodeWithContentDescription(plate).assertIsDisplayed()
        body.performScrollToIndex(8)
        focused(record(3, 7))
        rule.onNodeWithText("上一章").performClick()
        focused(record(1, 1))
        rule.onNodeWithText("上一章").assertIsNotEnabled()
        rule.onNodeWithText("下一章").performClick()
        focused(observation)
        rule.onNodeWithTag("offline_toc").performClick()
        rule.onNodeWithText("已下载章节（4 章中 3 章）").assertIsDisplayed()
        rule.onNodeWithText("第 2 章").assertDoesNotExist()
        rule.onNodeWithText("第 4 章").performClick()
        focused(record(4, 1))
        rule.onNodeWithText("下一章").assertIsNotEnabled()
        rule.onNodeWithContentDescription("返回").performClick()
        waitFor(hasTestTag("book_detail_list"))
        assertEquals(original, snapshot())
    }

    @Test fun unresolvedProgressStillOpensTheDownloadedTocForManualSelection() {
        val records = JSONObject(progress.readText())
        records.getJSONObject(key).put("chapter_url", url(9))
        progress.writeText(records.toString())
        val saved = progress.readBytes()
        openFromDisk(NovelGuideMode.Paragraph, resume = false)
        rule.onNodeWithTag("disk_resume").assertDoesNotExist()
        body.assertDoesNotExist()
        rule.onNodeWithTag("disk_chapter_3").performClick()
        focused(observation)
        assertArrayEquals(saved, progress.readBytes())
    }
}
