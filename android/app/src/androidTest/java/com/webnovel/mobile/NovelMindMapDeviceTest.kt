package com.webnovel.mobile

import android.graphics.Bitmap
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID

class NovelMindMapDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val book = SelfTestBook("mind060-" + UUID.randomUUID(), "潮滩水准复测手记")
    private val dir get() = File(ui.activity.filesDir, "runtime/books/${book.bookKey}")
    private val label = "闭合差"
    private fun title(i: Int) = if (i == 51) "南岸复核" else "测站记录 $i"
    private fun url(i: Int) = "urn:mind-map:station:$i"
    private fun cache(i: Int) = File(dir, SelfTestBook.cacheKeyOf(url(i)) + ".cache")
    private val prefix = "🧭沿灯塔测线复核高程。".repeat(8)
    private val target = prefix + "闭合差复核由南岸组签名。" + "读数存入观测表。".repeat(15)

    @Before fun prepare() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        book.create()
        val manifest = File(dir, "_state.json")
        val state = JSONObject(manifest.readText())
        val chapters = JSONArray()
        for (i in 1..52) chapters.put(JSONObject().put("url", url(i)).put("name", title(i)))
        manifest.writeText(state.put("chapters", chapters).put("completed", JSONArray(listOf(url(1), url(51))))
            .put("failed", JSONObject()).toString())
        cache(1).writeText("测站完成整平。\n【水准】闭合差记录在北岸的水准簿。")
        cache(51).writeText((1..25).joinToString("\n") { "第 ${it} 跨的后视读数已经核准。" } + "\n" + target)
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(book.title)
    }

    @After fun clean() { ui.activityRule.scenario.close(); book.cleanupFixtureOnly() }

    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 35_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun click(text: String) = node(hasText(text) and hasClickAction() and isEnabled()).performClick()
    private fun choice(i: Int) = hasText("$i · ${title(i)}") and hasClickAction()
    private fun select(i: Int) {
        node(hasTestTag("map_choices")).performScrollToNode(choice(i))
        node(choice(i)).performClick()
    }
    private fun screenshot(name: String) {
        ui.waitForIdle()
        val bitmap = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
        val dest = File(ui.activity.getExternalFilesDir(null), "mind-map-060").apply { mkdirs() }
        try { File(dest, "$name.png").outputStream().use { assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)) } }
        finally { bitmap.recycle() }
    }

    @Test fun filteredSelectionTopicEdgesExactHighlightAndReturn() {
        ui.novelInfoNode(hasTestTag("mind_map_entry")).performClick()
        select(1)
        click("下一页")
        select(52)
        val query = node(hasTestTag("map_query"))
        query.performTextReplacement("南岸")
        select(51)
        query.performTextClearance()
        node(choice(1)).assertIsOn()
        node(hasText("已选 3 / 24 章")).assertExists()
        node(hasTestTag("map_topics")).performTextReplacement(label)
        click("生成导图")
        val graph = node(hasTestTag("mind_graph"))
        val missed = hasText("没有可确认的本地正文", substring = true)
        graph.performScrollToNode(missed)
        node(missed).assertIsDisplayed()
        val chapter = hasText("测站记录 1 ·", substring = true) and hasClickAction()
        node(chapter).performClick()
        node(hasText("测站完成整平。") and hasClickAction()).assertIsDisplayed()
        node(chapter).performClick()
        ui.onNode(hasText("测站完成整平。") and hasClickAction()).assertDoesNotExist()
        click("主题")
        val group = hasText("闭合差 · 2 章 · 2 段", substring = true) and hasClickAction()
        node(group).performClick()
        val linked = hasText(title(51)) and hasClickAction()
        graph.performScrollToNode(linked)
        val row = node(linked)
        val quote = row.fetchSemanticsNode().config[SemanticsProperties.Text].first().text
        assertTrue(quote.contains(label) && target.indexOf(quote) > 0)
        screenshot("topic-connections")
        click("大纲列表")
        node(group).assert(hasStateDescription("已展开"))
        node(linked).assertIsDisplayed().performClick()
        val body = node(hasText(target) and hasAnyAncestor(hasTestTag("novel_chapter_body")))
        val text = body.fetchSemanticsNode().config[SemanticsProperties.Text].single()
        val mark = text.spanStyles.single { it.item.background == Color(0xFFFFDC77) }
        assertEquals(target.indexOf(quote), mark.start)
        assertEquals(quote, text.text.substring(mark.start, mark.end))
        body.assertIsDisplayed()
        screenshot("original-highlight")
        ui.onNodeWithContentDescription("返回").performClick()
        node(linked).assertIsSelected().assertIsDisplayed()
        node(hasText("大纲列表")).assertIsSelected().performClick()
        // Revision changes invalidate even a still-identical excerpt.
        cache(51).appendText("\n新一轮水准尺记录。")
        node(linked).performClick()
        node(hasText("原文已变化", substring = true)).assertIsDisplayed()
        ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
        node(linked).assertExists()
        click("返回选章")
        node(hasText("已选 3 / 24 章")).assertIsDisplayed()
    }

    @Test fun inferredTopicRejectsReplacementEditionWithUnchangedParagraph() {
        ui.novelInfoNode(hasTestTag("mind_map_entry")).performClick()
        select(1)
        click("生成导图")
        click("主题")
        node(hasText("水准 · 1 章 · 1 段", substring = true) and hasClickAction()).performClick()
        val manifest = File(dir, "_state.json")
        val state = JSONObject(manifest.readText())
        state.getJSONObject("book").put("source_uid", "replacement-edition")
        manifest.writeText(state.toString())
        node(hasText("【水准】闭合差记录在北岸的水准簿。") and hasClickAction()).performClick()
        node(hasText("原文已变化", substring = true)).assertIsDisplayed()
        ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
        assertEquals(0, book.progressEntryCount())
    }

    @Test fun notesEntryEnforcesSelectionAndTopicLimits() {
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        click("书签/查找")
        click("本书笔记")
        node(hasTestTag("mind_map_entry") and isEnabled()).performClick()
        node(hasText("生成导图")).assertIsNotEnabled()
        for (i in 1..24) select(i)
        val list = node(hasTestTag("map_choices"))
        list.performScrollToNode(choice(25))
        node(choice(25)).assertIsNotEnabled()
        select(24)
        select(25)
        node(hasText("已选 24 / 24 章")).assertIsDisplayed()
        node(hasTestTag("map_topics")).performTextReplacement((1..9).joinToString(",") { "词$it" })
        node(hasText("生成导图")).assertIsNotEnabled()
        node(hasTestTag("map_topics")).performTextReplacement((1..8).joinToString(",") { "词$it" })
        node(hasText("生成导图")).assertIsEnabled()
        click("清空")
        node(hasText("生成导图")).assertIsNotEnabled()
    }
}
