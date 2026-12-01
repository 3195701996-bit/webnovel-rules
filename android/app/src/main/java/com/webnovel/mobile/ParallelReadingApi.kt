package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.lazy.LazyListState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import kotlin.math.roundToInt

internal data class ParallelCursor(val url: String, val index: Int, val revision: String, val paragraph: Int, val fraction: Int) {
    fun json() = JSONObject().put("chapter_url", url).put("index", index).put("revision", revision)
        .put("paragraph", paragraph).put("fraction", fraction)

    companion object {
        fun parse(row: JSONObject) = ParallelCursor(row.getString("chapter_url"), row.getInt("index"),
            row.getString("revision"), row.getInt("paragraph"), row.getInt("fraction"))
    }
}

internal fun LazyListState.parallelCursor(ch: ChapterContent): ParallelCursor? {
    val item = layoutInfo.visibleItemsInfo.firstOrNull { it.index == firstVisibleItemIndex } ?: return null
    if (item.index !in 0..ch.paragraphs.size || item.size <= 0 || ch.url.isBlank() || ch.revision.isBlank()) return null
    return ParallelCursor(ch.url, ch.index, ch.revision, item.index - 1,
        (1000.0 * firstVisibleItemScrollOffset / item.size).roundToInt().coerceIn(0, 1000))
}

internal data class ParallelPair(val revision: Long, val left: String, val right: String?, val active: String,
                                 val positions: Map<String, ParallelCursor>) {
    fun book(side: String) = if (side == "left") left else right
}

internal data class ParallelBook(val key: String, val name: String, val caption: String, val linked: Boolean)
internal data class ParallelText(val chapter: ChapterContent, val at: ParallelCursor)
internal class ParallelFailure(val code: String, message: String) : Exception(message)

internal class ParallelReadingApi(private val gateway: MangaSearchGateway, private val port: Int, val anchor: String) {
    private val path = bookPath(anchor, "/parallel-reading")
    private fun pair(reply: HttpText): ParallelPair {
        if (!reply.ok) {
            val json = runCatching { JSONObject(reply.body) }.getOrNull()
            throw ParallelFailure(json?.optString("code").orEmpty(), json?.optString("error")?.takeIf(String::isNotBlank)
                ?: "对读记录请求失败（HTTP ${reply.code}）")
        }
        val data = reply.parsed()
        val positions = data.getJSONObject("positions")
        return ParallelPair(data.getLong("revision"), data.getString("left_key"), data.opt("right_key") as? String,
            data.getString("active"), positions.keys().asSequence().associateWith { ParallelCursor.parse(positions.getJSONObject(it)) })
    }
    suspend fun session() = pair(gateway.httpText(port, path))
    suspend fun change(version: Long, leftKey: String? = null, rightKey: String? = null, active: String? = null,
                       position: Pair<String, ParallelCursor>? = null): ParallelPair {
        val body = JSONObject().put("revision", version)
        if (leftKey != null) body.put("left_key", leftKey)
        if (rightKey != null) body.put("right_key", rightKey)
        if (active != null) body.put("active", active)
        if (position != null) body.put("positions", JSONObject().put(position.first, position.second.json()))
        return pair(gateway.httpPost(port, path, body.toString()))
    }

    suspend fun books(forKey: String): List<ParallelBook> = withContext(Dispatchers.IO) {
        val all = gateway.httpText(port, "/api/books").parsed().getJSONArray("books")
        val labels = mutableMapOf<String, String>()
        try {
            val editions = gateway.httpText(port, "/api/edition-links?kind=novel&key=" + Uri.encode(forKey)).parsed().getJSONArray("editions")
            for (i in 0 until editions.length()) {
                val row = editions.getJSONObject(i)
                labels[row.getString("key")] = row.optString("label")
            }
        } catch (e: CancellationException) { throw e } catch (_: Exception) { /* Edition labels are optional. */ }
        buildList {
            for (i in 0 until all.length()) {
                val row = all.getJSONObject(i)
                val key = row.getString("key")
                if (row.optInt("done") < 1) continue
                val caption = listOf(labels[key].orEmpty(), row.optString("author"),
                    row.optString("original_format").ifBlank { row.optString("source_name").ifBlank { row.optString("source_uid") } })
                    .filter { it.isNotBlank() && it != "null" }.joinToString(" · ")
                add(ParallelBook(key, row.getString("name"), caption, key in labels))
            }
        }.sortedByDescending { it.linked }
    }

    suspend fun catalog(key: String) = withContext(Dispatchers.IO) {
        val reply = gateway.httpText(port, bookPath(key))
        val d = if (reply.ok) EngineData.bookDetail(reply.body) else null
        checkNotNull(d) { "无法读取这部作品的目录（HTTP ${reply.code}）。" }
        d.name to d.chapters.localNovelRows().filter { it.url.isNotBlank() }
    }
    suspend fun body(key: String, rows: List<ChapterItem>, saved: ParallelCursor?, chosen: ChapterItem?): ParallelText = withContext(Dispatchers.IO) {
        var pct = 0
        val row = when {
            chosen != null -> rows.singleOrNull { it.url == chosen.url }
            saved != null -> rows.singleOrNull { it.url == saved.url }
            else -> {
                val reply = gateway.httpText(port, bookPath(key, "/progress"))
                val normal = if (reply.ok) EngineData.readProgress(reply.body) else null
                checkNotNull(normal) { "普通续读位置暂不可读，可重试或选章。" }
                pct = normal.pct.coerceIn(0, 100)
                rows.localResume(normal)
            }
        }
        checkNotNull(row) { "原章节缺正文或身份不唯一，请重新选章。" }
        val reply = gateway.httpText(port, bookPath(key, "/chapter/${row.index}?chapter_url=" + Uri.encode(row.url)))
        val ch = if (reply.ok) EngineData.chapter(reply.body) else null
        check(ch != null && ch.downloaded && ch.url == row.url && ch.revision.isNotBlank() && ch.paragraphs.isNotEmpty()) {
            "章节已变化或本地正文不可用，请重新选章。"
        }
        val units = (pct.toLong() * ch.paragraphs.size).coerceAtMost(ch.paragraphs.size * 100L - 1)
        val at = if (saved != null && chosen == null) {
            check(ch.revision == saved.revision && saved.paragraph in -1 until ch.paragraphs.size) { "原文已变化，请重新选章。" }
            saved.copy(index = ch.index)
        } else ParallelCursor(ch.url, ch.index, ch.revision, if (pct == 0) -1 else (units / 100).toInt(), (units % 100).toInt() * 10)
        ParallelText(ch, at)
    }
}
