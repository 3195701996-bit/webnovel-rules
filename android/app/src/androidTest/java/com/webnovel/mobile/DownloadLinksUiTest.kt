package com.webnovel.mobile

import android.content.ClipData
import android.content.ClipboardManager
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.CompletableDeferred
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.util.concurrent.CopyOnWriteArrayList

class DownloadLinksUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val gate = CompletableDeferred<Unit>()
    private val sent = CopyOnWriteArrayList<Pair<String, JSONObject>>()
    private val previews = CopyOnWriteArrayList<JSONObject>()
    private val novelUrl = "https://library.example/novels/harbour"
    private val mangaUrl = "https://atlas.example/books/chart"
    private val skipped = "https://atlas.example/books/other"
    private val invalid = "https://example.invalid/appendix"
    private val novel = JSONObject().put("book_url", novelUrl).put("source_uid", "survey")
    private val manga = JSONObject().put("title", "航道图册").put("cover", "https://atlas.example/chart.png")
    private val endpoint = mangaPath("baozi", "chart", "/download")
    private val lines = listOf(novelUrl, mangaUrl, skipped, invalid, mangaUrl + "?ref=copy")
    private var queueReads = 0

    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 20_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun panel(m: SemanticsMatcher): SemanticsNodeInteraction {
        val list = wait(hasTestTag("download_links_list"))
        ui.waitUntil(m.description, 15_000) { runCatching { list.performScrollToNode(m) }.isSuccess }
        return ui.onNode(m and hasAnyAncestor(hasTestTag("download_links_list")))
    }
    private fun tap(s: String) {
        val action = hasText(s) and hasClickAction()
        if (s.startsWith("确认加入队列")) wait(action).assertIsDisplayed().performClick() else panel(action).performClick()
    }
    private fun inputRow(i: Int) = panel(hasTestTag("download_link_$i"))
    private fun entry() = wait(hasText("粘贴作品链接") and hasClickAction()).performScrollTo().performClick()

    private fun row(i: Int, kind: String, source: String, key: String, title: String, path: String, body: JSONObject) =
        JSONObject().put("url", lines[i]).put("kind", kind).put("source", source).put("key", key)
            .put("title", title).put("endpoint", path).put("body", body)

    @Test fun onlyConfirmedEditionsAreSentAndOnlyFailedSubmissionsAreRetried() {
        check(context.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = object : EngineGateway(context) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                if (path == "/api/tasks") queueReads++
                return HttpText(200, """{"tasks":[]}""")
            }
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                val body = JSONObject(checkNotNull(json))
                if (path == "/api/download-links/preview") {
                    previews += body
                    if (body.getJSONArray("links").length() == 1) {
                        assertEquals(invalid, body.getJSONArray("links").getString(0))
                        val error = JSONObject().put("url", invalid).put("error", "此来源暂未启用")
                        return HttpText(200, JSONObject().put("items", JSONArray().put(error)).toString())
                    }
                    val chart = row(1,"manga","baozi","chart","航道图册",endpoint,manga).put("source_name", "图册书屋")
                    val alternate = row(1,"novel","survey","book","潮汐记录","/api/tasks",novel).put("source_name", "沿岸书屋")
                    val items = JSONArray().put(row(0,"novel","survey","book","潮汐记录","/api/tasks",novel))
                        .put(JSONObject().put("url", mangaUrl).put("error", "有多个来源").put("options", JSONArray().put(chart).put(alternate)))
                        .put(row(2,"manga","baozi","other","潮位表",mangaPath("baozi","other","/download"), JSONObject()))
                        .put(JSONObject().put("url", invalid).put("error", "无法识别作品"))
                        .put(row(4,"manga","baozi","chart","航道图册",endpoint,manga))
                    return HttpText(200, JSONObject().put("items", items).toString())
                }
                sent += path to body
                return when (path) {
                    "/api/tasks" -> HttpText(202, """{"id":"t-1","status":"running"}""")
                    endpoint -> if (sent.count { it.first == endpoint } == 1) {
                        gate.await()
                        HttpText(503, """{"error":"队列暂不可写"}""")
                    } else HttpText(200, """{"ok":true,"status":"queued"}""")
                    else -> error("意外提交：$path")
                }
            }
        }
        try {
            ui.setContent { MaterialTheme { DownloadsScreen(gateway, EngineEndpoint("paste-qa", 1, ""), {}) } }
            entry()
            panel(hasTestTag("download_links_input")).performTextReplacement(List(101) { novelUrl }.joinToString("\n"))
            tap("预览链接")
            panel(hasText("一次最多预览 100 行", substring = true)).assertExists()
            assertTrue(previews.isEmpty())
            panel(hasTestTag("download_links_input")).performTextReplacement("")
            val clipboard = context.getSystemService(ClipboardManager::class.java)
            ui.runOnUiThread { clipboard.setPrimaryClip(ClipData.newPlainText("合成书目", lines.joinToString("\n"))) }
            tap("从剪贴板粘贴")
            panel(hasTestTag("download_links_input")).assertTextContains(novelUrl, substring = true)
            tap("预览链接")
            wait(hasText("确认加入队列（0）") and hasClickAction()).assertIsNotEnabled()
            assertEquals(lines, previews.single().getJSONArray("links").let { urls -> List(urls.length()) { urls.getString(it) } })
            assertTrue(sent.isEmpty())
            inputRow(3).assertTextContains("无法识别作品", substring = true)
            tap("重新识别此项")
            inputRow(3).assertTextContains("此来源暂未启用", substring = true)
            fun chooseSource(label: String) = panel(hasText(label, substring = true) and hasClickAction() and
                hasAnyAncestor(hasTestTag("download_link_card_1"))).performClick()
            chooseSource("沿岸书屋")
            inputRow(1).assertTextContains("同一版本", substring = true)
            chooseSource("图册书屋")
            inputRow(4).assertTextContains("同一版本", substring = true)
            tap("全选可下载")
            inputRow(2).performClick()
            tap("编辑链接")
            assertTrue(sent.isEmpty())
            panel(hasTestTag("download_links_input")).assertTextContains(mangaUrl, substring = true)
            tap("预览链接")
            chooseSource("图册书屋")
            inputRow(0).performClick()
            inputRow(1).performClick()
            tap("确认加入队列（2）")
            ui.waitUntil { sent.size == 2 }
            wait(hasText("返回下载页") and hasClickAction()).assertIsNotEnabled()
            gate.complete(Unit)
            panel(hasText("重试失败项（1）") and hasClickAction())
            inputRow(0).assertTextContains("已提交到队列", substring = true)
            inputRow(1).assertTextContains("队列暂不可写", substring = true)
            inputRow(2).assertTextContains("未选择", substring = true)
            tap("重试失败项（1）")
            panel(hasText("已确认 2 项，失败 0 项，共选择 2 项"))
            assertEquals(listOf("/api/tasks", endpoint, endpoint), sent.map { it.first })
            assertEquals(novel.getString("book_url"), sent.first().second.getString("book_url"))
            assertEquals(novel.getString("source_uid"), sent.first().second.getString("source_uid"))
            assertEquals(manga.toString(), sent[1].second.toString())
            assertEquals(manga.toString(), sent[2].second.toString())
            tap("返回预览")
            inputRow(0).assertHasNoClickAction().assertTextContains("已提交到队列", substring = true)
            inputRow(1).assertHasNoClickAction()
            wait(hasText("确认加入队列（0）") and hasClickAction()).assertIsNotEnabled()
            wait(hasText("返回下载页")).performClick()
            ui.waitUntil { queueReads >= 2 }
        } finally {
            gate.complete(Unit)
            gateway.close()
        }
    }
    @Test fun retryOneOfTwoFailuresKeepsAcknowledgedWorkLocked() {
        check(context.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val calls = CopyOnWriteArrayList<String>()
        val gateway = object : EngineGateway(context) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean) = HttpText(200, """{"tasks":[]}""")
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                val body = JSONObject(checkNotNull(json))
                if (path == "/api/download-links/preview") {
                    val links = body.getJSONArray("links")
                    assertEquals(100, links.length())
                    val items = JSONArray()
                    for (i in 0 until links.length()) {
                        val url = links.getString(i)
                        val row = JSONObject().put("url", url).put("kind", "novel").put("source", "survey")
                            .put("key", "map-$i").put("title", "航道资料 $i").put("endpoint", "/api/tasks")
                            .put("body", JSONObject().put("source_uid", "survey").put("book_url", url))
                        items.put(row)
                    }
                    return HttpText(200, JSONObject().put("items", items).toString())
                }
                check(path == "/api/tasks")
                val url = body.getString("book_url")
                calls += url
                return when {
                    url.endsWith("/0") -> HttpText(202, """{"id":"accepted-0","status":"running"}""")
                    calls.count { it == url } == 1 -> HttpText(409, """{"task_id":"previous","error":"该书已有任务在运行"}""")
                    else -> HttpText(202, """{"id":"confirmed","status":"running"}""")
                }
            }
        }
        try {
            ui.setContent { MaterialTheme { DownloadsScreen(gateway, EngineEndpoint("retry-qa", 1, ""), {}) } }
            entry()
            val links = (0 until 100).map { "https://maps.example/$it" }
            panel(hasTestTag("download_links_input")).performTextReplacement(links.joinToString("\n"))
            tap("预览链接")
            for (i in 0..2) inputRow(i).performClick()
            tap("确认加入队列（3）")
            panel(hasText("已确认 1 项，失败 2 项，共选择 3 项"))
            inputRow(0).assertTextContains("已提交到队列", substring = true)
            panel(hasText("重试此项") and hasAnyAncestor(hasTestTag("download_link_card_2"))).performClick()
            panel(hasText("已确认 2 项，失败 1 项，共选择 3 项"))
            assertEquals(listOf(links[0], links[1], links[2], links[2]), calls.toList())
            inputRow(1).assertTextContains("该书已有任务在运行", substring = true)
            tap("重试失败项（1）")
            panel(hasText("已确认 3 项，失败 0 项，共选择 3 项"))
            assertEquals(listOf(links[0], links[1], links[2], links[2], links[1]), calls.toList())
        } finally { gateway.close() }
    }

}
