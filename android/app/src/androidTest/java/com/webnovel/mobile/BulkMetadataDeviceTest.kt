package com.webnovel.mobile

import android.view.ViewGroup
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.core.view.descendants
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit

class BulkMetadataDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private lateinit var web: WebView
    private fun js(script: String): String {
        val result = ArrayBlockingQueue<String>(1)
        ui.runOnUiThread { web.evaluateJavascript(script) { result.offer(it) } }
        return requireNotNull(result.poll(8, TimeUnit.SECONDS))
    }
    private fun until(script: String) = ui.waitUntil(script, 40_000) { js(script) == "true" }
    private fun open() {
        ui.openCachedShelf()
        ui.onNodeWithTag("shelf_cached_list").performScrollToNode(hasTestTag("bulk_metadata_entry"))
        ui.onNodeWithTag("bulk_metadata_entry").performClick()
        ui.waitUntil("批量改书目页面", 40_000) {
            ui.runOnUiThread {
                WindowInspector.getGlobalWindowViews().filterIsInstance<ViewGroup>()
                    .flatMap { it.descendants.filterIsInstance<WebView>().toList() }
                    .firstOrNull { it.url.orEmpty().contains("view=bulk-metadata") }?.also { web = it } != null
            }
        }
        until("document.querySelectorAll('#editions input').length >= 4 && !document.querySelector('#controls').disabled")
    }

    @Test fun shelfPreviewApplyReopenAndUndoOneFieldAtATime() {
        val ctx = ui.activity.applicationContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        val id = UUID.randomUUID().toString().take(8)
        val novels = (1..3).map { SelfTestBook("bulk_${id}_$it", "海港观察") }
        val comic = SelfTestComic()
        val gateway = EngineGateway(ctx)
        val runtime = File(ctx.filesDir, "runtime")
        val progress = File(runtime, "book_progress.json")
        var batch = ""
        try {
            novels.forEach { novel ->
                novel.create()
                val folder = File(runtime, "books/${novel.bookKey}")
                val state = File(folder, "_state.json")
                val data = JSONObject(state.readText())
                data.getJSONObject("book").put("source_uid", "local").put("book_url","urn:bulk:${novel.bookKey}")
                state.writeText(data.toString())
                File(folder,"original.txt").writeText("原版 ${novel.bookKey}")
            }
            comic.create()
            progress.writeText(JSONObject().put(novels[0].bookKey,JSONObject().put("idx",2)).toString())
            val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            fun get(path: String) = JSONObject(runBlocking { gateway.httpText(ep.port,path) }.body)
            fun snapshot(): Map<File,List<Byte>> {
                val dirs = novels.map { File(runtime,"books/${it.bookKey}") } +
                    File(runtime,"manga/downloads/${comic.sourceKey}/${comic.comicIdValue}")
                val files = dirs.flatMap { dir -> dir.walk().filter { it.isFile && it.name != "_metadata.json" }.toList() } +
                    listOf(progress, File(runtime,"manga/_history.json")).filter { it.isFile }
                return files.associateWith { MessageDigest.getInstance("SHA-256").digest(it.readBytes()).toList() }
            }
            val before = snapshot()
            ui.activityRule.scenario.recreate()
            open()
            for (key in listOf(novels[0].bookKey,novels[1].bookKey,comic.comicIdValue)) {
                js("Array.from(document.querySelectorAll('#editions input')).find(x=>JSON.parse(x.value).at(-1)==='$key').click()")
            }
            for ((key,value) in mapOf("author" to "林岚","series" to "海港观测")) {
                js("document.querySelector('#use-$key').click();document.querySelector('#$key').value='$value'")
            }
            js("document.querySelector('#preview').click()")
            until("document.querySelector('#scope').textContent.includes('3 个版本的 5 个字段')")
            assertTrue(js("document.querySelector('#rows').innerText").contains("此类型不支持个人作者"))
            assertEquals(before,snapshot())
            js("document.querySelector('#apply').click()")
            until("document.querySelector('[role=status]').textContent==='批次已执行' && !document.querySelector('#controls').disabled")
            batch = js("document.querySelector('#history').value").trim('"')
            assertTrue(batch.matches(Regex("[0-9a-f]{32}")))
            val first = novels[0].detailUrl
            assertEquals("林岚",get(first).getString("author"))
            assertEquals("海港观测",get(comic.detailUrl).getString("series"))
            // A separate single-book editor writes through the production metadata route.
            val rev = get("$first/catalog-match").getString("revision")
            val edit = JSONObject().put("state_revision",rev).put("metadata",JSONObject().put("author","个人后来校订"))
            assertEquals(200,runBlocking { gateway.httpPost(ep.port,"$first/metadata",edit.toString()) }.code)
            ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
            ui.onNodeWithTag("bulk_metadata_entry").performClick()
            ui.waitUntil(20_000) { ui.runOnUiThread {
                WindowInspector.getGlobalWindowViews().filterIsInstance<ViewGroup>()
                    .flatMap { it.descendants.filterIsInstance<WebView>().toList() }
                    .firstOrNull { it.url.orEmpty().contains("view=bulk-metadata") && it !== web }
                    ?.also { web = it } != null
            } }
            until("document.querySelector('#history')?.value === '$batch'")
            js("document.querySelector('#open').click()")
            until("document.querySelectorAll('#rows input').length === 5")
            js("for(const x of document.querySelectorAll('#rows input')) if(JSON.parse(x.dataset.work).at(-1)==='${novels[0].bookKey}' || x.dataset.work.includes('${comic.comicIdValue}')) x.click();document.querySelector('#undo').click()")
            until("document.querySelector('[role=status]').textContent==='已核对所选字段'")
            assertTrue(js("document.querySelector('#rows').innerText").contains("已保留后续编辑"))
            assertEquals("个人后来校订",get(first).getString("author"))
            assertEquals("",get(first).getString("series"))
            assertEquals("林岚",get(novels[1].detailUrl).getString("author"))
            assertEquals("自检",get(novels[2].detailUrl).getString("author"))
            assertFalse(File(runtime, "books/${novels[2].bookKey}/_metadata.json").exists())
            assertEquals(before,snapshot())
        } finally {
            gateway.close()
            if (batch.matches(Regex("[0-9a-f]{32}"))) File(runtime,"bulk-metadata/$batch.json").delete()
            comic.cleanup()
            novels.asReversed().forEach { it.cleanup() }
        }
    }
}
