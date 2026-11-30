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

    @Test fun subscribeToCatalogOpenExactEditionAndUnsubscribe() {
        val ctx = rule.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        check(runBlocking { gateway.connect() } is EngineState.Ready)
        val port = requireNotNull(gateway.currentEndpoint()).port
        val file = File(ctx.filesDir, "runtime/saved_searches.json")
        val previous = file.takeIf { it.isFile }?.readBytes()
        try {
            file.delete()
            val query = JSONObject().put("kind","novel_category").put("source","zh.wikisource.org")
                .put("category","catalog:water-margin")
            val body = JSONObject().put("name","水浒各版").put("query",query)
            check(runBlocking { gateway.httpPost(port, "/api/saved-searches", body.toString()) }.ok)
            val comic = JSONObject().put("kind","manga").put("source","xkcd_tw").put("q","353")
            val other = JSONObject(runBlocking { gateway.httpPost(port, "/api/saved-searches",
                JSONObject().put("name","译本 353").put("query",comic).toString()) }.body).getJSONObject("item").getString("id")
            check(runBlocking { gateway.httpPost(port,"/api/discovery-feed/$other/subscription",
                JSONObject().put("follow",true).toString()) }.ok)
            rule.waitUntil(60_000) { rule.onAllNodesWithTag("open_personal_shelves").fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithTag("open_personal_shelves").performClick()
            find("已保存的搜索").performClick()
            find("订阅").performClick()
            find("发现订阅").performClick()
            find("调整顺序").performClick()
            rule.onAllNodesWithText("上移").onLast().performClick()
            fun firstSection() = JSONObject(runBlocking { gateway.httpText(port,"/api/discovery-feed") }.body)
                .getJSONArray("items").getJSONObject(0).getString("name")
            rule.waitUntil(10_000) { firstSection() == "水浒各版" }
            find("完成排序").performClick()
            find("水滸傳 (100回本)").performClick()
            find("查看作品简介").assertExists()
            find("下载到书库").assertExists()
            rule.onAllNodesWithText("返回").onLast().performClick()
            find("管理订阅").performClick()
            rule.onAllNodesWithText("取消订阅").onLast().performClick()
            rule.waitUntil(10_000) { rule.onAllNodesWithText("取消订阅").fetchSemanticsNodes().size == 1 }
            find("取消订阅").performClick()
            find("订阅").assertExists()
            find("发现订阅").performClick()
            find("还没有订阅。在搜索或分类页保存条件，再到「管理订阅」点「订阅」。").assertExists()
            val saved = JSONObject(runBlocking { gateway.httpText(port,"/api/saved-searches") }.body)
            assertEquals(2,saved.getJSONArray("items").length())
        } finally { gateway.close(); if (previous == null) file.delete() else file.writeBytes(previous) }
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
