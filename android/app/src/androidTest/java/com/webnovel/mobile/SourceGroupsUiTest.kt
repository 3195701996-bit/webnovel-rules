package com.webnovel.mobile

import android.net.Uri
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import java.io.File
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class SourceGroupsUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    private fun find(text: String): SemanticsNodeInteraction {
        rule.waitUntil(40_000) { rule.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty() }
        return rule.onAllNodesWithText(text).onLast()
    }

    @Test fun createSearchReopenRestoreAndRemoveGroup() {
        val ctx = rule.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        check(runBlocking { gateway.connect() } is EngineState.Ready)
        val store = File(ctx.filesDir, "runtime/source_groups.json")
        val previous = store.takeIf { it.isFile }?.readBytes()
        val archive = File.createTempFile("group-roundtrip-", ".zip", ctx.cacheDir)
        try {
            store.delete()
            find("浏览").performClick()
            find("来源分组").performClick()
            find("新建分组").performClick()
            find("分组名称").performTextInput("我的古典")
            find("筛选来源").performTextInput("维基文库")
            val member = "小说 · 中文维基文库（古典小说选本）"
            find(member).performClick()
            find("保存分组").performClick()
            find("组内搜索").performTextInput("钱彩")
            find("搜索").performClick()
            find("說岳全傳").performClick()
            find("查看作品简介").assertExists()
            find("返回").performClick()
            find("编辑分组").performClick()
            find("分组名称").performTextReplacement("选本")
            find("保存分组").performClick()
            find("选本").assertExists()
            val id = JSONObject(store.readText()).keys().next()
            val expected = store.readBytes()
            runBlocking {
                Backup.create(ctx, Uri.fromFile(archive), "source-group-test")
                check(store.delete())
                Backup.restore(ctx, Uri.fromFile(archive))
            }
            assertArrayEquals(expected, store.readBytes())
            rule.activityRule.scenario.recreate()
            find("选本").assertExists()
            find(member).assertExists()
            find("删除分组").performClick()
            find("删除").performClick()
            find("还没有来源分组").assertExists()
            assertFalse(JSONObject(store.readText()).has(id))
        } finally {
            archive.delete()
            if (previous == null) store.delete() else store.writeBytes(previous)
            gateway.close()
        }
    }
}
