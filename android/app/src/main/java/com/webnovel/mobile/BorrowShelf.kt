package com.webnovel.mobile

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import org.json.JSONArray
import java.io.File

/** Empty source identifies a novel. A comic needs both its source and its id. */
internal data class BorrowBook(val key: String, val source: String, val title: String, val byline: String) {
    val novel get() = source.isEmpty()
}

internal object BorrowShelf {
    private const val SELECTION = "selection"
    private fun prefs(ctx: Context) = ctx.getSharedPreferences("temporary_borrow_shelf", Context.MODE_PRIVATE)
    var active by mutableStateOf(false)
        private set

    fun isActive(ctx: Context) = prefs(ctx).contains(SELECTION)
    fun attach(ctx: Context) { active = isActive(ctx) }

    fun choices(ctx: Context): List<BorrowBook> =
        (OfflineStore.novels(ctx).filter { it.downloadedCount > 0 }.map {
            BorrowBook(it.key, "", it.name, it.author)
        } + OfflineStore.manga(ctx).map {
            BorrowBook(it.comicId, it.source, it.title, it.source)
        }).filter { validReadingSegment(it.key) && (it.novel || validReadingSegment(it.source)) }
            .sortedBy { it.title }

    fun begin(ctx: Context, selected: List<BorrowBook>): Boolean {
        if (isActive(ctx) || selected.isEmpty()) return false
        val rows = JSONArray()
        selected.distinct().forEach { rows.put(JSONArray().put(it.key).put(it.source).put(it.title).put(it.byline)) }
        if (!prefs(ctx).edit().putString(SELECTION, rows.toString()).commit()) return false
        active = true
        return true
    }

    fun end(ctx: Context): Boolean {
        if (!prefs(ctx).edit().remove(SELECTION).commit()) return false
        active = false
        return true
    }

    // The presence of the preference gates all owner windows, even when its contents are unreadable.
    fun selection(ctx: Context): List<BorrowBook> = runCatching {
        val rows = JSONArray(prefs(ctx).getString(SELECTION, null) ?: return emptyList())
        (0 until rows.length()).map { i ->
            val row = rows.getJSONArray(i)
            BorrowBook(row.getString(0), row.getString(1), row.getString(2), row.getString(3))
        }.filter { validReadingSegment(it.key) && (it.novel || validReadingSegment(it.source)) }
    }.getOrDefault(emptyList())

    data class Chapter(val label: String, val row: OfflineStore.OfflineNovelRow? = null, val pages: List<File> = emptyList())

    fun chapters(ctx: Context, book: BorrowBook): List<Chapter> {
        if (book !in selection(ctx)) return emptyList()
        val root = OfflineStore.runtimeDir(ctx)
        if (book.novel) return OfflineStore.novelCatalogFrom(root, book.key).downloaded.values.map { Chapter(it.title, it) }
        val catalog = OfflineStore.mangaFileCatalog(root, book.source, book.key)
        val names = catalog.readingChapters.associate { it.id to it.name }
        return catalog.chapters.map { (id, pages) -> Chapter(names[id].orEmpty().ifBlank { id }, pages = pages) }
    }

    fun text(ctx: Context, book: BorrowBook, row: OfflineStore.OfflineNovelRow): ChapterContent? {
        if (!book.novel || book !in selection(ctx)) return null
        return OfflineStore.novelCatalogFrom(OfflineStore.runtimeDir(ctx), book.key).read(row)?.chapter
    }

    fun asset(ctx: Context, book: BorrowBook, name: String): File? {
        if (!book.novel || book !in selection(ctx) || !Regex("[0-9a-f]{64}\\.(jpg|png|gif|webp)").matches(name)) return null
        val root = File(OfflineStore.runtimeDir(ctx).canonicalFile, "books/${book.key}/assets")
        val file = File(root, name)
        return file.takeIf { it.isFile && it.canonicalFile == it }
    }

    fun cover(ctx: Context, book: BorrowBook): File? {
        if (book !in selection(ctx)) return null
        if (!book.novel) return chapters(ctx, book).firstOrNull()?.pages?.firstOrNull()
        val state = OfflineStore.readJson(File(OfflineStore.runtimeDir(ctx), "books/${book.key}/_state.json"))
        return asset(ctx, book, state?.optJSONObject("book")?.optString("epub_cover").orEmpty())
    }
}
