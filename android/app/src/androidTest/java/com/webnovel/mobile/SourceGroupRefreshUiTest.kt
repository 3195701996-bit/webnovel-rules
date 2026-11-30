package com.webnovel.mobile

import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test

class SourceGroupRefreshUiTest {
    @get:Rule val rule = createComposeRule()

    private fun listing(revision: Any? = null): HttpText {
        val groups = JSONArray()
        if (revision != null) groups.put(JSONObject().put("id", "g").put("name", "常读")
            .put("revision", revision).put("members", JSONArray()))
        return HttpText(200, JSONObject().put("groups", groups).put("sources", JSONArray()).toString())
    }

    private class Fixture(private val replies: List<HttpText>) : MangaSearchGateway {
        var reads = 0
        val writes = mutableListOf<JSONObject>()
        override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
            assertEquals("/api/source-groups", path)
            return replies[reads++]
        }
        override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
            assertEquals("/api/source-groups", path)
            writes.add(JSONObject(requireNotNull(json)))
            return HttpText(200, """{"id":"g"}""")
        }
        override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int,
                                          onEvent: (JSONObject) -> Unit): Int = error("Unexpected stream")
    }

    private fun show(vararg replies: HttpText): Fixture {
        val gateway = Fixture(replies.toList())
        rule.setContent { MaterialTheme {
            SourceGroupsScreen(gateway, EngineEndpoint("fixture", 1, ""), {}, {})
        } }
        return gateway
    }

    @Test fun retryAfterSuccessfulCreateOnlyReloadsTheList() {
        val gateway = show(listing(), HttpText(503, """{"error":"列表暂不可用"}"""),
            HttpText(200, """{"sources":[]}"""), listing("00000000000040008000000000000001"))
        rule.onNodeWithText("新建分组").performClick()
        rule.onNodeWithText("分组名称").performTextInput("常读")
        rule.onNodeWithText("保存分组").performClick()
        rule.onNodeWithText("分组已保存。列表暂不可用").assertExists()
        rule.onNodeWithText("此分组已删除").assertDoesNotExist()
        rule.onNodeWithText("重试").performClick()
        rule.onNodeWithText("分组已保存。无法读取来源分组列表").assertExists()
        rule.onNodeWithText("重试").performClick()
        rule.onNodeWithText("常读").assertExists()
        rule.onNodeWithText("重试").assertDoesNotExist()
        rule.runOnIdle {
            assertEquals(4, gateway.reads)
            assertEquals(listOf("save"), gateway.writes.map { it.getString("op") })
        }
    }

    @Test fun editAndDeleteSendOpaqueStringRevisions() {
        val token = "00abcdef12344000a123456789abcdef"
        val next = "00000000000040008000000000000001"
        val gateway = show(listing(2147483648L), listing(token), listing(next), listing())
        rule.onNodeWithText("常读（0 个来源）").performClick()
        repeat(2) {
            rule.onNodeWithText("编辑分组").performClick()
            rule.onNodeWithText("保存分组").performClick()
        }
        rule.onNodeWithText("删除分组").performClick()
        rule.onNodeWithText("删除").performClick()
        rule.onNodeWithText("还没有来源分组").assertExists()
        rule.runOnIdle {
            assertEquals(listOf("save", "save", "remove"), gateway.writes.map { it.get("op") })
            assertEquals(listOf("2147483648", token, next), gateway.writes.map { it.get("revision") })
        }
    }
}
