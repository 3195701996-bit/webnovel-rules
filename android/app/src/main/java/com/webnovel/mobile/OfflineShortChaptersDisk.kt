package com.webnovel.mobile

import android.content.Context
import android.os.Build
import android.system.ErrnoException
import android.system.Os
import android.system.OsConstants
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.File
import java.io.IOException
import java.nio.charset.CharacterCodingException

internal object ShortChapterDisk {
    private val index = OfflineShortChaptersIndex()

    suspend fun page(ctx: Context, minutes: Int, pace: NovelReadingPace, page: Int, limit: Int) =
        withContext(Dispatchers.IO) {
            index.page(OfflineStore.runtimeDir(ctx), minutes, pace, page, limit)
        }

    suspend fun read(
        ctx: Context, bookKey: String, chapterId: String, minutes: Int, pace: NovelReadingPace,
    ): ChapterContent? = withContext(Dispatchers.IO) {
        index.read(OfflineStore.runtimeDir(ctx), bookKey, chapterId, minutes, pace)
    }
}

// The engine replaces cache files atomically. An inode change matters even when size and mtime agree.
internal data class OfflineChapterStamp(
    val device: Long, val inode: Long, val bytes: Long, val modifiedNs: Long, val changedNs: Long,
    val wholeSecondChangeTime: Boolean = false,
)

internal fun localStamp(file: File): OfflineChapterStamp? {
    val stat = try { Os.lstat(file.path) } catch (_: ErrnoException) { return null }
    if (!OsConstants.S_ISREG(stat.st_mode) || stat.st_size == 0L) return null
    val modified = if (Build.VERSION.SDK_INT >= 27) stat.st_mtim.tv_sec * 1_000_000_000 + stat.st_mtim.tv_nsec
                   else file.lastModified() * 1_000_000
    val changed = if (Build.VERSION.SDK_INT >= 27) stat.st_ctim.tv_sec * 1_000_000_000 + stat.st_ctim.tv_nsec
                  else stat.st_ctime * 1_000_000_000
    return OfflineChapterStamp(stat.st_dev, stat.st_ino, stat.st_size, modified, changed, Build.VERSION.SDK_INT < 27)
}

private data class ChapterRow(val index: Int, val url: String, val entry: JSONObject) {
    val title = (entry.opt("name") as? String).orEmpty().trim().ifBlank { "第${index}章" }
}

private class DiskCatalog(
    val stateFile: File, val version: OfflineChapterStamp, val state: JSONObject, chapters: JSONArray,
) {
    val total = chapters.length()
    // Duplicate URLs and different URLs producing the same filename are equally ambiguous.
    val uniqueRows = buildMap<String, ChapterRow?> {
        for (i in 0 until total) {
            val entry = chapters.optJSONObject(i) ?: continue
            val url = entry.opt("url") as? String ?: continue
            if (url.isBlank()) continue
            val key = OfflineStore.cacheKeyOf(url)
            put(key, if (containsKey(key)) null else ChapterRow(i + 1, url, entry))
        }
    }
}

private fun validBookKey(key: String) = key.isNotBlank() && !key.startsWith('.') && ".." !in key &&
    '/' !in key && '\\' !in key && '\u0000' !in key && key.codePointCount(0, key.length) <= 128

// Match Python string ordering for supplementary Han characters as well as BMP titles.
private val codePointOrder = Comparator<String> { left, right ->
    var i = 0
    while (i < left.length && i < right.length) {
        val a = left.codePointAt(i)
        val b = right.codePointAt(i)
        if (a != b) return@Comparator a.compareTo(b)
        i += Character.charCount(a)
    }
    left.length.compareTo(right.length)
}
private val shortChapterOrder = compareBy<ShortChapterItem> { it.seconds }
    .thenBy(codePointOrder) { it.bookTitle }.thenBy(codePointOrder) { it.bookKey }.thenBy { it.chapterIndex }

