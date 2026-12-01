package com.webnovel.mobile

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

internal data class PositionWork(val kind: String, val key: String, val source: String = "", val targetJson: String? = null) {
    fun json(): JSONObject = targetJson?.let(::JSONObject) ?: JSONObject().put("kind", kind).put("key", key).apply {
        if (source.isNotEmpty()) put("source", source)
    }
}

internal data class PositionRecord(val work: PositionWork, val title: String, val chapter: String,
                                   val position: String, val updatedSeconds: Long?)
internal data class PositionChapter(val id: String, val name: String, val index: Int, val canKeep: Boolean)
internal data class PositionResults<T>(val rows: List<T>, val total: Int, val next: Int?)
internal data class PositionPreview(val old: PositionRecord, val current: PositionRecord?, val revision: String,
                                    val suggestion: PositionChapter?, val chapters: PositionResults<PositionChapter>)

internal fun JSONObject.record(): PositionRecord {
    val ref = getJSONObject("work")
    return PositionRecord(PositionWork(ref.getString("kind"), ref.getString("key"), ref.optString("source")),
        getString("title"), optString("chapter"), optString("position"), (opt("updated_at") as? Number)?.toLong())
}

private fun JSONObject.chapter() = PositionChapter(getString("id"), getString("name"), getInt("index"), getBoolean("can_keep_position"))

internal fun <T> JSONObject.results(field: String, offset: Int, parse: (JSONObject) -> T): PositionResults<T> {
    val rows = getJSONArray(field)
    val next = (opt("next_offset") as? Number)?.toInt()
    check(next == null || next > offset) { "无法核对下一页的位置" }
    return PositionResults(List(rows.length()) { parse(rows.getJSONObject(it)) }, getInt("total"), next)
}

internal class ReadingPositionApi(private val gateway: MangaSearchGateway, private val port: Int, private val work: PositionWork) {
    suspend fun history(query: String, offset: Int): PositionResults<PositionRecord> = withContext(Dispatchers.IO) {
        val data = gateway.httpPost(port, "/api/reading-position/history", JSONObject().put("work", work.json())
            .put("query", query).put("offset", offset).put("limit", 20).toString()).parsed()
        data.results("items", offset) { it.record() }
    }

    suspend fun preview(previous: PositionWork, query: String, offset: Int): PositionPreview = withContext(Dispatchers.IO) {
        val data = gateway.httpPost(port, "/api/reading-position/preview", JSONObject().put("work", work.json())
            .put("previous", previous.json()).put("query", query).put("offset", offset).put("limit", 20).toString()).parsed()
        val old = data.getJSONObject("old").record()
        check(old.work == previous) { "旧版本的阅读记录已变化，请重新选择。" }
        PositionPreview(old, data.optJSONObject("current")?.record(), data.getString("revision"),
            data.optJSONObject("suggestion")?.chapter(), data.results("chapters", offset) { it.chapter() })
    }

    suspend fun apply(previous: PositionWork, preview: PositionPreview, chapter: PositionChapter, keep: Boolean): String {
        require(!keep || chapter.canKeep)
        val reply = gateway.httpPost(port, "/api/reading-position/apply", JSONObject().put("work", work.json())
            .put("previous", previous.json()).put("revision", preview.revision).put("chapter_id", chapter.id)
            .put("position", if (keep) "previous" else "start").toString())
        if (reply.code == 409) error("阅读记录或目录已变化，请重新核对。")
        val data = reply.parsed()
        check(data.getBoolean("ok") && data.getString("chapter_id") == chapter.id) { "未能核对保存结果，请重新读取。" }
        return "${data.getInt("index")} · ${data.getString("name")}"
    }
}
