package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import kotlinx.coroutines.CompletableDeferred
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.atomic.AtomicInteger

/** In-memory transport for AppShell. No request is forwarded to the embedded engine or a publisher. */
internal class RssBulletinFixture(
    context: Context,
    count: Int,
    private val blankText: Boolean = false,
    private val articleWasDrawn: (String) -> Boolean,
) : EngineGateway(context) {
    val feedId = "station-maintenance"
    val url = "https://engineering.example.invalid/bulletins.atom"
    val title = "泵站设备维护通报"
    val failure = "维护通报上游超时"
    val holdsDetail = CompletableDeferred<Unit>()
    val detailRequested = CompletableDeferred<Unit>()
    val additions = CopyOnWriteArrayList<String>()
    val readWrites = CopyOnWriteArrayList<ReadWrite>()
    val deletes = AtomicInteger()
    val refreshes = AtomicInteger()
    private val feedPath = "/api/rss/$feedId"
    private val entriesPath = "$feedPath/entries"
    private val numbers = (1..count).toList()
    private val read = mutableSetOf<Int>()
    private var subscribed = false
    private var lastError = ""
    val cachedAt = "2026-10-14T08:00:00Z"
    val failedCheckAt = "2026-10-15T08:00:00Z"

    data class ReadWrite(val number: Int, val read: Boolean, val bodyDrawn: Boolean)

    fun entryId(number: Int) = "pump-report-$number"
    fun entryLink(number: Int) = "https://engineering.example.invalid/reports/$number?revision=2#alignment"
    private fun entryTitle(number: Int) = "循环泵振动复测记录 $number"
    fun body(number: Int) = if (blankText) "" else
        "值班工程师复核了第 $number 号测点的振动频谱。\n\n下次检修时复核联轴器对中偏差。"

    private fun feed() = JSONObject().put("id", feedId).put("url", url).put("title", title)
        .put("count", numbers.size).put("unread", numbers.size - read.size)
        .put("updated_at", cachedAt).put("last_checked", if (lastError.isEmpty()) cachedAt else failedCheckAt)
        .put("error", lastError)

    private fun metadata(n: Int) = JSONObject().put("id", entryId(n)).put("title", entryTitle(n))
        .put("author", "设备可靠性工程组").put("published", cachedAt)
        .put("link", entryLink(n)).put("read", n in read)

    private fun entries(uri: Uri): JSONObject {
        val unread = uri.getQueryParameter("unread") == "1"
        val offset = uri.getQueryParameter("offset")?.toInt() ?: 0
        val limit = uri.getQueryParameter("limit")?.toInt() ?: 30
        require(limit > 0)
        val eligible = numbers.filter { !unread || it !in read }
        val page = eligible.drop(offset).take(limit)
        val next = offset + page.size
        return JSONObject().put("feed", feed()).put("items", JSONArray(page.map(::metadata)))
            .put("next_offset", if (next < eligible.size) next else JSONObject.NULL)
    }

    override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
        // Only these empty startup/discovery replies are needed to navigate from the real shelf.
        val shell = when (path) {
            "/api/books" -> """{"books":[]}"""
            "/api/manga/library" -> """{"comics":[]}"""
            "/api/manga/history?view=timeline" -> """{"history":[]}"""
            "/api/manga/library/check-updates/status" -> """{"running":false,"results":[]}"""
            "/api/manga/favorites" -> """{"favorites":[]}"""
            "/api/manga/favorites/check-updates/status" -> """{"running":false,"total":0,"checked":0,"succeeded":0,"failed":0}"""
            "/api/discovery-feed" -> """{"items":[],"ttl_seconds":3600}"""
            else -> null
        }
        if (shell != null) return HttpText(200, shell)

        val uri = Uri.parse(path)
        val route = uri.path
        if (route == "/api/rss") return synchronized(this) {
            val feeds = JSONArray()
            if (subscribed) feeds.put(feed())
            HttpText(200, JSONObject().put("feeds", feeds).toString())
        }
        if (route == entriesPath) return synchronized(this) {
            check(subscribed)
            HttpText(200, entries(uri).toString())
        }
        val number = numbers.single { route == "$entriesPath/${entryId(it)}" }
        detailRequested.complete(Unit)
        holdsDetail.await()
        return synchronized(this) {
            check(subscribed)
            val entry = metadata(number).put("text", body(number))
            HttpText(200, JSONObject().put("feed", feed()).put("entry", entry).toString())
        }
    }

    override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
        if (path == "/api/manga/favorites/check-updates") return HttpText(200, """{"started":0}""")
        if (path == "/api/rss") return synchronized(this) {
            val submitted = JSONObject(requireNotNull(json)).getString("url")
            check(submitted == url)
            additions.add(submitted)
            val added = !subscribed
            subscribed = true
            HttpText(200, JSONObject().put("feed", feed()).put("added", added).toString())
        }
        if (path == "$feedPath/refresh") return synchronized(this) {
            check(subscribed)
            refreshes.incrementAndGet()
            lastError = failure
            HttpText(502, JSONObject().put("error", failure).put("feed", feed()).toString())
        }
        val number = numbers.single { path == "$entriesPath/${entryId(it)}/read" }
        val newRead = JSONObject(requireNotNull(json)).get("read") as Boolean
        val drawn = articleWasDrawn(body(number))
        return synchronized(this) {
            check(subscribed)
            readWrites.add(ReadWrite(number, newRead, drawn))
            if (newRead) read.add(number) else read.remove(number)
            HttpText(200, JSONObject().put("feed", feed()).put("entry", metadata(number)).toString())
        }
    }

    override suspend fun httpDelete(port: Int, path: String, auth: Boolean): HttpText = synchronized(this) {
        check(subscribed && path == feedPath)
        deletes.incrementAndGet()
        subscribed = false
        read.clear()
        lastError = ""
        HttpText(200, """{"ok":true}""")
    }

    override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int, onEvent: (JSONObject) -> Unit): Int =
        error("Unexpected event stream: $path")
}