internal class OfflineShortChaptersIndex(
    private val stamp: (File) -> OfflineChapterStamp? = ::localStamp,
    private val reader: (File) -> BufferedReader = OfflineStore::openNovelUtf8,
) {
    private data class Measurement(
        val fileVersion: OfflineChapterStamp, val title: String, val markers: Set<String>,
        val units: NovelReadingUnits?,
    )

    // Retain counts only for the files seen on the latest scan. Rates and pagination reuse them.
    private val counts = HashMap<File, Measurement>()
    private val scanLock = Mutex()

    private fun catalog(dir: File): DiskCatalog? {
        // A reader destination can outlive the book or be restored from a saved navigation stack.
        if (!dir.isDirectory) return null
        val parent = dir.parentFile ?: return null
        try {
            if (dir.canonicalFile != File(parent.canonicalFile, dir.name)) return null
        } catch (_: IOException) {
            return null
        }
        val file = File(dir, "_state.json")
        val version = stamp(file) ?: return null
        val state = OfflineStore.readJson(file) ?: return null
        return DiskCatalog(file, version, state, state.optJSONArray("chapters") ?: return null)
    }

    private fun measure(file: File, row: ChapterRow): NovelReadingUnits? {
        val version = stamp(file) ?: run {
            counts.remove(file)
            return null
        }
        val markers = OfflineStore.novelImageMarkers(row.entry)
        val known = counts[file]
        // API 24–26 only exposes whole-second ctime. Two writes in the current second can tie.
        val cacheable = !version.wholeSecondChangeTime ||
            version.changedNs / 1_000_000_000 < System.currentTimeMillis() / 1000
        if (cacheable && known != null && known.fileVersion == version && known.title == row.title && known.markers == markers) {
            return known.units
        }
        val units = try {
            reader(file).use { NovelReadingTime.units(it.lineSequence(), row.title, markers) }
        } catch (_: CharacterCodingException) {
            null // A malformed file can be remembered until it is repaired.
        } catch (_: IOException) {
            return null
        }
        if (stamp(file) != version) return null
        if (cacheable) counts[file] = Measurement(version, row.title, markers, units)
        return units
    }

    suspend fun page(root: File, minutes: Int, pace: NovelReadingPace, page: Int, limit: Int): ShortChapterPage =
        scanLock.withLock {
            require(minutes in 1..1440 && limit in 1..100)
            val items = ArrayList<ShortChapterItem>()
            val live = HashSet<File>()
            for (dir in File(root, "books").listFiles().orEmpty()) {
                currentCoroutineContext().ensureActive()
                if (!validBookKey(dir.name)) continue
                val book = catalog(dir) ?: continue
                val title = OfflineStore.novelDisplayInfo(dir, book.state).optString("name").ifBlank { dir.name }
                val matches = ArrayList<ShortChapterItem>()
                for (filename in dir.list().orEmpty()) {
                    currentCoroutineContext().ensureActive()
                    if (!filename.endsWith(".cache")) continue
                    val row = book.uniqueRows[filename.removeSuffix(".cache")] ?: continue
                    val file = File(dir, filename)
                    live.add(file)
                    val seconds = measure(file, row)?.estimatedSeconds(pace) ?: continue
                    if (seconds in 1..minutes * 60L) {
                        matches.add(ShortChapterItem(dir.name, title, row.index, row.title, row.url, seconds.toInt()))
                    }
                }
                if (stamp(book.stateFile) == book.version) items.addAll(matches)
            }
            counts.keys.retainAll(live)
            items.sortWith(shortChapterOrder)
            val lastPage = 1 + (items.size - 1).coerceAtLeast(0) / limit
            val current = page.coerceIn(1, lastPage)
            val offset = (current - 1) * limit
            ShortChapterPage(items.subList(offset, offset + minOf(limit, items.size - offset)).toList(),
                items.size, current, limit)
        }

    fun read(root: File, bookKey: String, chapterId: String, minutes: Int, pace: NovelReadingPace): ChapterContent? {
        if (minutes !in 1..1440 || !validBookKey(bookKey) || chapterId.isBlank()) return null
        val dir = File(File(root, "books"), bookKey)
        val book = catalog(dir) ?: return null
        val key = OfflineStore.cacheKeyOf(chapterId)
        val row = book.uniqueRows[key]?.takeIf { it.url == chapterId } ?: return null
        val file = File(dir, key + ".cache")
        val version = stamp(file) ?: return null
        val raw = try { reader(file).use { it.readText() } } catch (_: IOException) { return null }
        val paragraphs = NovelReadingTime.bodyParagraphs(raw, row.title)
        val markers = OfflineStore.novelImageMarkers(row.entry)
        val units = NovelReadingTime.units(paragraphs, markers)
        if (units.estimatedSeconds(pace) !in 1..minutes * 60L) return null
        if (stamp(file) != version || stamp(book.stateFile) != book.version) return null
        val images = novelIllustrations(row.entry.optJSONObject("images"))
        val body = paragraphs.filter { it !in markers || it in images }.joinToString("\n")
        return ChapterContent(row.index, row.title, true, body, (row.index - 1).takeIf { it >= 1 },
            (row.index + 1).takeIf { it <= book.total }, book.total,
            images = images, url = row.url, skipTitle = false)
    }
}
