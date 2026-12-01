package com.webnovel.mobile

import android.content.ContentValues
import android.content.Context
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.net.Uri
import android.provider.MediaStore
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import org.junit.runner.RunWith
import java.io.File
import java.util.UUID

@RunWith(AndroidJUnit4::class)
class NovelReplacementRulesUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx: Context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val key = "QA066-" + UUID.randomUUID().toString().take(8)
    private val name = "海港推书手记-$key"
    private val chapter = "第一章 雾港来信"
    private val story = "她推开雾港书店的门，借走了那本航海志。"
    private val note = "读者来信：很喜欢这段写潮水的故事。"
    private val advert = "书末互推：《潮汐来信》，周日见。"
    private val footer = "卷末书单到此为止"
    private val original get() = "$chapter\n\n$story\n$note\n$advert\n$footer"
    private val rules = listOf(NovelReplacement("literal", "雾港", "北港"),
        NovelReplacement("line", footer, ""), NovelReplacement("line_prefix", "书末互推：", ""))
    private val books = mutableListOf<File>()
    private val docs = mutableListOf<Uri>()
    private val outputs = mutableListOf<String>()
    private lateinit var engine: EngineGateway
    private lateinit var cache: File
    private val port get() = requireNotNull(engine.currentEndpoint()).port

    private fun seed(id: String, title: String, uid: String?, local: Boolean = false): File {
        val dir = File(ctx.filesDir, "runtime/books/$id")
        check(dir.mkdirs())
        books += dir
        val url = "https://reader.invalid/$id/1"
        val book = JSONObject().put("name", title).put("author", "合成作者")
            .put("book_url", if (local) "urn:webnovel:local:$id" else "https://reader.invalid/$id")
        if (uid != null) book.put("source_uid", uid).put("source_name", "海港书社")
        val state = JSONObject().put("book", book)
            .put("chapters", JSONArray().put(JSONObject().put("name", chapter).put("url", url)))
            .put("completed", JSONArray().put(url)).put("failed", JSONObject())
            .put("updated_at", "2026-01-01T00:00:00")
        File(dir, "_state.json").writeText(state.toString())
        return File(dir, TextPurifyUiTest.cacheKeyOf(url) + ".cache").apply { writeText(original) }
    }

    @Before fun start() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        cache = seed(key, name, key)
        engine = EngineGateway(ctx)
        assertTrue(runBlocking { engine.connect() } is EngineState.Ready)
    }

    @After fun finish() {
        if (::engine.isInitialized) engine.close()
        docs.forEach { ctx.contentResolver.delete(it, null, null) }
        outputs.forEach { Shell.run("rm -f /sdcard/Download/$it") }
        books.forEach { it.deleteRecursively() }
    }

    private fun current(id: String = key) = readRuleSet(runBlocking {
        engine.httpText(port, bookPath(id, "/reclean/rules"))
    })
    private fun save(set: NovelRuleSet, rows: List<NovelReplacement>) = readRuleSet(runBlocking {
        engine.httpPost(port, bookPath(key, "/reclean/rules"), ruleDocument(rows).put("revision", set.revision).toString())
    })
    private fun has(label: String) = ui.onAllNodesWithText(label, substring = true).fetchSemanticsNodes().isNotEmpty()
    private fun waitText(label: String) = ui.waitUntil(45_000) { has(label) }
    private fun click(label: String) { ui.onNodeWithText(label).performScrollTo().performClick() }
    private fun ruleRow(label: String) {
        ui.onNodeWithTag("replacement_list").performScrollToNode(hasText(label))
        click(label)
    }
    private fun openManager(title: String = name) {
        ui.openCachedShelf()
        waitText(title)
        click(title)
        ui.waitUntil(30_000) { ui.onAllNodesWithTag("book_detail_list").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag("book_detail_list").performScrollToNode(hasTestTag("novel_replacement_rules"))
        ui.onNodeWithTag("novel_replacement_rules").performClick()
        waitText("生效范围")
    }
    private fun importDocument(filename: String, content: String) {
        val resolver = ctx.contentResolver
        val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, filename)
            put(MediaStore.MediaColumns.MIME_TYPE, "application/json")
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }))
        docs += uri
        requireNotNull(resolver.openOutputStream(uri)).bufferedWriter().use { it.write(content) }
        resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
        selectRuleFile(filename)
    }
    private fun selectRuleFile(filename: String) {
        ruleRow("导入 JSON")
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        ui.pickDocumentNode {
            it.viewIdResourceName == "android:id/title" && it.text?.toString() in setOf("Downloads", "下载", "下载内容")
        }
        ui.pickDocumentNode { it.text?.toString() == filename }
    }
    private fun saveDocument(label: String, filename: String): String {
        outputs += filename
        click(label)
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" }
        waitText("已导出")
        val result = Shell.run("cat /sdcard/Download/$filename")
        assertFalse(result.startsWith("cat:"))
        return result
    }

    @Test fun fileRoundTripCleanExportAndRecover() {
        openManager()
        assertTrue(has("同书源作品共用规则"))
        importDocument("$key-import.json", ruleDocument(rules).toString())
        waitText("用文件替换当前草稿")
        ui.onNodeWithText("导入到草稿").performClick()
        ruleRow("新增规则")
        ui.onNodeWithTag("replacement_find").performScrollTo().performTextInput("本书不存在的推荐语")
        for ((requested, expected) in listOf(
            ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE to Configuration.ORIENTATION_LANDSCAPE,
            ActivityInfo.SCREEN_ORIENTATION_PORTRAIT to Configuration.ORIENTATION_PORTRAIT,
        )) {
            ui.activityRule.scenario.onActivity { it.requestedOrientation = requested }
            ui.waitUntil(15_000) { ui.activity.resources.configuration.orientation == expected }
            waitText("编辑第 4 条规则")
        }
        ui.activityRule.scenario.recreate()
        waitText("编辑第 4 条规则")
        assertTrue(has("本书不存在的推荐语"))
        click("加入草稿")
        val all = rules + NovelReplacement("literal", "本书不存在的推荐语", "")
        ruleRow("导出当前规则")
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        ui.waitUntil(15_000) { automation.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        Shell.run("input keyevent KEYCODE_BACK")
        waitText("有未保存的规则草稿")
        val output = saveDocument("导出当前规则", "$key-rules.json")
        assertEquals(setOf("version", "rules"), JSONObject(output).keys().asSequence().toSet())
        assertEquals(all, readRuleFile(output.byteInputStream()))
        ruleRow("删除第 4 条")
        selectRuleFile("$key-rules.json")
        waitText("用文件替换当前草稿")
        ui.onNodeWithText("保留当前草稿").performClick()
        ui.onNodeWithTag("replacement_list").performScrollToNode(hasText("编辑第 3 条"))
        selectRuleFile("$key-rules.json")
        waitText("用文件替换当前草稿")
        ui.onNodeWithText("导入到草稿").performClick()
        assertEquals(emptyList<NovelReplacement>(), current().rules)
        assertEquals(original, cache.readText())
        ruleRow("保存规则")
        waitText("规则已保存")
        assertEquals(all, current().rules)
        assertEquals(original, cache.readText())
        ruleRow("预览本书正文变更")
        waitText("净化已下载正文？")
        ui.onNodeWithTag("reclean_preview_content").performScrollToNode(hasText("规则 4 · 未命中"))
        ui.onNodeWithTag("reclean_preview_content").performScrollToNode(hasTestTag("clean_diff_1"))
        ui.onNodeWithTag("clean_diff_1").performClick()
        waitText("本章生效规则")
        assertTrue(has("自定义规则 1"))
        assertEquals(original, cache.readText())
        ui.onNodeWithText("返回章节列表").performClick()
        ui.onNodeWithTag("reclean_confirm").performClick()
        ui.waitUntil(30_000) { cache.readText().contains("北港书店") }
        waitText("已净化 1 章")
        ui.onNodeWithTag("book_detail_list").performScrollToNode(hasText("导出 TXT"))
        val txt = saveDocument("导出 TXT", "$name.txt")
        assertTrue(txt.contains(chapter))
        assertFalse(txt.contains("第一章 北港来信"))
        assertTrue(txt.contains(story.replace("雾港", "北港")))
        assertTrue(txt.contains(note))
        assertFalse(txt.contains(advert))
        assertFalse(txt.contains(footer))
        click("正文替换规则")
        waitText("生效范围")
        ruleRow("恢复清洗前原文")
        val response = runBlocking { engine.httpText(port, bookPath(key, "/reclean/recovery")) }
        val id = JSONObject(response.body).getJSONArray("items").getJSONObject(0).getString("id")
        val pick = "novel_recovery_pick_$id"
        ui.waitUntil(30_000) { ui.onAllNodesWithTag(pick).fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag(pick).performScrollTo().performClick()
        ui.onNodeWithTag("novel_recovery_confirm").performClick()
        waitText("预览通过")
        assertTrue(cache.readText().contains("北港书店"))
        ui.onNodeWithTag("novel_recovery_confirm").performClick()
        waitText("已恢复 1 项")
        assertEquals(original, cache.readText())
        val restored = runBlocking { engine.httpText(port, bookPath(key, "/txt")) }
        assertTrue(restored.ok && restored.body.contains(chapter) && restored.body.contains(story) && restored.body.contains(advert))
    }

    @Test fun staleSharedDraftAndBookScope() {
        seed("${key}B", "同源合成本", key)
        seed("${key}L", "本地合成本", key, local = true)
        seed("${key}N", "无源合成本", null)
        val old = current()
        assertTrue(old.rules.isEmpty())
        assertEquals("source", current("${key}B").scope)
        for (id in listOf("${key}L", "${key}N")) assertEquals("book", current(id).scope)
        openManager()
        ruleRow("新增规则")
        ui.onNodeWithTag("replacement_find").performScrollTo().performTextInput("海港临时书单")
        click("加入草稿")
        ruleRow("编辑第 1 条")
        ui.onNodeWithTag("replacement_value").performScrollTo().performTextInput("书单")
        ui.onNodeWithText("取消编辑").performScrollTo().assertIsDisplayed().performClick()
        ui.onNodeWithText("继续编辑").performClick()
        click("加入草稿")
        ruleRow("删除第 1 条")
        ruleRow("新增规则")
        ui.onNodeWithTag("replacement_find").performScrollTo().performTextInput("保留此草稿")
        click("加入草稿")
        save(old, rules)
        ruleRow("保存规则")
        waitText("草稿仍在")
        assertEquals(rules, current("${key}B").rules)
        assertTrue(current("${key}L").rules.isEmpty() && current("${key}N").rules.isEmpty())
        assertEquals(original, cache.readText())
        ruleRow("重新载入")
        ui.onNodeWithText("继续编辑").performClick()
        ui.onNodeWithTag("replacement_list").performScrollToNode(hasText("查找：保留此草稿"))
        ruleRow("重新载入")
        ui.onNodeWithText("放弃修改").performClick()
        ui.onNodeWithTag("replacement_list").performScrollToNode(hasText("查找：雾港"))
        assertEquals(original, cache.readText())
    }

    @Test fun localBookRejectsAStaleCleaningPreview() {
        val local = "${key}L"
        val title = "合成导入本-$key"
        val file = seed(local, title, key, local = true)
        val old = current(local)
        val initial = ruleDocument(rules).put("revision", old.revision)
        val stored = readRuleSet(runBlocking { engine.httpPost(port, bookPath(local, "/reclean/rules"), initial.toString()) })
        openManager(title)
        assertTrue(has("仅此书使用这些规则"))
        ruleRow("预览本书正文变更")
        waitText("净化已下载正文？")
        val clear = ruleDocument(emptyList()).put("revision", stored.revision)
        readRuleSet(runBlocking { engine.httpPost(port, bookPath(local, "/reclean/rules"), clear.toString()) })
        ui.onNodeWithTag("reclean_confirm").assertIsEnabled().performClick()
        waitText("请重新预览并核对差异")
        assertEquals(original, file.readText())
        assertTrue(current().rules.isEmpty())
        assertTrue(current(local).rules.isEmpty())
    }

    @Test fun invalidAndConflictingFiles() {
        assertTrue(readRuleFile(ruleDocument(emptyList()).toString().byteInputStream()).isEmpty())
        val bad = listOf("""{"version":"1","rules":[]}""", """{"version":1,"rules":[{}]}""",
            """{"version":1,"rules":[]} trailing""", """{"version":2,"rules":[]}""")
        for (file in bad) assertTrue(runCatching { readRuleFile(file.byteInputStream()) }.isFailure)
        assertTrue(runCatching { readRuleFile(byteArrayOf(0xff.toByte()).inputStream()) }.isFailure)
        assertNotNull(ruleProblem(rules + rules[0].copy(replace = "")))
        assertNotNull(ruleProblem(listOf(rules[1].copy(find = "a\nb"))))
        assertNull(ruleProblem(listOf(NovelReplacement("line_prefix", "前缀", "前缀"))))
        openManager()
        importDocument("$key-invalid.json", ruleDocument(rules + rules[0]).toString())
        waitText("与第 1 条匹配条件重复")
        assertTrue(current().rules.isEmpty())
        assertEquals(original, cache.readText())
        ruleRow("预览本书正文变更")
        waitText("净化已下载正文？")
        ui.onNodeWithTag("reclean_confirm").assertIsNotEnabled()
    }
}
