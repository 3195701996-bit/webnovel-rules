package com.webnovel.mobile

import android.text.TextUtils
import com.chaquo.python.Python
import java.io.Closeable
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals

internal data class IssueArticle(val title: String, val date: String = "", val hasText: Boolean = true) {
    val body = "Bench log for $title. Force channel A & B agreed within 2 µN."
    val link = "https://metrology.example/bulletins/" + title.replace(' ', '-')
}

internal data class IssueFeed(val id: String, val title: String)

/** Subscribe through the real engine. Each local Atom response can be read exactly once. */
internal class RssIssueFeeds(private val gateway: EngineGateway, private val port: Int) : Closeable {
    private val builtins = Python.getInstance().getModule("builtins")
    private val scope = builtins.callAttr("dict")
    private val subscriptions = mutableListOf<IssueFeed>()
    init {
        builtins.callAttr("exec", """
            from contextlib import nullcontext
            from io import BytesIO
            from engine import rss
            original = rss.resource
            documents = {}
            unexpected = []
            def fetch_fixture(url, limit, seconds):
                if url not in documents:
                    unexpected.append(url)
                    raise OSError('No publisher transport during issue composition')
                return nullcontext((url, 'application/atom+xml', BytesIO(documents.pop(url).encode())))
            rss.resource = fetch_fixture
        """.trimIndent(), scope)
    }

    fun subscribe(title: String, vararg articles: IssueArticle): IssueFeed {
        val url = "https://metrology.example/feeds/" + UUID.randomUUID()
        val xml = buildString {
            append("<feed xmlns='http://www.w3.org/2005/Atom'><title>${TextUtils.htmlEncode(title)}</title>")
            for (article in articles) {
                append("<entry><title>${TextUtils.htmlEncode(article.title)}</title>")
                append("<id>${article.link}</id><link href='${article.link}'/>")
                append("<author><name>Calibration Office</name></author>")
                if (article.date.isNotEmpty()) append("<published>${article.date}</published>")
                if (article.hasText) append("<content>${TextUtils.htmlEncode(article.body)}</content>")
                append("</entry>")
            }
            append("</feed>")
        }
        scope.callAttr("__getitem__", "documents").callAttr("__setitem__", url, xml)
        val response = runBlocking { gateway.httpPost(port, "/api/rss", JSONObject().put("url", url).toString()) }
        assertEquals(response.body, 201, response.code)
        val row = JSONObject(response.body).getJSONObject("feed")
        val feed = IssueFeed(row.getString("id"), row.getString("title"))
        subscriptions.add(feed)
        assertEquals(title, feed.title)
        assertEquals(articles.size, row.getInt("count"))
        return feed
    }

    private fun entries(feed: IssueFeed): List<JSONObject> {
        val response = runBlocking { gateway.httpText(port, "/api/rss/${feed.id}/entries?limit=200") }
        assertEquals(response.body, 200, response.code)
        val rows = JSONObject(response.body).getJSONArray("items")
        return (0 until rows.length()).map(rows::getJSONObject)
    }

    fun markRead(feed: IssueFeed, article: IssueArticle) {
        val id = entries(feed).single { it.getString("title") == article.title }.getString("id")
        val response = runBlocking { gateway.httpPost(port, "/api/rss/${feed.id}/entries/$id/read", """{"read":true}""") }
        assertEquals(response.body, 200, response.code)
    }

    fun readFlags() = subscriptions.associate { feed ->
        feed.id to entries(feed).associate { it.getString("id") to it.getBoolean("read") }
    }

    fun assertNoRefresh() = assertEquals("Unexpected publisher request", "[]",
        scope.callAttr("__getitem__", "unexpected").toString())

    override fun close() {
        builtins.callAttr("exec", "rss.resource = original", scope)
        runBlocking { for (feed in subscriptions) gateway.httpDelete(port, "/api/rss/${feed.id}") }
    }
}
