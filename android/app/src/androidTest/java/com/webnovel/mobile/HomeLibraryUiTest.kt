package com.webnovel.mobile

import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class HomeLibraryUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    @Test fun retryPagingAndSearchKeepTheAccountBoundWork() {
        val route = Dest.HomeLibraries("account-id", "家庭", "shelf-id", "图册")
        val visited = mutableListOf<String>()
        var opened: Dest? = null
        val gateway = object : MangaSearchGateway {
            override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int, onEvent: (JSONObject) -> Unit): Int = error("Unexpected stream")
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean) = error("Unexpected write")
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                visited.add(path)
                if (visited.size == 1) return HttpText(503, "sensitive error payload")
                val page2 = "page=2" in path
                val search = !path.endsWith("q=")
                val row = JSONObject().put("id", "series-2").put("comic_id", "account-id~series-2").put("title", if (page2) "末卷" else "首卷")
                return HttpText(200, JSONObject().put("items", if (search) JSONArray() else JSONArray().put(row))
                    .put("pages", if (search) 0 else 2).toString())
            }
        }
        ui.setContent { MaterialTheme { HomeLibraryScreen(gateway, EngineEndpoint("", 1, ""), route, { opened = it }, {}) } }
        ui.onNodeWithText("sensitive error payload").assertDoesNotExist()
        ui.onNodeWithText("重试").performClick()
        ui.onNodeWithText("下一页").performClick()
        ui.onNodeWithText("末卷").performClick()
        assertEquals(Dest.MangaDetail("komga", "account-id~series-2"), opened)
        ui.onNodeWithTag("home_series_query").performTextReplacement("A&B 图")
        ui.onNodeWithText("搜索").performClick()
        ui.onNodeWithText("此书库中没有匹配的系列。").assertExists()
        assertEquals("/api/home-libraries/account-id/libraries/shelf-id/series?page=1&q=A%26B%20%E5%9B%BE", visited.last())
        assertEquals(route, decodeDest(encodeDest(route)))
    }
}
