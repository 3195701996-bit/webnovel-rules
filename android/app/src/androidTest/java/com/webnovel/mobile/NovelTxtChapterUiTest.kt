package com.webnovel.mobile

import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest
import java.util.UUID

class NovelTxtChapterUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val context get() = ui.activity.applicationContext
    private var gateway: EngineGateway? = null
    private var fixture: SelfTestBook? = null
    private val pattern = "^测点[0-9]+$"
    private val form get() = ui.onNodeWithTag("novel_txt_chapter_form")

    @Before fun emulatorOnly() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1") { "测绘手记分章回归仅限模拟器" }
    }

    @After fun close() {
        ui.activityRule.scenario.close()
        gateway?.close()
        fixture?.cleanupFixtureOnly()
    }

    private fun waitFor(matcher: SemanticsMatcher) {
        ui.waitUntil(30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }

    private fun openTools() {
        val tools = hasTestTag("novel_tools_toggle")
        waitFor(tools)
        ui.onNode(tools).performScrollTo().performClick()
    }

    private fun openDialog() = ui.onNodeWithTag("novel_txt_chapters_button").performScrollTo().performClick()
    private fun click(text: String) = ui.onNodeWithText(text).performClick()
    private fun custom(value: String) {
        form.performScrollToNode(hasText("自定义规则"))
        click("自定义规则")
        ui.onNode(hasSetTextAction() and hasAnyAncestor(isDialog())).performTextReplacement(value)
    }

    private fun preview() {
        click("预览分章")
        waitFor(hasText("应用分章") and isEnabled())
    }

    private fun assertSample(text: String) {
        form.performScrollToNode(hasText(text, substring = true))
        ui.onNode(hasText(text, substring = true) and hasAnyAncestor(isDialog())).assertIsDisplayed()
    }

    @Test fun longSingleLineSurveyRestoresOriginalIdentity() = runBlocking {
        val engine = EngineGateway(context).also { gateway = it }
        val ep = (engine.connect() as EngineState.Ready).endpoint
        val input = File.createTempFile("survey-readings-", ".txt", context.cacheDir)
        val imported = try {
            input.bufferedWriter().use { out ->
                out.appendLine("测点01")
                val readings = "station ".repeat(1024)
                repeat(1025) { out.write(readings) }
                out.write("\n测点02\n已复核测站编号 ${UUID.randomUUID()}。")
            }
            uploadDocument(context, ep, Uri.fromFile(input), "/api/books/import?filename=survey-readings.txt")
        } finally {
            input.delete()
        }
        assertTrue(imported.getBoolean("created"))
        val book = imported.getString("key")
        fixture = SelfTestBook(book)
        suspend fun detail() =
            requireNotNull(EngineData.bookDetail(engine.httpText(ep.port, bookPath(book)).body))
        suspend fun split(rule: TxtChapterRule, count: Int) {
            val preview = engine.httpPost(ep.port, bookPath(book, "/txt-chapters/preview"),
                EngineData.txtChapterPreviewBody(rule)).parsed()
            assertEquals(count, preview.getInt("count"))
            val applied = engine.httpPost(ep.port, bookPath(book, "/txt-chapters/apply"),
                EngineData.txtChapterApplyBody(rule, preview.getString("revision"))).parsed()
            assertEquals(count, applied.getInt("count"))
        }
        val initial = detail().chapters.single()
        split(TxtChapterRule("custom", pattern), 2)
        assertEquals("测点02", detail().chapters.last().name)
        assertTrue(engine.httpText(ep.port, bookPath(book, "/chapter/2")).parsed()
            .getString("content").startsWith("已复核测站编号"))
        split(TxtChapterRule(), 1)
        assertEquals(initial.url, detail().chapters.single().url)
    }

    @Test fun importedSurveyTxtCanCancelApplyAndRestoreDefault() {
        val engine = EngineGateway(context).also { gateway = it }
        val ep = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        val source = File.createTempFile("survey-log-", ".txt", context.cacheDir)
        val north = "已完成北岸基点复测。"
        val south = "已完成南岸导线闭合检查。"
        val notes = "测点01\n$north\n测点02\n$south\n工作手记编号 ${UUID.randomUUID()}\n"
        val imported = try {
            source.writeText(notes)
            runBlocking { uploadDocument(context, ep, Uri.fromFile(source),
                "/api/books/import?filename=${Uri.encode("河岸测绘工作手记.txt")}") }
        } finally {
            source.delete()
        }
        assertTrue(imported.getBoolean("created"))
        val book = imported.getString("key")
        val digest = MessageDigest.getInstance("SHA-256").digest(notes.toByteArray()).joinToString("") { "%02x".format(it) }
        assertEquals("local_$digest", book)
        fixture = SelfTestBook(book)
        fun detail() = runBlocking { requireNotNull(EngineData.bookDetail(engine.httpText(ep.port, bookPath(book)).body)) }
        val before = detail()
        assertEquals(1, before.total)
        ui.setContent { MaterialTheme { BookDetailScreen(engine, ep, book, {}, { _, _, _ -> }) } }

        openTools()
        openDialog()
        ui.onNodeWithText("默认规则").assertIsSelected()
        custom(pattern)
        preview()
        assertSample("第 1 行 · 测点01")
        assertSample(north)
        assertSample("第 3 行 · 测点02")
        click("取消")
        assertEquals(before, detail())

        openDialog()
        ui.onNodeWithText("默认规则").assertIsSelected()
        custom(pattern)
        preview()
        custom("^测点0[12]$")
        ui.onNodeWithText("应用分章").assertDoesNotExist()
        custom(pattern)
        ui.onNodeWithText("应用分章").assertDoesNotExist()
        preview()
        click("应用分章")
        waitFor(hasText("目录 2 章", substring = true))
        val changed = detail()
        assertEquals(listOf("测点01", "测点02"), changed.chapters.map { it.name })
        assertEquals(TxtChapterRule("custom", pattern), changed.txtChapterRule)
        val body = runBlocking { engine.httpText(ep.port, bookPath(book, "/chapter/2")).parsed().getString("content") }
        assertTrue(body.contains(south))
        assertFalse(body.contains(north))

        openDialog()
        ui.onNodeWithText("自定义规则").assertIsSelected()
        ui.onNode(hasSetTextAction() and hasAnyAncestor(isDialog())).assertTextContains(pattern)
        click("默认规则")
        preview()
        click("应用分章")
        waitFor(hasText("目录 1 章", substring = true))
        assertEquals(before.chapters.map { it.name }, detail().chapters.map { it.name })
        assertEquals(TxtChapterRule(), detail().txtChapterRule)
    }

    @Test fun editedRuleAndConflictRequireFreshPreviewBeforeRetry() {
        val requests = mutableListOf<Pair<String, JSONObject>>()
        var applied = 0
        val previewJson = """{"ok":true,"revision":"修订1","count":8,"truncated":true,
            "chapters":[{"name":"测点01","line":2,"excerpt":"复核北岸水准点。"}]}"""
        val book = "河岸复测 手记"
        val previewPath = bookPath(book, "/txt-chapters/preview")
        val applyPath = bookPath(book, "/txt-chapters/apply")
        val engine = object : EngineGateway(context) {
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                requests.add(path to JSONObject(requireNotNull(json)))
                return when (requests.size) {
                    1 -> HttpText(200, previewJson)
                    2 -> HttpText(422, """{"error":"标题表达式无效"}""")
                    3 -> HttpText(200, previewJson)
                    4 -> HttpText(409, "{}")
                    5 -> HttpText(200, previewJson.replace("修订1", "修订2"))
                    else -> HttpText(200, """{"ok":true}""")
                }
            }
        }.also { gateway = it }
        ui.setContent { MaterialTheme {
            NovelTxtChapterDialog(TxtChapterRule(), engine, 1, book, onClose = {}, onApplied = { applied++ })
        } }
        preview()
        assertSample("共 8 章，预览前 1 章")
        custom("[")
        ui.onNodeWithText("应用分章").assertDoesNotExist()
        click("预览分章")
        assertSample("标题表达式无效")
        custom(pattern)
        preview()
        click("应用分章")
        assertSample("重新预览后再应用")
        ui.onNodeWithText("应用分章").assertDoesNotExist()
        ui.onNode(hasSetTextAction()).assertTextContains(pattern)
        preview()
        click("应用分章")
        ui.runOnIdle {
            assertEquals(1, applied)
            assertEquals(listOf(previewPath, previewPath, previewPath, applyPath, previewPath, applyPath), requests.map { it.first })
            assertEquals(listOf("修订1", "修订2"), requests.filter { it.first == applyPath }.map { it.second.getString("revision") })
            assertTrue(requests.filter { it.first == previewPath }.none { it.second.has("revision") })
            assertEquals("default", requests.first().second.getJSONObject("rule").getString("kind"))
            assertTrue(requests.drop(2).all {
                val rule = it.second.getJSONObject("rule")
                rule.getString("kind") == "custom" && rule.getString("pattern") == pattern
            })
        }
    }

    @Test fun epubAndOnlineDetailKeepExistingActions() {
        val book = mutableStateOf("测绘图册")
        val engine = object : EngineGateway(context) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                if (path.endsWith("/progress")) return HttpText(200, """{"ok":true}""")
                val epub = path == bookPath("测绘图册")
                val data = JSONObject("""{"chapters":[]}""").put("local_import", epub)
                    .put("original_format", if (epub) "epub" else JSONObject.NULL)
                return HttpText(200, data.toString())
            }
        }.also { gateway = it }
        ui.setContent { MaterialTheme { key(book.value) {
            BookDetailScreen(engine, EngineEndpoint("survey", 1, ""), book.value, {}, { _, _, _ -> })
        } } }
        openTools()
        ui.onNodeWithText("保存导入原文件").performScrollTo().assertIsDisplayed()
        ui.onNodeWithTag("novel_txt_chapters_button").assertDoesNotExist()
        ui.runOnIdle { book.value = "外业资料索引" }
        openTools()
        ui.onNodeWithTag("novel_metadata_button").performScrollTo().assertIsDisplayed()
        ui.onNodeWithTag("novel_txt_chapters_button").assertDoesNotExist()
    }
}
