package com.webnovel.mobile

import android.net.Uri
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicBoolean
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class MergedCatalogPagingDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    @Test fun failedReadCanRetryAndSearchUsesServerOffsetsAndResetsTheScope() {
        check(ui.activity.applicationContext.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val work = MergedMangaCatalog("盘&源", "潮图/+甲", true)
        val paths = CopyOnWriteArrayList<Uri>()
        val fail = AtomicBoolean(true)
        val changed = AtomicBoolean(true)
        val revision = "版 +1/2"
        val real = EngineGateway(ui.activity.applicationContext)
        val gateway = object : MangaSearchGateway by real {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                val uri = Uri.parse(path)
                paths.add(uri)
                if (fail.getAndSet(false)) return HttpText(503, """{"error":"目录暂时不可读"}""")
                val query = uri.getQueryParameter("q").orEmpty()
                val offset = uri.getQueryParameter("offset")!!.toInt()
                if (offset > 0 && changed.getAndSet(false)) return HttpText(409, """{"error":"目录已变化"}""")
                val label = if (query.isNotEmpty()) query else "潮汐图"
                val item = JSONObject().put("source", work.source).put("key", work.key).put("id", "ch-$offset")
                    .put("title", "测绘手册").put("label", label).put("local", true).put("index", offset)
                val group = JSONObject().put("label", label).put("conflict", false).put("choices", JSONArray().put(item))
                val editions = JSONArray().put(JSONObject().put("key", work.key).put("source", work.source)
                    .put("title", "测绘手册").put("available", true))
                return HttpText(200, JSONObject().put("revision", revision).put("linked", false).put("editions", editions).put("total", 2)
                    .put("items", JSONArray().put(group)).put("next_offset", if (offset == 0) 1 else JSONObject.NULL).toString())
            }
        }
        try {
            ui.activityRule.scenario.onActivity { it.setContent { MaterialTheme {
                MergedMangaCatalogScreen(work, gateway, EngineEndpoint("fixture", 1, ""), {}, { error("unexpected navigation") })
            } } }
            fun click(label: String) {
                val match = hasText(label) and hasClickAction()
                ui.waitUntil(10_000) {
                    runCatching { ui.onNodeWithTag("merged_list").performScrollToNode(match) }.isSuccess
                }
                ui.onNode(match).performClick()
            }
            fun queryIs(q: String, offset: Int, local: Boolean) {
                ui.waitUntil(10_000) { paths.lastOrNull()?.let {
                    it.getQueryParameter("q") == q && it.getQueryParameter("offset") == offset.toString() &&
                        it.getQueryParameter("local") == if (local) "1" else "0"
                } == true }
            }
            click("重试")
            click("下一页")
            click("重新读取目录")
            queryIs("", 0, true)
            assertNull(paths.last().getQueryParameter("revision"))
            click("下一页"); queryIs("", 1, true)
            assertEquals(revision, paths.last().getQueryParameter("revision"))
            click("上一页"); queryIs("", 0, true)
            val search = hasTestTag("merged_query")
            ui.onNodeWithTag("merged_list").performScrollToNode(search)
            ui.onNode(search).performTextReplacement("第 3 话 & #潮+")
            click("搜索"); queryIs("第 3 话 & #潮+", 0, true)
            click("下一页"); queryIs("第 3 话 & #潮+", 1, true)
            click("完整目录"); queryIs("第 3 话 & #潮+", 0, false)
            assertTrue(paths.all { it.path == "/api/manga/merged-catalog" && it.getQueryParameter("source") == work.source &&
                it.getQueryParameter("key") == work.key })
        } finally { ui.activityRule.scenario.close(); real.close() }
    }
}
