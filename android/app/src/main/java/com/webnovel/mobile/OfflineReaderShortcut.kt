package com.webnovel.mobile

import android.util.JsonReader
import android.util.JsonToken
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.IOException

private data class DiskCursor(val key: String, val record: JSONObject, val ts: Double)

// _history.json can contain the entire read set of every comic. Skip those arrays while
// comparing the latest positions. No local catalog or image needs opening until one work wins.
private fun newestCursor(file: File): DiskCursor? {
    if (!file.exists()) return null
    var newest: DiskCursor? = null
    JsonReader(OfflineStore.openNovelUtf8(file)).use { reader ->
        reader.beginObject()
        while (reader.hasNext()) {
            val key = reader.nextName()
            if (reader.peek() != JsonToken.BEGIN_OBJECT) {
                reader.skipValue()
                continue
            }
            reader.beginObject()
            val record = JSONObject()
            while (reader.hasNext()) {
                when (val name = reader.nextName()) {
                    "ts", "transport_source", "chapter_url", "idx", "index", "pct", "name", "chapter_id", "chapter_label", "pos" ->
                        when (reader.peek()) {
                            JsonToken.STRING, JsonToken.NUMBER -> record.put(name, reader.nextString())
                            else -> reader.skipValue()
                        }
                    else -> reader.skipValue()
                }
            }
            reader.endObject()
            val ts = record.optDouble("ts", 0.0)
            if (ts.isFinite() && (ts > 0 || record.has("idx") || record.has("index")) &&
                (ts > (newest?.ts ?: Double.NEGATIVE_INFINITY))) newest = DiskCursor(key, record, ts)
        }
        reader.endObject()
        check(reader.peek() == JsonToken.END_DOCUMENT)
    }
    return newest
}

private fun validSegment(value: String) = value.isNotBlank() && value != "." && value != ".." &&
    '/' !in value && '\\' !in value && '\u0000' !in value

private val unavailableOffline = ShortcutResult.Unavailable("本机无法确认上次阅读的章节或页图，可返回离线书架选择。")

internal data class MangaShortcutPosition(val id: String, val label: String, val page: Int)

internal suspend fun resolveRecentShortcut(root: File, get: (suspend (String) -> HttpText)? = null): ShortcutResult =
    withContext(Dispatchers.IO) {
        val (book, comic) = try {
            newestCursor(File(root, "book_progress.json")) to newestCursor(File(root, "manga/_history.json"))
        } catch (_: IOException) {
            return@withContext ShortcutResult.Unavailable("本地阅读记录无法读取，可返回书架选择。")
        } catch (_: IllegalStateException) {
            return@withContext ShortcutResult.Unavailable("本地阅读记录格式异常，可返回书架选择。")
        }
        if (book != null && (comic == null || book.ts >= comic.ts)) {
            if (!validSegment(book.key)) return@withContext unavailableOffline
            return@withContext if (get == null) offlineNovel(root, book)
                else recentNovel(root, book.key, book.record, get)
        }
        if (comic == null) return@withContext ShortcutResult.Unavailable("还没有阅读记录")
        val storedSource = comic.key.substringBefore(':')
        val comicId = comic.key.substringAfter(':', "")
        if (!validSegment(storedSource) || !validSegment(comicId)) return@withContext unavailableOffline
        val source = comic.record.optString("transport_source").takeIf {
            sameMangaIdentitySource(it, storedSource)
        } ?: storedSource
        val pos = comic.record.optString("pos")
        val label = comic.record.optString("chapter_label").ifBlank { pos.replace(Regex("""\s*P\d+\s*$"""), "").trim() }
        val position = MangaShortcutPosition(comic.record.optString("chapter_id"), label, EngineData.pageFromPos(pos))
        if (get == null) offlineManga(root, source, comicId, position)
        else recentManga(source, comicId, position, get)
    }

private fun offlineNovel(root: File, cursor: DiskCursor): ShortcutResult {
    val dir = File(root, "books/${cursor.key}")
    val chapters = OfflineStore.readJson(File(dir, "_state.json"))?.optJSONArray("chapters")
        ?: return unavailableOffline
    val catalog = OfflineStore.OfflineNovelCatalog(dir, chapters)
    val record = cursor.record
    val url = record.optString("chapter_url")
    val row = if (url.isNotBlank()) catalog.downloaded.values.singleOrNull { it.url == url } else {
        // Compare against the winning work's entire TOC; an uncached namesake is still a collision.
        val title = record.optString("name").trim().take(100)
        if (title.isEmpty()) return unavailableOffline
        val titles = (0 until chapters.length()).map { chapters.optJSONObject(it)?.optString("name")?.trim()?.take(100) }
        val wanted = if (title in titles) title else
            Regex("""(第[0-9]+章)\s+.+""").matchEntire(title)?.groupValues?.get(1) ?: return unavailableOffline
        val index = titles.indices.singleOrNull { titles[it] == wanted } ?: return unavailableOffline
        catalog.downloaded[index + 1]
    } ?: return unavailableOffline
    return ShortcutResult.Open(Dest.OfflineNovel(cursor.key, row.index, row, record.optInt("pct").coerceIn(0, 100)))
}

private fun offlineManga(root: File, source: String, comic: String, cursor: MangaShortcutPosition): ShortcutResult {
    // Old JM progress keys could contain a prefix while the media directory used the bare number.
    val diskId = if (source == "jm") {
        listOf("downloads", "_cache").flatMap { dir ->
            File(root, "manga/$dir/$source").list().orEmpty().filter { id ->
                OfflineStore.matchesMangaHistoryKey("$source:$comic", source, id)
            }
        }.distinct().singleOrNull() ?: return unavailableOffline
    } else comic
    OfflineStore.invalidateMangaIndex(root, source, diskId)
    val catalog = OfflineStore.mangaFileCatalog(root, source, diskId)
    val matched = catalog.resolveReadId(cursor.id, if (cursor.id.isBlank()) cursor.label else "") ?: return unavailableOffline
    val page = cursor.page
    val pages = catalog.chapters.singleOrNull { it.first == matched }?.second ?: return unavailableOffline
    if (page !in 1..pages.size) return unavailableOffline
    return ShortcutResult.Open(Dest.OfflineManga(source, diskId, matched, page))
}
