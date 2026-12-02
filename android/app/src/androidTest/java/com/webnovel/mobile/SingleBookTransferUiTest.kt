package com.webnovel.mobile

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class SingleBookTransferUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    private fun click(text: String) {
        rule.waitUntil(45_000) { rule.onAllNodesWithText(text).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        rule.onAllNodesWithText(text).onLast().performClick()
    }

    @Test fun saveAndReopenOfflineEditionUsingSystemPicker() {
        val ctx = rule.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val book = SelfTestBook("qa_transfer_fixture")
        val dir = File(ctx.filesDir, "runtime/books/" + book.bookKey)
        val title = "QA-transfer-" + System.currentTimeMillis()
        val name = "$title.wnbook"
        try {
            book.create()
            val metadata = File(dir, "_state.json")
            val state = JSONObject(metadata.readText())
            state.getJSONObject("book").put("name", title)
            metadata.writeText(state.toString())
            val chapter = dir.listFiles()!!.single { it.extension == "cache" }
            val before = chapter.readBytes()
            rule.activityRule.scenario.recreate()
            rule.openCachedNovel(title)
            rule.novelTool(hasText("转移这本书")).performClick()
            click("保存转移包")
            rule.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
                it.text?.toString()?.lowercase() in setOf("save", "保存") }
            click("关闭")
            rule.closeNovelTools()
            click("← 返回")
            assertTrue(dir.deleteRecursively())
            // Returning to a populated shelf can select Recents; removing its only book opens the empty shelf.
            rule.waitUntil(30_000) {
                rule.onAllNodesWithText("导入单书转移包").fetchSemanticsNodes().isNotEmpty() ||
                    rule.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty()
            }
            if (rule.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty()) click("已缓存")
            click("导入单书转移包")
            rule.pickDocumentNode { it.text?.toString() == name }
            rule.waitUntil(30_000) { rule.onAllNodesWithText("确认后加入本机书库。").fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
            assertFalse(dir.exists())
            click("确认导入")
            rule.waitUntil(30_000) { chapter.isFile && rule.onAllNodesWithText("开始阅读").fetchSemanticsNodes().isNotEmpty() }
            assertArrayEquals(before, chapter.readBytes())
            click("开始阅读")
            rule.waitUntil(30_000) {
                rule.onAllNodesWithText(SelfTestBook.CHAPTER1_BODY_1, substring = true).fetchSemanticsNodes().isNotEmpty()
            }
        } finally {
            rule.activityRule.scenario.close()
            ReadingPages(ctx).close(ActivityBook("novel", book.bookKey))
            book.cleanup()
            // The default save root of a fresh isolated Android emulator is Downloads.
            Shell.run("rm -f /sdcard/Download/" + name)
        }
    }
}
