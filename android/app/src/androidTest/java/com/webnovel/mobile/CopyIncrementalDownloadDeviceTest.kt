package com.webnovel.mobile

import android.graphics.BitmapFactory
import android.os.Bundle
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.LargeTest
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URL
import java.security.MessageDigest

/** Opt-in check of the original incident, on an empty isolated library and the live publisher. */
@RunWith(AndroidJUnit4::class)
@LargeTest
class CopyIncrementalDownloadDeviceTest {
    private val root = "/api/manga/copymanga/shezhangyujiuyuxing"
    private val old = "3b77390f-c4d7-11f1-8ff4-fa163e02432f"
    private val next = "be6236cb-c985-11f1-80bc-fa163e02432f"

    private fun note(message: String) {
        InstrumentationRegistry.getInstrumentation().sendStatus(2, Bundle().apply {
            putString("stream", "\n$message\n")
        })
    }

    private suspend fun missing(gateway: EngineGateway, ep: EngineEndpoint): Set<String> {
        val result = gateway.httpPost(ep.port, "$root/check-update").parsed()
        check(result.getBoolean("ok")) { result.optString("error") }
        val list = result.getJSONArray("missing_ids")
        val ids = (0 until list.length()).map { list.getString(it) }.toSet()
        check(ids.size == result.getInt("missing_count"))
        return ids
    }

    private suspend fun download(gateway: EngineGateway, ep: EngineEndpoint, chapter: String) {
        val selection = JSONObject().put("chapters", JSONArray().put(chapter))
        val submitted = gateway.httpPost(ep.port, "$root/download", selection.toString()).parsed()
        note("已提交章节 $chapter，返回状态 ${submitted.optString("status")}")
        var previous = ""
        withTimeout(240_000) {
            do {
                delay(500)
                val job = gateway.httpText(ep.port,
                    "/api/manga/download/status?source=copymanga&cid=shezhangyujiuyuxing").parsed()
                val status = job.getString("status")
                val progress = "$status · ${job.optInt("images_done")}/${job.optInt("images_total")}"
                if (progress != previous) {
                    note(progress)
                    previous = progress
                }
                check(status !in setOf("error", "paused", "stopped", "idle")) {
                    "下载停止，状态 $status，原因 ${job.optString("stop_reason")}"
                }
            } while (status != "done")
        }
    }

    private suspend fun localPages(gateway: EngineGateway, ep: EngineEndpoint, chapter: String): List<String> {
        val path = "$root/chapter/$chapter"
        val listing = gateway.httpText(ep.port, "$path/urls?catalog=local").parsed()
        val count = listing.getInt("count")
        check(listing.getBoolean("local_only") && count > 0)
        return (0 until count).map { index ->
            val connection = URL(ep.imageOrigin + "$path/img/$index?catalog=local")
                .openConnection(Proxy.NO_PROXY) as HttpURLConnection
            try {
                connection.connectTimeout = 5000
                connection.readTimeout = 20000
                connection.setRequestProperty("X-Mobile-Token", ep.token)
                check(connection.responseCode == 200)
                val bytes = connection.inputStream.use { it.readBytes() }
                val bitmap = checkNotNull(BitmapFactory.decodeByteArray(bytes, 0, bytes.size))
                bitmap.recycle()
                MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
            } finally { connection.disconnect() }
        }
    }

    @Test fun newChapterDoesNotReplaceOrRepeatPreviousChapter() = runBlocking {
        assumeTrue(InstrumentationRegistry.getArguments().getString("copyIncremental") == "yes")
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        check(ctx.packageName == "com.webnovel.mobile.inboxqa")
        Shell.run("am start -W -n com.webnovel.mobile.inboxqa/com.webnovel.mobile.MainActivity")
        val gateway = EngineGateway(ctx)
        try {
            val ep = (gateway.connect() as EngineState.Ready).endpoint
            note("开始检查隔离书库和源站目录")
            val initial = missing(gateway, ep)
            check(old in initial && next in initial) { "需要源站含两话且测试书库尚未下载它们" }
            download(gateway, ep, old)
            val before = localPages(gateway, ep, old)
            note("第41话已逐页解码，共 ${before.size} 页")
            val delta = missing(gateway, ep)
            check(old !in delta && next in delta)
            download(gateway, ep, next)
            val after = localPages(gateway, ep, next)
            check(before == localPages(gateway, ep, old))
            check(before != after) { "两话正文逐页摘要完全相同" }
            check(missing(gateway, ep).none { it == old || it == next })
            note("第42话已逐页解码，共 ${after.size} 页；第41话保持原页序和摘要，再检查两话均无缺失")
        } finally { gateway.close() }
    }
}
