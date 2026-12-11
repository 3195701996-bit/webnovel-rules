package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test

/** Actual private-storage CBZ -> native reader -> new process, origin off. */
class PrivateSmbStreamDeviceTest : PrivateFilesDeviceUi() {
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val provider get() = InstrumentationRegistry.getArguments().getString("privateComicProvider") ?: "smb"
    private val marker get() = File(ctx.filesDir, "private-comic-$provider.json")
    private val phase get() = InstrumentationRegistry.getArguments().getString("privateComic")

    private fun root() {
        val root = hasTestTag("nav_shelf")
        val ready = root or hasTestTag("manga_pager") or hasTestTag("manga_pages") or
            hasTestTag("manga_detail_list") or hasTestTag("book_detail_list") or hasTestTag("novel_reader_title")
        node(ready)
        repeat(6) {
            if (ui.onAllNodes(root).fetchSemanticsNodes(atLeastOneRootRequired = false).isEmpty()) {
                ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
                ui.waitForIdle()
            }
        }
        node(root)
    }

    private fun pixel(page: Int, blue: Boolean) {
        ui.waitUntil("实际解码第 $page 页", 15_000) {
            val image = ui.onAllNodesWithContentDescription("第 $page 页", useUnmergedTree = true)
                .fetchSemanticsNodes().firstOrNull() ?: return@waitUntil false
            val bounds = image.boundsInRoot
            if (bounds.width <= 0 || bounds.height <= 0) return@waitUntil false
            val shot = inst.uiAutomation.takeScreenshot()
            try {
                val value = shot.getPixel(bounds.center.x.toInt().coerceIn(0, shot.width - 1),
                    bounds.center.y.toInt().coerceIn(0, shot.height - 1))
                if (blue) Color.blue(value) > 220 && Color.red(value) < 40
                else Color.red(value) > 220 && Color.blue(value) < 40
            } finally { shot.recycle() }
        }
    }

    private fun request(url: String, token: String? = null): ByteArray {
        val connection = URL(url).openConnection() as HttpURLConnection
        try {
            connection.connectTimeout = 5000; connection.readTimeout = 15_000
            if (token != null) connection.setRequestProperty("X-Mobile-Token", token)
            assertEquals(200, connection.responseCode)
            return connection.inputStream.use { it.readBytes() }
        } finally { connection.disconnect() }
    }

    private fun hash(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)
        .joinToString("") { "%02x".format(it) }

    private fun screenshot(label: String) {
        inst.uiAutomation.waitForIdle(250, 5000)
        val shot = inst.uiAutomation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null), "$provider-stream-$label.png").outputStream().use {
            assertTrue(shot.compress(Bitmap.CompressFormat.PNG, 100, it))
        } } finally { shot.recycle() }
    }

    @Test fun personalArchiveReadsChosenPagesAndResumesWithoutOrigin() {
        assumeTrue(phase in setOf("seed", "cold"))
        check(provider in setOf("smb", "webdav", "s3"))
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderPdf151")
        ctx.getSharedPreferences("reader_prefs", Context.MODE_PRIVATE).edit()
            .putInt("manga_prefetch_pages", 0).putBoolean("manga_paged", true)
            .putBoolean("manga_wide_spreads", false).commit()
        val gateway = EngineGateway(ctx)
        try {
            val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
            root()
            if (phase == "seed") {
                val settings = JSONObject(File(ctx.filesDir, "smb065-fixture.json").readText())
                openLocation("private_" + if (provider == "webdav") "dav" else provider)
                val fields = JSONObject.quote(settings.getJSONObject("connection").toString())
                js("""(() => { const f=document.querySelector('#connect'), values=JSON.parse($fields);
                    for (const [k,v] of Object.entries(values)) if(f.elements.namedItem(k)) f.elements[k].value=v;
                    f.requestSubmit(); })()""")
                until("document.querySelector('#files').textContent.includes('海岸画册.cbz')")
                js("Array.from(document.querySelectorAll('#files button')).find(b=>b.getAttribute('aria-label')==='逐页阅读 · 海岸画册.cbz').click()")
                node(hasTestTag("manga_detail_list"))
                val chapter = "ch_" + hash("第2卷".toByteArray()).take(24)
                node(hasTestTag("manga_detail_list")).performScrollToNode(hasTestTag("detail_chapter:$chapter"))
                node(hasTestTag("detail_chapter:$chapter")).performClick()
                pixel(1, false)
                node(hasTestTag("manga_pager")).performTouchInput { click(center) }
                node(hasTestTag("reader_progress_slider")).performSemanticsAction(SemanticsActions.SetProgress) {
                    assertTrue(it(1f))
                }
                pixel(2, true)
                var history = JSONObject()
                ui.waitUntil("第二页已保存到引擎", 10_000) {
                    val response = runBlocking { gateway.httpText(ep.port, "/api/manga/history?view=timeline") }
                    if (!response.ok) return@waitUntil false
                    val rows = JSONObject(response.body).getJSONArray("history")
                    (0 until rows.length()).map { rows.getJSONObject(it) }.firstOrNull {
                        it.optString("source") == "private_cbz" && it.optString("chapter_id") == chapter &&
                            it.optString("pos").endsWith(" P2")
                    }?.let { history = it; true } ?: false
                }
                val path = "/api/manga/private_cbz/${history.getString("comic_id")}/chapter/$chapter/img/1"
                val bytes = request(ep.imageOrigin + path, ep.token)
                val image = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)!!
                try { assertTrue(Color.blue(image.getPixel(300, 450)) > 220) } finally { image.recycle() }
                assertEquals("stopped", request(settings.getString("stop")).toString(Charsets.UTF_8))
                assertArrayEquals(bytes, request(ep.imageOrigin + path, ep.token))
                marker.writeText(JSONObject().put("image", path).put("sha256", hash(bytes))
                    .put("comic_id", history.getString("comic_id")).put("title", history.getString("title"))
                    .put("pid", android.os.Process.myPid()).toString())
                screenshot("seed-blue")
                File(ctx.filesDir, "smb065-fixture.json").delete()
                if (ui.onAllNodesWithTag("reader_progress_slider").fetchSemanticsNodes().isNotEmpty()) {
                    ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
                    ui.waitUntil(3000) { ui.onAllNodesWithTag("reader_progress_slider").fetchSemanticsNodes().isEmpty() }
                }
                ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
                node(hasTestTag("manga_detail_list")).performScrollToNode(hasTestTag("manga_read_primary"))
                node(hasTestTag("manga_read_primary")).performClick()
                pixel(2, true)
            } else {
                val saved = JSONObject(marker.readText())
                assertNotEquals(saved.getInt("pid"), android.os.Process.myPid())
                assertEquals(saved.getString("sha256"), hash(request(ep.imageOrigin + saved.getString("image"), ep.token)))
                node(hasTestTag("nav_shelf")).performClick()
                node(hasText("最近阅读") and hasClickAction()).performClick()
                node(hasText(saved.getString("title"), substring = true) and hasClickAction()).performClick()
                node(hasTestTag("manga_read_primary")).performClick()
                pixel(2, true)
                ui.waitUntil("同一画册从最近阅读续读", 8000) {
                    val response = runBlocking { gateway.httpText(ep.port, "/api/manga/history?view=timeline") }
                    response.ok && JSONObject(response.body).getJSONArray("history").getJSONObject(0)
                        .optString("comic_id") == saved.getString("comic_id")
                }
                screenshot("cold-blue")
            }
        } finally { gateway.close() }
    }
}
