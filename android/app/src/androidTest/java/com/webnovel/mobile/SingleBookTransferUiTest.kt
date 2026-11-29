package com.webnovel.mobile

import android.view.accessibility.AccessibilityNodeInfo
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
class SingleBookTransferUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    private fun click(text: String) {
        rule.waitUntil(45_000) { rule.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty() }
        rule.onAllNodesWithText(text).onLast().performClick()
    }

    // Use DocumentsUI's visible accessibility tree. The destination document and its
    // grants come from the system picker, including on the import leg of the test.
    private fun pick(match: (AccessibilityNodeInfo) -> Boolean) {
        val ui = InstrumentationRegistry.getInstrumentation().uiAutomation
        fun find(node: AccessibilityNodeInfo): AccessibilityNodeInfo? {
            if (match(node)) return node
            for (i in 0 until node.childCount) node.getChild(i)?.let { child ->
                find(child)?.let { return it }
            }
            return null
        }
        rule.waitUntil(30_000) {
            val root = ui.rootInActiveWindow ?: return@waitUntil false
            if (root.packageName?.toString()?.endsWith("documentsui") != true) return@waitUntil false
            var node = find(root)
            while (node != null && !node.isClickable) node = node.parent
            node?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true
        }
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
            rule.openCachedShelf()
            click(title)
            rule.onNodeWithTag("book_detail_list").performScrollToNode(hasText("更多工具"))
            click("更多工具")
            rule.onNodeWithTag("book_detail_list").performScrollToNode(hasText("转移这本书"))
            click("转移这本书")
            click("保存转移包")
            pick { it.viewIdResourceName == "android:id/button1" ||
                it.text?.toString()?.lowercase() in setOf("save", "保存") }
            click("关闭")
            click("← 返回")
            assertTrue(dir.deleteRecursively())
            click("导入单书转移包")
            pick { it.text?.toString() == name }
            rule.waitUntil(30_000) { rule.onAllNodesWithText("确认后加入本机书库。").fetchSemanticsNodes().isNotEmpty() }
            assertFalse(dir.exists())
            click("确认导入")
            rule.waitUntil(30_000) { chapter.isFile && rule.onAllNodesWithText("开始阅读").fetchSemanticsNodes().isNotEmpty() }
            assertArrayEquals(before, chapter.readBytes())
            click("开始阅读")
            rule.waitUntil(30_000) {
                rule.onAllNodesWithText(SelfTestBook.CHAPTER1_BODY_1, substring = true).fetchSemanticsNodes().isNotEmpty()
            }
        } finally {
            book.cleanup()
            // The default save root of a fresh isolated Android emulator is Downloads.
            Shell.run("rm -f /sdcard/Download/" + name)
        }
    }
}
