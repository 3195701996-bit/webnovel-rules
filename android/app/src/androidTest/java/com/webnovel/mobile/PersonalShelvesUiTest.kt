package com.webnovel.mobile

import android.net.Uri
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class PersonalShelvesUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    private fun visible(text: String) {
        rule.waitUntil(60_000) { rule.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty() }
    }

    private fun click(text: String) {
        visible(text)
        rule.onAllNodesWithText(text).onLast().performClick()
    }

    @Test fun bookInTwoShelvesSurvivesRemovalAndRestore() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        check(ctx.packageName.endsWith(".inboxqa") || Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val runtime = File(ctx.filesDir, "runtime")
        val store = File(runtime, "personal_shelves.json")
        val before = store.takeIf { it.exists() }?.readBytes()
        val book = SelfTestBook("自检_personal_shelves")
        val archive = File.createTempFile("personal-shelves", ".zip", ctx.cacheDir)
        try {
            store.delete()
            book.create()
            val cache = File(runtime, "books/" + book.bookKey).listFiles()!!.single { it.extension == "cache" }
            val original = cache.readBytes()
            rule.activityRule.scenario.recreate()
            rule.openCachedShelf()
            click(SelfTestBook.BOOK_NAME)
            visible("开始阅读")
            rule.onNodeWithTag("book_detail_list").performScrollToNode(hasText("书架分组"))
            click("书架分组")
            click("新建分组")
            rule.onNode(hasSetTextAction()).performTextInput("通勤")
            click("保存名称")
            visible("通勤")
            val groups = JSONObject(store.readText()).getJSONObject("groups")
            val gid = groups.keys().asSequence().single { it != "later" }
            for (id in listOf("later", gid)) {
                val chip = rule.onNodeWithTag("shelf_toggle_" + id)
                rule.waitUntil(20_000) { runCatching { chip.assertIsEnabled() }.isSuccess }
                chip.performClick()
                rule.waitUntil(20_000) { runCatching { chip.assertIsSelected() }.isSuccess }
            }
            click("← 返回")
            click("← 返回")
            rule.onNodeWithTag("open_personal_shelves").performClick()
            click("通勤")
            click(SelfTestBook.BOOK_NAME)
            visible("开始阅读")
            click("← 返回")
            click("移出")
            visible("撤销移出")
            click("撤销移出")
            visible(SelfTestBook.BOOK_NAME)
            val expected = store.readBytes()
            runBlocking {
                Backup.create(ctx, Uri.fromFile(archive), appVersion = "shelf-test")
                assertTrue(store.delete())
                Backup.restore(ctx, Uri.fromFile(archive))
            }
            assertArrayEquals(expected, store.readBytes())
            click("删除分组")
            visible("删除「通勤」分组？")
            rule.onNode(hasText("删除分组") and hasAnyAncestor(isDialog())).performClick()
            click("稍后读")
            visible(SelfTestBook.BOOK_NAME)
            assertArrayEquals(original, cache.readBytes())
            assertEquals(1, JSONObject(store.readText()).getJSONObject("groups").length())
        } finally {
            archive.delete()
            book.cleanup()
            if (before == null) store.delete() else store.writeBytes(before)
        }
    }
}
