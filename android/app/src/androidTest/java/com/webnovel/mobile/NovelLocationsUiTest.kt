package com.webnovel.mobile

import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class NovelLocationsUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    private fun waitText(text: String, substring: Boolean = false) {
        rule.waitUntil(90_000) {
            rule.onAllNodesWithText(text, substring = substring).fetchSemanticsNodes().isNotEmpty()
        }
    }

    private fun click(text: String) {
        waitText(text)
        rule.onAllNodesWithText(text)[0].performClick()
    }

    @Test fun secondOccurrenceSurvivesRelaunchAndReclean() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1" || ctx.packageName.endsWith(".inboxqa"))
        val runtime = File(ctx.filesDir, "runtime")
        val store = File(runtime, "novel_bookmarks.json")
        val backup = if (store.isFile) store.readBytes() else null
        val book = SelfTestBook("自检_novel_locations")
        book.create()
        try {
            val directory = File(runtime, "books/" + book.bookKey)
            val file = directory.listFiles().orEmpty().single { it.extension == "cache" }
            val paragraphs = (0..80).map { "第${it}段，小路通往河岸。" }.toMutableList()
            val prefix = "🙂第一处星光。" + "走过河岸。".repeat(140) + "🙂第二处"
            paragraphs[60] = prefix + "星光。"
            val offset = prefix.codePointCount(0, prefix.length)
            fun write() = file.writeText(SelfTestBook.CHAPTER1_NAME + "\n" + paragraphs.joinToString("\n"))
            write()
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            click(SelfTestBook.BOOK_NAME)
            click("开始阅读")
            click("书签/查找")
            waitText("本书还没有书签")
            rule.onNode(hasSetTextAction()).performTextInput("星光")
            click("查找")
            waitText("已列出 2 处", true)
            val save = "save_loc_60_${offset}"
            rule.onNodeWithTag("location_rows").performScrollToNode(hasTestTag(save))
            rule.onNodeWithTag(save).performClick()
            waitText("已保存书签", true)
            var marks = JSONObject(store.readText()).getJSONObject(book.bookKey)
            assertEquals(1, marks.length())
            val mark = marks.getJSONObject(marks.keys().next())
            assertEquals(offset, mark.getInt("start"))
            assertEquals(60, mark.getInt("paragraph"))
            click("编辑备注")
            rule.onNodeWithText("书签备注").performTextInput("比对第二处")
            click("保存备注")
            waitText("已保存备注", true)
            val archive = File.createTempFile("novel-locations", ".zip", ctx.cacheDir)
            try {
                val expected = store.readBytes()
                kotlinx.coroutines.runBlocking {
                    Backup.create(ctx, android.net.Uri.fromFile(archive), appVersion = "location-test")
                    assertTrue(store.delete())
                    Backup.restore(ctx, android.net.Uri.fromFile(archive))
                }
                assertArrayEquals(expected, store.readBytes())
            } finally { archive.delete() }
            click("关闭")
            rule.onNodeWithContentDescription("返回").performClick()
            waitText("继续阅读 第 1 章")
            click("← 返回")
            waitText("书架")
            paragraphs.add(0, "校订后增加的一段。")
            write()
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            click(SelfTestBook.BOOK_NAME)
            click("继续阅读 第 1 章")
            click("书签/查找")
            waitText("1 枚书签")
            click("从这里阅读")
            waitText(prefix, true)
            val annotated = rule.onNodeWithText(prefix, substring = true)
                .fetchSemanticsNode().config[SemanticsProperties.Text].single()
            val highlight = annotated.spanStyles.single()
            assertEquals(prefix.length, highlight.start)
            assertEquals("星光", annotated.text.substring(highlight.start, highlight.end))
            rule.waitUntil(10_000) {
                rule.onAllNodesWithText("1 / 3 · ", substring = true).fetchSemanticsNodes().any {
                    val pct = it.config[SemanticsProperties.Text].first().text.substringAfter(" · ").removeSuffix("%").toIntOrNull()
                    pct != null && pct in 65..95
                }
            }
            click("书签/查找")
            waitText("1 枚书签")
            click("移除书签")
            waitText("本书还没有书签", true)
            marks = JSONObject(store.readText()).getJSONObject(book.bookKey)
            assertEquals(0, marks.length())
        } finally {
            book.cleanup()
            if (backup == null) store.delete() else store.writeBytes(backup)
        }
    }
}
