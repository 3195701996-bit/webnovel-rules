package com.webnovel.mobile

import android.graphics.BitmapFactory
import android.os.SystemClock
import android.util.Base64
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID

/** #019. Real detail controls, authenticated engine, persistent queue and local reader endpoints. */
@RunWith(AndroidJUnit4::class)
class FavoriteAutoDownloadEngineTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val book = "estuary-ledger-${UUID.randomUUID()}"
    private val base = "/api/manga/baozi/$book"
    private val favorite = "/api/manga/favorites/baozi/$book"
    private val checkBase = "/api/manga/favorites/check-updates"
    private val task = "/api/manga/download/status?source=baozi&cid=$book"
    private val sourceAssets = InstrumentationRegistry.getInstrumentation().context.assets
    private val showDetail = mutableStateOf(true)
    private lateinit var engine: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var loader: ImageLoader
    private lateinit var upstream: PyObject

    private fun asset(name: String) = sourceAssets.open("favorite_auto_download/$name").use { it.readBytes() }
    private fun get(path: String) = runBlocking { engine.httpText(ep.port, path).parsed() }
    private fun post(path: String) = runBlocking { engine.httpPost(ep.port, path).parsed() }
    private fun delete(path: String) = runBlocking { engine.httpDelete(ep.port, path).parsed() }
    private fun JSONArray.strings() = List(length()) { getString(it) }

    private fun connect() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1") { "请在隔离的模拟器上运行本用例" }
        engine = EngineGateway(ui.activity.applicationContext)
        val state = runBlocking { engine.connect() }
        check(state is EngineState.Ready) { "嵌入式引擎未就绪：$state" }
        ep = state.endpoint
        loader = engineImageLoader(ui.activity, ep)
        val python = Python.getInstance()
        val module = python.getModule("types").callAttr("ModuleType", "estuary_fixture")
        python.getModule("builtins").callAttr("exec", asset("estuary_fixture.py").toString(Charsets.UTF_8),
            module.get("__dict__"))
        val pages = JSONObject()
        for (name in listOf("soundings", "benchmark", "handover", "nightwatch")) {
            pages.put(name, Base64.encodeToString(asset("$name.png"), Base64.NO_WRAP))
        }
        upstream = module.callAttr("EstuarySource", book, pages.toString())
    }

    private fun detailNode(label: String, matcher: SemanticsMatcher): SemanticsNodeInteraction {
        val list = hasTestTag("manga_detail_list")
        val target = matcher and hasAnyAncestor(list)
        var lastScrollError: AssertionError? = null
        try {
            ui.waitUntil(30_000) {
                // Favoriting can reload the detail. Search from the LazyColumn on each attempt,
                // including when the target has not yet been placed in the viewport.
                if (ui.onAllNodes(list, useUnmergedTree = true).fetchSemanticsNodes().isEmpty()) {
                    return@waitUntil false
                }
                try {
                    ui.onNode(list, useUnmergedTree = true).performScrollToNode(matcher)
                    ui.onNode(target, useUnmergedTree = true).assertIsDisplayed()
                    true
                } catch (e: AssertionError) {
                    lastScrollError = e
                    false
                }
            }
        } catch (timeout: ComposeTimeoutException) {
            val state = runCatching { get("$favorite/auto-download").toString() }.getOrElse { it.toString() }
            val tree = ui.onRoot(useUnmergedTree = true).printToString(maxDepth = 16)
            throw AssertionError("详情页未找到「$label」。开关状态 $state\n${lastScrollError?.message.orEmpty()}\n$tree", timeout)
        }
        return ui.onNode(target, useUnmergedTree = true)
    }

    private fun optInOnDetail() {
        ui.setContent {
            MaterialTheme {
                if (showDetail.value) {
                    MangaDetailScreen(engine, ep, "baozi", book, loader, {}, { _, _, _, _, _, _ -> }, {})
                }
            }
        }
        // In the unmerged tree the Text carries the label and its parent handles the click.
        fun labeledAction(label: String) = hasClickAction() and isEnabled() and
            (hasText(label) or hasAnyDescendant(hasText(label)))
        detailNode("收藏", labeledAction("收藏")).performClick()
        detailNode("取消收藏", labeledAction("取消收藏"))
        val before = get("$favorite/auto-download")
        assertTrue("已收藏作品的开关不可用：$before", before.getBoolean("available"))
        assertFalse("新收藏的开关应默认关闭：$before", before.getBoolean("enabled"))
        ui.openMangaDetailTools()
        val toggle = labeledAction("自动下载新章") and isToggleable()
        detailNode("自动下载新章", toggle).assertIsOff().performClick()
        detailNode("等待建立基线", hasText("等待建立基线", substring = true))
        detailNode("自动下载新章", toggle).assertIsOn()
        val policy = get("$favorite/auto-download")
        assertTrue(policy.getBoolean("available") && policy.getBoolean("enabled") && policy.getBoolean("baseline_pending"))
        ui.runOnIdle { showDetail.value = false }
        ui.waitForIdle()
    }

    private fun awaitJson(path: String, ready: (JSONObject) -> Boolean): JSONObject {
        val until = SystemClock.elapsedRealtime() + 45_000
        var current = get(path)
        while (!ready(current)) {
            check(SystemClock.elapsedRealtime() < until) { "等待 $path 超时：$current" }
            SystemClock.sleep(80)
            current = get(path)
        }
        return current
    }

    private fun checkOne() {
        assertEquals(1, post("$checkBase/baozi/$book").getInt("started"))
        val status = awaitJson("$checkBase/status") { !it.getBoolean("running") }
        assertEquals(status.toString(), 1, status.getInt("checked"))
        assertEquals(status.toString(), 1, status.getInt("succeeded"))
        assertEquals(status.toString(), 0, status.getInt("failed"))
    }

    private fun assertActivePolicy(stage: String) {
        val setting = get("$favorite/auto-download")
        assertTrue("$stage：收藏订阅的开关应仍然启用，实际为 $setting", setting.getBoolean("enabled"))
        assertFalse(setting.getBoolean("baseline_pending"))
        assertEquals(setting.toString(), 0, setting.getInt("pending_count"))
        assertEquals("", setting.getString("last_error"))
    }

    private fun finished(ids: List<String>, pages: Int): JSONObject {
        val job = awaitJson(task) {
            val status = it.getString("status")
            check(status !in setOf("error", "paused", "stopped", "cancel")) { "下载未完成：$it" }
            status == "done" && it.getJSONArray("chapters").strings() == ids
        }
        assertEquals(job.toString(), pages, job.getInt("images_done"))
        upstream.callAttr("join_worker")
        return job
    }

    private fun evidence() = JSONObject(upstream.callAttr("evidence").toString())

    private fun readChapter(cid: String, vararg plates: String) {
        val manifest = get("$base/chapter/$cid/urls?catalog=local&prefetch=0")
        assertEquals(plates.size, manifest.getInt("count"))
        val pages = manifest.getJSONArray("images")
        assertEquals(plates.size, pages.length())
        for ((index, plate) in plates.withIndex()) {
            val page = pages.getJSONObject(index)
            assertTrue(page.getBoolean("local"))
            val path = page.getString("url")
            assertEquals("$base/chapter/$cid/img/$index?catalog=local", path)
            // EngineGateway's text API decodes UTF-8. Use the reader's authenticated image endpoint for bytes.
            val connection = URL(ep.imageOrigin + path).openConnection() as HttpURLConnection
            val bytes = try {
                connection.instanceFollowRedirects = false
                connection.useCaches = false
                connection.connectTimeout = 5_000
                connection.readTimeout = 10_000
                connection.setRequestProperty("X-Mobile-Token", ep.token)
                assertEquals(path, 200, connection.responseCode)
                connection.inputStream.use { it.readBytes() }
            } finally {
                connection.disconnect()
            }
            assertArrayEquals("本地第 ${index + 1} 页与 $plate 不一致", asset("$plate.png"), bytes)
            val bitmap = requireNotNull(BitmapFactory.decodeByteArray(bytes, 0, bytes.size)) { "Android 无法解码 $path" }
            try {
                assertEquals(224, bitmap.width)
                assertEquals(280, bitmap.height)
            } finally {
                bitmap.recycle()
            }
        }
    }

    @Test fun baselineThenTwoCatalogChangesProduceReadableOfflinePages() {
        connect()
        optInOnDetail()
        checkOne()
        assertActivePolicy("建立基线后")
        upstream.callAttr("remember_subscription")
        assertEquals("idle", get(task).getString("status"))
        assertTrue(get("$base?catalog=local").getJSONArray("downloaded").length() == 0)
        assertEquals(emptyList<String>(), evidence().getJSONArray("transfers").strings())

        upstream.callAttr("publish", 1)
        checkOne()
        finished(listOf("30"), 2)
        readChapter("30", "soundings", "benchmark")
        assertEquals(listOf("30"), get("$base?catalog=local").getJSONArray("downloaded").strings())
        val firstTransfers = listOf("30/benchmark", "30/soundings")
        assertEquals(firstTransfers, evidence().getJSONArray("transfers").strings().sorted())
        assertActivePolicy("首轮下载完成后")

        upstream.callAttr("publish", 2)
        checkOne()
        val second = finished(listOf("40", "90"), 2)
        assertActivePolicy("第二轮下载完成后")
        checkOne() // unchanged catalog after a completed second batch
        assertEquals(second.getDouble("started_at"), get(task).getDouble("started_at"), 0.0)
        upstream.callAttr("disconnect")
        assertEquals(listOf("30", "40", "90"), get("$base?catalog=local").getJSONArray("downloaded").strings().sorted())
        readChapter("30", "soundings", "benchmark")
        readChapter("40", "handover")
        readChapter("90", "nightwatch")
        val network = evidence()
        assertEquals(firstTransfers + listOf("40/handover", "90/nightwatch"),
            network.getJSONArray("transfers").strings().sorted())
        assertEquals(emptyList<String>(), network.getJSONArray("offline_attempts").strings())
    }

    @After fun cleanup() {
        try {
            ui.activityRule.scenario.close()
            if (::upstream.isInitialized) {
                awaitJson("$checkBase/status") { !it.getBoolean("running") }
                if (get(task).getString("status") in setOf("running", "queued")) {
                    post("/api/tasks/manga_baozi:$book/stop")
                }
                upstream.callAttr("join_worker")
                delete("$base/downloads")
                delete("/api/manga/library/baozi/$book")
                delete(favorite)
                upstream.callAttr("remove_test_files")
            }
        } finally {
            if (::upstream.isInitialized) upstream.callAttr("close")
            MangaReadCache.invalidate("baozi", book)
            if (::loader.isInitialized) releaseEngineImageLoader(loader)
            if (::engine.isInitialized) engine.close()
        }
    }
}
