package com.webnovel.mobile

import android.content.Context
import android.util.Log
import androidx.compose.ui.graphics.toPixelMap
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

class HomeLibraryOfflineProgressTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val ctx: Context get() = InstrumentationRegistry.getInstrumentation().targetContext

    // The independent observer reads the two fixture accounts from the real Komga.
    // Only the embedded engine goes through the switchable loopback test link.
    private fun request(url: String, method: String = "GET", key: String? = null, body: JSONObject? = null): JSONObject {
        val connection = URL(url).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = method
            connection.connectTimeout = 4000
            connection.readTimeout = 8000
            if (key != null) connection.setRequestProperty("X-API-Key", key)
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json")
                connection.outputStream.use { it.write(body.toString().toByteArray()) }
            }
            check(connection.responseCode in 200..299) { "fixture HTTP ${connection.responseCode}" }
            val result = connection.inputStream.bufferedReader().use { it.readText() }
            return if (result.isBlank()) JSONObject() else JSONObject(result)
        } finally { connection.disconnect() }
    }

    private fun waitFor(m: SemanticsMatcher) = ui.waitUntil(35_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
    private fun click(label: String) {
        val m = hasText(label) and hasClickAction() and isEnabled()
        waitFor(m)
        ui.onAllNodes(m)[0].performClick()
    }

    @Test fun twoDifferentPagesSurviveStoppedEngineAndReplayOnlyToTheirAccountOnce() {
        val input = File(ctx.cacheDir, "home086-test.json")
        assumeTrue(Shell.run("getprop ro.boot.qemu.avd_name").trim() == "HomeLibrary086_API35" && input.isFile)
        val fixture = JSONObject(input.readText())
        assumeTrue(fixture.has("direct") && fixture.has("observer"))
        val relay = fixture.getString("url")
        val direct = fixture.getString("direct") + "/api/v1/books/"
        val owner = fixture.getString("first")
        val observer = fixture.getString("observer")
        fun status(mode: String) = request("$relay/__test/$mode", if (mode == "status") "GET" else "POST")
        fun remote(id: String, key: String) = request(direct + id, key = key).optJSONObject("readProgress")
        fun position(row: JSONObject?) = if (row?.optBoolean("completed") == true) -1 else row?.optInt("page", 0) ?: 0
        fun setRemote(id: String, row: JSONObject?) {
            val n = position(row)
            if (n == 0) request(direct + id + "/read-progress", "DELETE", owner)
            else request(direct + id + "/read-progress", "PATCH", owner, if (n == -1) JSONObject().put("completed", true)
                else JSONObject().put("page", n))
        }

        val gateway = EngineGateway(ctx)
        fun ready() = runBlocking { gateway.connect() } as EngineState.Ready
        val initial = ready()
        val api = HomeLibraryApi(gateway, initial.endpoint.port)
        var connection = ""
        val originals = mutableMapOf<String, JSONObject?>()
        try {
            status("up")
            val saved = runBlocking { api.connect("离线回传验收", relay, owner) }
            connection = saved.id
            val account = Dest.HomeLibraries(saved.id, saved.title)
            val library = runBlocking { api.load(account, 1, "").items.single { it.title == "海岸图册" } }
            val work = runBlocking { api.load(account.copy(library = library.id), 1, "海岸").items.single() }
            val chapters = runBlocking {
                val route = mangaPath("komga", work.id)
                val volumeList = requireNotNull(EngineData.mangaDetail(gateway.httpText(initial.endpoint.port, route).body)).readingChapters
                if (OfflineStore.mangaChapters(ctx, "komga", work.id).size < 2) {
                    val body = JSONObject().put("title", work.title).put("chapters", JSONArray(volumeList.map { it.id }))
                    assertTrue(gateway.httpPost(initial.endpoint.port, mangaPath("komga", work.id, "/download"), body.toString()).ok)
                }
                volumeList
            }
            assertEquals(2, chapters.size)
            ui.waitUntil(50_000) { OfflineStore.mangaChapters(ctx, "komga", work.id).size == 2 }
            val other = chapters.associate { it.id to position(remote(it.id, observer)) }
            for (ch in chapters) {
                originals[ch.id] = remote(ch.id, owner)
                setRemote(ch.id, JSONObject().put("page", 1))
            }
            val before = status("down").getJSONObject("writes")
            assertTrue(runBlocking { gateway.stopEngine() })
            assertFalse(runBlocking { gateway.httpText(initial.endpoint.port, "/api/home-libraries/connections").ok })
            val state = mutableStateOf<EngineState>(EngineState.Failed("已停止", "磁盘阅读验收"))
            ui.setContent { MaterialTheme { AppShell(gateway, state.value, "", onRetry = {}) } }
            waitFor(hasTestTag("offline_shelf"))
            ui.onNodeWithTag("offline_shelf").performScrollToNode(hasText(work.title))
            click(work.title)
            val pages = ui.onNodeWithTag("offline_manga_pages")
            fun settle(index: Int, n: Int) {
                waitFor(hasTestTag("offline_manga_pages"))
                pages.performScrollToIndex(n - 1)
                ui.waitUntil(15_000) {
                    val last = WidgetDiskReading.latest(OfflineStore.runtimeDir(ctx))?.record
                    last?.optString("chapter_id") == chapters[index].id && last.optString("pos").endsWith(" P$n")
                }
            }
            settle(0, 2)
            click("下一话")
            settle(1, 3)
            Shell.run("input keyevent KEYCODE_BACK")
            waitFor(hasTestTag("offline_shelf"))
            val queue = HomeLibraryProgress.get(ctx)
            assertEquals(2, runBlocking { queue.count(saved.id) })
            Log.i("Home086", "embedded engine stopped; disk reader retained volume 1 P2 and volume 2 P3")
            val restarted = ready()
            ui.runOnIdle { state.value = restarted }
            ui.waitUntil(30_000) { runBlocking { queue.count(saved.id) } == 0 }
            val held = status("hold").getJSONObject("writes")
            for (ch in chapters) assertEquals(before.optInt(ch.id), held.optInt(ch.id))
            click("浏览")
            click("家庭书库")
            click(saved.title)
            waitFor(hasText("当前账号待同步：2 册"))
            status("up")
            click("重试同步")
            waitFor(hasText("当前账号没有待同步进度。"))
            assertEquals(2, position(remote(chapters[0].id, owner)))
            assertEquals(-1, position(remote(chapters[1].id, owner)))
            runBlocking { HomeLibraryApi(gateway, restarted.endpoint.port).sync(saved.id) }
            val after = status("status").getJSONObject("writes")
            for (ch in chapters) {
                assertEquals(before.optInt(ch.id) + 1, after.optInt(ch.id))
                assertEquals(other.getValue(ch.id), position(remote(ch.id, observer)))
            }
            Log.i("Home086", "upstream unavailable during engine restart; account UI 2 -> 0; one acknowledged PATCH per volume, other account unchanged")
            click(library.title)
            click("服务器进度")
            click("第 3 / 3 页 · 已读完")
            val images = hasTestTag("manga_pages") or hasTestTag("manga_pager")
            waitFor(images)
            ui.waitUntil(30_000) {
                val pixels = ui.onNode(images).captureToImage().toPixelMap()
                var navy = 0
                for (y in 0 until pixels.height step 20) for (x in 0 until pixels.width step 20) {
                    val color = pixels[x, y]
                    if (color.red < .06f && color.green < .06f && color.blue in .46f..0.55f) navy++
                }
                navy > 50
            }
            ui.onNode(images).performTouchInput { click(center) }
            waitFor(hasTestTag("reader_progress_label") and hasText("2 / 2 · 3/3页", substring = true))
            Log.i("Home086", "explicit server bookmark opened original second book, page 3/3; real navy page rendered")
        } finally {
            status("up")
            for ((id, original) in originals) setRemote(id, original)
            gateway.currentEndpoint()?.let { if (connection.isNotBlank()) runBlocking { HomeLibraryApi(gateway, it.port).remove(connection) } }
            gateway.close()
        }
    }
}
