package com.webnovel.mobile

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File

class SavedSearchUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    private fun find(text: String): SemanticsNodeInteraction {
        rule.waitUntil(60_000) { rule.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty() }
        return rule.onAllNodesWithText(text).onLast()
    }

    @Test fun lookupFromShelfAndSaveChangedConditions() {
        val ctx = rule.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        assertTrue(runBlocking { gateway.connect() } is EngineState.Ready)
        val port = requireNotNull(gateway.currentEndpoint()).port
        val store = File(ctx.filesDir, "runtime/saved_searches.json")
        val before = store.takeIf { it.isFile }?.readBytes()
        try {
            store.delete()
            val query = JSONObject().put("kind","novel").put("q","水浒传").put("source","zh.wikisource.org")
                .put("type","name").put("sort","word")
            val response = runBlocking { gateway.httpPost(port, "/api/saved-searches", JSONObject().put("query", query).put("name", "古典长篇").toString()) }
            assertTrue(response.body, response.ok)
            rule.waitUntil(60_000) { rule.onAllNodesWithTag("open_personal_shelves").fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithTag("open_personal_shelves").performClick()
            find("已保存的搜索").performClick()
            find("古典长篇").performClick()
            find("水滸傳 (120回本)").assertExists()
            find("筛选与排序").performClick()
            find("字数最多").performClick()
            find("最近更新").performClick()
            find("保存搜索").performClick()
            fun items() = JSONObject(runBlocking { gateway.httpText(port, "/api/saved-searches") }.body).getJSONArray("items")
            rule.waitUntil(10_000) { items().length() == 2 }
            val saved = items().getJSONObject(0).getJSONObject("query")
            assertEquals("update", saved.getString("sort"))
            assertEquals("name", saved.getString("type"))
            assertEquals("zh.wikisource.org", saved.getString("source"))
            find("← 返回").performClick()
            find("水浒传").performClick()
            find("水滸傳 (120回本)").assertExists()
            find("← 返回").performClick()
            rule.onAllNodesWithText("移除").onFirst().performClick()
            rule.waitUntil(10_000) { items().length() == 1 }
            assertEquals("word",items().getJSONObject(0).getJSONObject("query").getString("sort"))
        } finally { gateway.close(); if (before == null) store.delete() else store.writeBytes(before) }
    }
}
