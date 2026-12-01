package com.webnovel.mobile

import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

internal data class ActivityBook(val kind: String, val key: String, val source: String = "") {
    companion object {
        fun manga(source: String, id: String) = ActivityBook("manga",
            OfflineStore.canonicalMangaId(source, id), OfflineStore.canonicalMangaSource(source))
    }
    init { require(key.isNotBlank() && ((kind == "novel" && source.isEmpty()) || (kind == "manga" && source.isNotBlank()))) }
}
internal data class BookActivityPage(val book: ActivityBook, val title: String) : Dest
internal data class BookEvent(val id: String, val day: String, val time: Long, val label: String, val detail: String)
internal data class ActivityBatch(val rows: List<BookEvent>, val next: String?)

internal suspend fun fetchBookActivity(gateway: MangaSearchGateway, port: Int, work: ActivityBook,
                                       zone: String, order: String, cursor: String?): ActivityBatch = withContext(Dispatchers.IO) {
    val path = "/api/book-activity?kind=${work.kind}&key=${Uri.encode(work.key)}&order=$order&tz=${Uri.encode(zone)}&limit=40" +
        (if (work.source.isEmpty()) "" else "&source=${Uri.encode(work.source)}") +
        (cursor?.let { "&cursor=${Uri.encode(it)}" } ?: "")
    val reply = gateway.httpText(port, path)
    check(reply.ok) {
        val reason = runCatching { JSONObject(reply.body).optString("error") }.getOrNull().orEmpty()
        reason.ifBlank { "读取活动失败" } + "（HTTP ${reply.code}）"
    }
    val result = JSONObject(reply.body)
    val returned = result.getJSONObject("work")
    check(result.getBoolean("ok") && returned.getString("kind") == work.kind && returned.getString("key") == work.key &&
        returned.optString("source") == work.source) { "活动记录与当前版本不符" }
    val events = result.getJSONArray("events")
    val rows = List(events.length()) { i ->
        val row = events.getJSONObject(i)
        BookEvent(row.getString("id"), row.getString("day"), row.getLong("at_ms"), row.getString("label"), row.getString("detail"))
    }
    val next = result.opt("next_cursor") as? String
    check(next == null || next.isNotBlank() && next != cursor && rows.isNotEmpty()) { "分页位置无效" }
    check(rows.isNotEmpty() || cursor != null || result.optString("empty_reason") == "no_dated_evidence") { "无法核对活动记录" }
    ActivityBatch(rows, next)
}
