package com.webnovel.mobile

import android.graphics.Bitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID

class SourceRuleEditorUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val uid = "qa_rules_" + UUID.randomUUID().toString().take(8)
    private val source get() = File(ctx.filesDir, "runtime/sources/$uid.json")
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private val name = "原生规则样本"
    private val base = "https://example.org"
    private val path get() = "/api/sources/$uid/rule-editor"
    private val html = (1..70).joinToString("", "<ul>", "</ul>") { "<li><a href='/book/$it'>沿岸第${it}册</a></li>" }

    @Before fun seed() {
        Assume.assumeTrue(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        val data = JSONObject().put("uid", uid).put("bookSourceName", name).put("bookSourceUrl", base)
            .put("searchUrl", "/?q={{key}}").put("enabled", false)
            .put("ruleSearch", JSONObject().put("bookList","li").put("name","b@text").put("bookUrl","a@href").put("author","i@text"))
            .put("ruleBookInfo", JSONObject().put("name","h1@text"))
            .put("ruleToc", JSONObject().put("chapterList","li").put("chapterName","a@text").put("chapterUrl","a@href"))
            .put("ruleContent", JSONObject().put("content","article@text"))
        assertFalse(source.exists())
        source.parentFile!!.mkdirs()
        source.writeText(data.toString())
    }
    @After fun remove() {
        if (!::ep.isInitialized) return
        ui.activityRule.scenario.close()
        gateway.close()
        source.delete()
        File(source.parentFile, ".rule-history/$uid").deleteRecursively()
    }

    private fun waitFor(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 45_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun tap(name: String) = waitFor(hasText(name) and hasClickAction()).performClick()
    private fun tagged(tag: String) = waitFor(hasTestTag(tag))
    private fun row(tag: String): SemanticsNodeInteraction {
        tagged("rule_editor").performScrollToNode(hasTestTag(tag))
        return tagged(tag)
    }
    private fun set(tag: String, value: String) {
        val node = row(tag)
        node.performTextReplacement(value)
        node.assertTextContains(value)
        // Finish the field before scrolling to another section. A rising IME can
        // otherwise bring its caret back into view during the test's scroll.
        ui.activityRule.scenario.onActivity {
            androidx.core.view.WindowCompat.getInsetsController(it.window, it.window.decorView).hide(WindowInsetsCompat.Type.ime())
        }
        ui.waitUntil("收起字段键盘", 8_000) {
            ui.runOnIdle { ViewCompat.getRootWindowInsets(ui.activity.window.decorView)
                ?.isVisible(WindowInsetsCompat.Type.ime()) != true }
        }
    }
    private fun scan(text: String) {
        val match = hasText(text, substring = true)
        tagged("rule_results").performScrollToNode(match)
        waitFor(match).assertIsDisplayed()
    }
    private fun stage(id: String) {
        row("rule_stages").performClick()
        tagged("rule_stage_$id").performClick()
    }
    private fun open(id: String = uid) {
        tap("设置")
        waitFor(hasText("书源管理") and hasClickAction()).performScrollTo().performClick()
        val target = "source_rules_$id"
        tagged("book_sources").performScrollToNode(hasTestTag(target))
        tagged(target).performClick()
        tagged("rule_stages")
    }
    private fun document() = runBlocking {
        val r = gateway.httpText(ep.port, path)
        assertEquals(r.body.take(180), 200, r.code)
        JSONObject(r.body)
    }
    private fun externalChange(stage: String, rule: String) = runBlocking {
        val dto = document()
        val reply = gateway.httpPost(ep.port, path, JSONObject()
            .put("revision", dto.get("revision")).put("stage", stage)
            .put("rules", JSONObject().put("name", rule)).toString())
        assertEquals(reply.body.take(180), 200, reply.code)
    }
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun shot(label: String) {
        ui.waitForIdle()
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        automation.waitForIdle(200, 3000)
        val image = automation.takeScreenshot()
        try {
            val config = ui.activity.resources.configuration
            val width = config.screenWidthDp
            val scale = config.fontScale
            File(ctx.getExternalFilesDir(null), "rule-${width}dp-${scale}x-$label.png").outputStream().use {
                assertTrue(image.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { image.recycle() }
    }

    @Test fun stagesPreviewWithoutWritingThenResolveConcurrentSave() {
        val before = source.readBytes()
        open()
        stage("toc")
        row("rule_paste").performClick()
        set("rule_sample", "<ul><li><a href='/chapter/2'>第二章 雾潮</a></li></ul>")
        tagged("rule_preview").performClick()
        scan("第二章 雾潮")
        scan("$base/chapter/2")
        back()
        stage("content")
        set("rule_field_content", "$.passage")
        row("rule_paste").performClick()
        set("rule_sample", """{"passage":"月光落在纸上"}""")
        tagged("rule_preview").performClick()
        scan("月光落在纸上")
        back()
        stage("search")
        row("rule_url").assertTextContains(base, substring = true)
        set("rule_field_name", "a@text")
        row("rule_paste").performClick()
        set("rule_sample", html)
        tagged("rule_preview").performClick()
        scan("仅抽查前 64 行")
        scan("沿岸第1册")
        shot("HTML命中")
        scan("未命中")
        assertArrayEquals(before, source.readBytes())
        back()
        ui.activityRule.scenario.recreate()
        row("rule_field_name").assertTextContains("a@text")
        row("rule_sample").assertTextContains("沿岸第70册", substring = true)
        externalChange("detail", "header@text")
        externalChange("search", "span@text")
        tagged("rule_save").performClick()
        waitFor(hasText("草稿已保留", substring = true))
        tap("保留草稿")
        tagged("rule_save").assertIsNotEnabled()
        tagged("rule_editor").performScrollToNode(hasText("核对最新规则"))
        tap("核对最新规则")
        tap("知道了")
        row("rule_field_name").assertTextContains("a@text")
        waitFor(hasText("当前版本：span@text")).assertIsDisplayed()
        shot("冲突核对")
        tagged("rule_save").performClick()
        tap("知道了")
        val stored = JSONObject(source.readText())
        assertEquals("a@text", stored.getJSONObject("ruleSearch").getString("name"))
        assertEquals("header@text", stored.getJSONObject("ruleBookInfo").getString("name"))
        assertEquals("article@text", stored.getJSONObject("ruleContent").getString("content"))
        assertFalse(stored.getBoolean("enabled"))
        stage("content")
        row("rule_field_content").assertTextContains("$.passage")
        back(); tap("继续编辑")
        row("rule_field_content").assertTextContains("$.passage")
        tagged("rule_editor").performScrollToNode(hasText("返回书源管理"))
        tap("返回书源管理"); tap("放弃并返回")
        tagged("source_rules_$uid").assertIsDisplayed()
    }

    @Test fun keyboardAndAdapterPreview() {
        val adapter = "zh.wikisource.org"
        open(adapter)
        waitFor(hasText("此源实际采集使用内置适配器", substring = true))
        stage("detail")
        set("rule_field_name", "h1@text")
        set("rule_url", "https://zh.wikisource.org/wiki/Test")
        row("rule_url").performImeAction()
        row("rule_paste").performClick()
        tagged("rule_preview").assertIsNotEnabled()
        row("rule_sample").performScrollTo().performTouchInput { click() }
        ui.waitUntil("系统软键盘展开", 10_000) {
            ui.runOnIdle { ViewCompat.getRootWindowInsets(ui.activity.window.decorView)
                ?.isVisible(WindowInsetsCompat.Type.ime()) == true }
        }
        tagged("rule_sample").performTextInput("<h1>适配器样本</h1>")
        Shell.run("input keyevent KEYCODE_MOVE_END")
        Shell.run("input text Probe")
        tagged("rule_sample").assertTextContains("Probe", substring = true)
        val preview = tagged("rule_preview").assertIsDisplayed().assertIsEnabled()
        val bottom = preview.fetchSemanticsNode().boundsInWindow.bottom
        val keyboardTop = ui.runOnIdle {
            val view = ui.activity.window.decorView
            view.height - ViewCompat.getRootWindowInsets(view)!!.getInsets(WindowInsetsCompat.Type.ime()).bottom
        }
        assertTrue("试跑键应在软键盘上方，按钮底部=$bottom 键盘顶部=$keyboardTop", bottom <= keyboardTop + 1)
        shot("系统键盘")
        // The actions remain reachable while editing the last multiline field.
        tagged("rule_save").assertIsNotEnabled()
        tagged("rule_preview").assertIsDisplayed().performClick()
        scan("适配器样本")
        back()
        set("rule_field_name", "h6@text")
        tagged("rule_preview").performClick()
        scan("试跑未通过")
        scan("未命中")
        back()
        set("rule_url", "invalid-sample-address")
        tagged("rule_preview").performClick()
        waitFor(hasText("HTTP 400", substring = true))
        tap("知道了")
        row("rule_sample").assertTextContains("适配器样本", substring = true)
        tagged("rule_save").assertIsNotEnabled()
        back(); tap("放弃并返回")
        tagged("source_rules_$adapter").assertIsDisplayed()
    }

    @Test fun fetchOnePublicSampleUrl() {
        Assume.assumeTrue(InstrumentationRegistry.getArguments().getString("ruleLiveUrl") == "true")
        open()
        stage("detail")
        set("rule_field_name", "h1@text")
        val html = "<html><h1>Rule Sample Title</h1></html>"
        val id = android.util.Base64.encodeToString(html.toByteArray(), android.util.Base64.NO_WRAP)
        set("rule_url", "https://httpbingo.org/base64/" + android.net.Uri.encode(id))
        row("rule_url").performImeAction()
        tagged("rule_preview").performClick()
        scan("Rule Sample Title")
        shot("地址试跑")
        back()
        set("rule_url", "https://httpbingo.org/status/503")
        tagged("rule_preview").performClick()
        waitFor(hasText("HTTP 502", substring = true))
        tap("知道了")
        row("rule_url").assertTextContains("https://httpbingo.org/status/503")
    }
}
