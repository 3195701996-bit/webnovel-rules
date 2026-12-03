package com.webnovel.mobile

import java.net.URLEncoder
import org.json.JSONObject

internal data class RssFeed(
    val id: String, val url: String, val title: String, val count: Int, val unread: Int,
    val updatedAt: String, val lastChecked: String, val error: String, val fullText: Boolean = false,
)

internal data class RssEntry(
    val id: String, val title: String, val author: String, val published: String,
    val link: String, val read: Boolean, val sourceLabel: String = "", val originFailed: Boolean = false, val hasAudio: Boolean = false,
)

internal data class RssAudioDeclaration(val format: String, val size: Long?, val revision: String)
internal data class RssAudioCopy(val id: String, val format: String, val size: Long, val position: Long, val duration: Long)
internal data class RssAudioState(val current: RssAudioDeclaration?, val editions: List<RssAudioCopy>, val changed: Boolean)

internal data class RssArticle(val feed: RssFeed, val entry: RssEntry, val text: String)
internal data class RssRefresh(val feed: RssFeed, val error: String)
internal data class RssPage(val items: List<RssEntry>, val nextOffset: Int?) {
    fun append(page: RssPage) = RssPage((items + page.items).distinctBy { it.id }, page.nextOffset)

    // Offsets refer to the server's *current* filtered set. A read/unread change
    // before the cursor shifts both the visible prefix and the next request.
    fun update(entry: RssEntry, unreadOnly: Boolean, openedIndex: Int): RssPage {
        val index = items.indexOfFirst { it.id == entry.id }
        val rows = items.toMutableList()
        if (unreadOnly && entry.read) {
            if (index >= 0) rows.removeAt(index)
        } else if (index >= 0) {
            rows[index] = entry
        } else if (unreadOnly) {
            rows.add(openedIndex.coerceIn(0, rows.size), entry)
        }
        return RssPage(rows, nextOffset?.let { it + (rows.size - items.size) })
    }
}

private fun JSONObject.rssFeed() = RssFeed(getString("id"), getString("url"), getString("title"),
    getInt("count"), getInt("unread"), getString("updated_at"), getString("last_checked"), getString("error"), optBoolean("full_text"))

private fun JSONObject.rssEntry() = RssEntry(getString("id"), getString("title"), getString("author"),
    getString("published"), getString("link"), getBoolean("read"), optString("source_label"), optBoolean("origin_failed"), optBoolean("has_audio"))

private fun segment(id: String) = URLEncoder.encode(id, "UTF-8").replace("+", "%20")

internal class RssApi(private val gateway: MangaSearchGateway, private val port: Int) {
    private val root = "/api/rss"
    private fun feedPath(id: String) = "$root/${segment(id)}"
    private fun entryPath(fid: String, eid: String) = "${feedPath(fid)}/entries/${segment(eid)}"

    suspend fun feeds(): List<RssFeed> {
        val rows = gateway.httpText(port, root).parsed().getJSONArray("feeds")
        return List(rows.length()) { rows.getJSONObject(it).rssFeed() }
    }

    suspend fun add(url: String): Pair<RssFeed, Boolean> {
        val result = gateway.httpPost(port, root, JSONObject().put("url", url.trim()).toString()).parsed()
        return result.getJSONObject("feed").rssFeed() to result.getBoolean("added")
    }

    suspend fun refresh(fid: String): RssRefresh {
        val response = gateway.httpPost(port, "/api/rss/${segment(fid)}/refresh")
        if (response.code == 502 || response.code == 422) {
            val failure = JSONObject(response.body)
            return RssRefresh(failure.getJSONObject("feed").rssFeed(), failure.getString("error"))
        }
        return RssRefresh(response.parsed().getJSONObject("feed").rssFeed(), "")
    }

    suspend fun fullText(fid: String, enabled: Boolean): RssFeed =
        gateway.httpPost(port, "/api/rss/${segment(fid)}/full-text", JSONObject().put("enabled", enabled).toString())
            .parsed().getJSONObject("feed").rssFeed()

    suspend fun delete(fid: String) {
        check(gateway.httpDelete(port, "/api/rss/${segment(fid)}").parsed().getBoolean("ok")) { "取消订阅失败" }
    }

    suspend fun entries(fid: String, offset: Int, unread: Boolean): Pair<RssFeed, RssPage> {
        val query = "offset=$offset&limit=30" + if (unread) "&unread=1" else ""
        val result = gateway.httpText(port, "${feedPath(fid)}/entries?$query").parsed()
        val rows = result.getJSONArray("items")
        val next = if (result.isNull("next_offset")) null else result.getInt("next_offset")
        require(next == null || next > offset) { "条目分页位置无效" }
        return result.getJSONObject("feed").rssFeed() to
            RssPage(List(rows.length()) { rows.getJSONObject(it).rssEntry() }, next)
    }

    suspend fun article(fid: String, eid: String): RssArticle {
        val result = gateway.httpText(port, entryPath(fid, eid)).parsed()
        val entry = result.getJSONObject("entry")
        return RssArticle(result.getJSONObject("feed").rssFeed(), entry.rssEntry(), entry.getString("text"))
    }

    suspend fun audio(fid: String, eid: String): RssAudioState {
        val response = gateway.httpText(port, "${entryPath(fid, eid)}/audio").parsed()
        val current = response.optJSONObject("current")?.let {
            RssAudioDeclaration(it.getString("format"), if (it.isNull("size")) null else it.getLong("size"), it.getString("revision"))
        }
        val rows = response.getJSONArray("editions")
        val copies = List(rows.length()) { i ->
            val row = rows.getJSONObject(i)
            RssAudioCopy(row.getString("id"), row.getString("format"), row.getLong("size"),
                row.getLong("position_ms"), row.getLong("duration_ms"))
        }
        return RssAudioState(current, copies, response.getBoolean("changed"))
    }

    suspend fun saveAudio(fid: String, eid: String, revision: String, budget: Long): Boolean =
        gateway.httpPost(port, "/api/rss/${segment(fid)}/entries/${segment(eid)}/audio",
            JSONObject().put("revision", revision).put("budget_bytes", budget).toString()).parsed().getBoolean("created")

    suspend fun mark(fid: String, eid: String, read: Boolean): Pair<RssFeed, RssEntry> {
        val result = gateway.httpPost(port, "/api/rss/${segment(fid)}/entries/${segment(eid)}/read",
            JSONObject().put("read", read).toString()).parsed()
        return result.getJSONObject("feed").rssFeed() to result.getJSONObject("entry").rssEntry()
    }
}
