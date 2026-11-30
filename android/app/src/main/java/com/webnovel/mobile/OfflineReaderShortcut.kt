package com.webnovel.mobile

import android.util.JsonReader
import android.util.JsonToken
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.IOException

internal data class DiskCursor(val key: String, val record: JSONObject, val ts: Double, val manga: Boolean)

// _history.json can contain the entire read set of every comic. Skip those arrays while
// comparing the latest positions. No local catalog or image needs opening until one work wins.
private fun newestCursor(file: File, manga: Boolean): DiskCursor? {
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
                    "title", "ts", "transport_source", "chapter_url", "idx", "index", "pct", "name", "chapter_id", "chapter_label", "pos" ->
                        when (reader.peek()) {
                            JsonToken.NUMBER -> {
                                val value = reader.nextString()
                                val ordinal = if (!manga && (name == "idx" || name == "index")) value.toLongOrNull() else null
                                record.put(name, ordinal ?: value)
                            }
                            JsonToken.STRING -> record.put(name, reader.nextString())
                            else -> {
                                reader.skipValue()
                                // An explicitly invalid idx still takes precedence over the older index field.
                                if (!manga && (name == "idx" || name == "index")) record.put(name, JSONObject.NULL)
                            }
                        }
                    else -> reader.skipValue()
                }
            }
            reader.endObject()
            val ts = record.optDouble("ts", 0.0)
            if (ts.isFinite() && (ts > 0 || record.has("idx") || record.has("index")) &&
                (ts > (newest?.ts ?: Double.NEGATIVE_INFINITY))) newest = DiskCursor(key, record, ts, manga)
        }
        reader.endObject()
        check(reader.peek() == JsonToken.END_DOCUMENT)
    }
    return newest
}

internal fun validReadingSegment(value: String) = value.isNotBlank() && value != "." && value != ".." &&
    '/' !in value && '\\' !in value && '\u0000' !in value

private val unavailableOffline = ShortcutResult.Unavailable("本机无法确认上次阅读的章节或页图，可返回离线书架选择。")

internal data class MangaShortcutPosition(val id: String, val label: String, val page: Int) {
    companion object {
        private val lastPage = Regex("""(?:^|\s)P(\d+)\s*$""")

        fun from(record: JSONObject): MangaShortcutPosition {
            val pos = record.optString("pos")
            val suffix = lastPage.find(pos)
            val page = suffix?.groupValues?.get(1)?.toIntOrNull()?.coerceAtLeast(1) ?: EngineData.pageFromPos(pos)
            val label = record.optString("chapter_label").ifBlank {
                if (suffix == null) pos.trim() else pos.take(suffix.range.first).trim()
            }
            return MangaShortcutPosition(record.optString("chapter_id"), label, page)
        }
    }
}

internal fun latestReadingCursor(root: File): DiskCursor? {
    val novel = newestCursor(File(root, "book_progress.json"), false)
    val comic = newestCursor(File(root, "manga/_history.json"), true)
    if (novel == null || (comic != null && comic.ts > novel.ts)) return comic
    return bindNovelShortcutOrdinal(root, novel)
}

/** Freeze the original chapter URL before the widget snapshots its URL/name-only anchor. */
internal fun bindNovelShortcutOrdinal(root: File, cursor: DiskCursor): DiskCursor {
    if (!OfflineStore.isBareNovelOrdinal(cursor.record) || !validReadingSegment(cursor.key)) return cursor
    val state = OfflineStore.readJson(File(root, "books/${cursor.key}/_state.json"))
    val record = OfflineStore.bindOriginalTxtOrdinal(cursor.record, state?.optJSONObject("local_import"))
    return if (record == null || record === cursor.record) cursor else cursor.copy(record = record)
}

internal suspend fun resolveRecentShortcut(root: File, get: (suspend (String) -> HttpText)? = null): ShortcutResult =
    withContext(Dispatchers.IO) {
        val cursor = try {
            latestReadingCursor(root)
        } catch (_: IOException) {
            return@withContext ShortcutResult.Unavailable("本地阅读记录无法读取，可返回书架选择。")
        } catch (_: IllegalStateException) {
            return@withContext ShortcutResult.Unavailable("本地阅读记录格式异常，可返回书架选择。")
        } ?: return@withContext ShortcutResult.Unavailable("还没有阅读记录")
        resolveReadingCursor(root, cursor, get)
    }

/** A widget tap keeps the position published to the host, even after a later progress write. */
internal suspend fun resolveReadingCursor(root: File, cursor: DiskCursor, get: (suspend (String) -> HttpText)?,
                                         frozen: Boolean = false): ShortcutResult {
    if (!cursor.manga) {
        if (!validReadingSegment(cursor.key)) return unavailableOffline
        if (get != null && !frozen) return recentNovel(root, cursor.key, cursor.record, get)
        val result = offlineNovel(root, cursor)
        val dest = (result as? ShortcutResult.Open)?.dest as? Dest.OfflineNovel
        val url = dest?.row?.url
        if (get != null && dest != null && !url.isNullOrBlank()) {
            return ShortcutResult.Open(Dest.Novel(dest.key, dest.index, dest.pct, url))
        }
        return result
    }
    val storedSource = cursor.key.substringBefore(':')
    val comicId = cursor.key.substringAfter(':', "")
    if (!validReadingSegment(storedSource) || !validReadingSegment(comicId)) return unavailableOffline
    val source = cursor.record.optString("transport_source").takeIf {
        sameMangaIdentitySource(it, storedSource)
    } ?: storedSource
    val position = MangaShortcutPosition.from(cursor.record)
    return if (get == null) offlineManga(root, source, comicId, position)
        else recentManga(source, comicId, position, get)
}

private fun offlineNovel(root: File, cursor: DiskCursor): ShortcutResult {
    val catalog = OfflineStore.novelCatalogFrom(root, cursor.key)
    val record = cursor.record
    val resume = catalog.resume(record)
    if (!resume.byIdentity) return unavailableOffline
    val row = catalog.downloaded[resume.index] ?: return unavailableOffline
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
