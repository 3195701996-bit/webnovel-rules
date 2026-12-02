package com.webnovel.mobile

import android.content.Context
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.unit.dp
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

internal fun Dest.pageBook(): ActivityBook? = when (this) {
    is Dest.Novel -> ActivityBook("novel", key)
    is Dest.OfflineNovel -> ActivityBook("novel", key)
    is Dest.Manga -> ActivityBook("manga", comicId, source)
    is Dest.OfflineManga -> ActivityBook("manga", comicId, source)
    else -> null
}

private val Dest.pageVisit get() = when (this) {
    is Dest.Novel -> sessionId
    is Dest.Manga -> sessionId
    is Dest.OfflineNovel -> sessionId
    is Dest.OfflineManga -> sessionId
    else -> null
}

internal data class PageScroll(val url: String, val revision: String, val paragraph: Int, val offset: Int) {
    fun json() = JSONArray(listOf(url, revision, paragraph, offset))
}

internal data class ReadingPage(val dest: Dest, val title: String, val position: String, val scroll: PageScroll? = null) {
    val book = requireNotNull(dest.pageBook())
}

/** Only ordinary reader routes enter this store. Dialog state and content stay in the reader. */
internal class ReadingPages(context: Context) {
    private val prefs = context.getSharedPreferences("reading_pages", Context.MODE_PRIVATE)
    val pages = mutableStateListOf<ReadingPage>()
    private var selected: ActivityBook? = null
    val active get() = pages.find { it.book == selected }
    private var titleHint: Pair<ActivityBook, String>? = null

    init {
        val saved = runCatching { JSONObject(prefs.getString("pages", "{}") ?: "{}") }.getOrNull()
        val rows = saved?.optJSONArray("items") ?: JSONArray()
        for (i in 0 until rows.length()) {
            val row = rows.optJSONObject(i) ?: continue
            val dest = runCatching { decodeDest(row.getString("reader")) }.getOrNull() ?: continue
            val book = dest.pageBook() ?: continue
            if (pages.any { it.book == book }) continue
            val scroll = row.optJSONArray("scroll")?.let {
                runCatching { PageScroll(it.getString(0), it.getString(1), it.getInt(2), it.getInt(3)) }.getOrNull()
            }
            pages.add(ReadingPage(dest, row.optString("title", book.key), row.optString("position"), scroll))
            if (row.optBoolean("active")) selected = book
        }
    }

    fun resume(dest: Dest): ReadingPage? = pages.firstOrNull {
        it.book == dest.pageBook() && it.dest.pageVisit == dest.pageVisit
    }

    fun launchPage(context: Context): Dest? {
        val page = active ?: return null
        val local = when (val dest = page.dest) {
            is Dest.Novel -> dest.localCatalog
            is Dest.Manga -> dest.localCatalog
            else -> true
        }
        if (!local) return page.dest
        val root = OfflineStore.runtimeDir(context)
        val book = page.book
        val present = if (book.kind == "novel") File(root, "books/${book.key}/_state.json").isFile
        else OfflineStore.mangaSourceAliases(book.source).any { source ->
            File(root, "manga/downloads/$source/${book.key}").isDirectory ||
                File(MangaCacheLocation.rootFor(root), "$source/${book.key}").isDirectory
        }
        return page.dest.takeIf { present }
    }

    fun title(book: ActivityBook, value: String) { if (value.isNotBlank()) titleHint = book to value }

    fun enter(dest: Dest?) {
        val book = dest?.pageBook()
        if (book == null) {
            if (selected != null) { selected = null; save() }
            return
        }
        val old = pages.find { it.book == book }
        selected = book
        val name = titleHint?.takeIf { it.first == book }?.second ?: old?.title ?: book.key
        // Restore the saved address for a selected tab. An explicit catalog launch takes its own address.
        put(if (old != null && old.dest.pageVisit == dest.pageVisit) old.copy(title = name) else ReadingPage(dest, name, ""))
    }

    fun position(dest: Dest, title: String, label: String) {
        val old = active ?: return
        if (dest.pageBook() != old.book) return
        val updated = old.copy(dest = dest, title = title.ifBlank {
            titleHint?.takeIf { it.first == old.book }?.second ?: old.title
        }, position = label)
        if (old != updated) put(updated)
    }

    fun scroll(book: ActivityBook, point: PageScroll) {
        val old = active ?: return
        if (old.book == book && old.scroll != point) put(old.copy(scroll = point))
    }

    private fun put(page: ReadingPage) {
        val index = pages.indexOfFirst { it.book == page.book }
        if (index < 0) pages.add(page) else pages[index] = page
        save()
    }

    fun close(book: ActivityBook) {
        pages.removeAll { it.book == book }
        if (selected == book) selected = null
        save()
    }

    private fun save() {
        val rows = JSONArray()
        for (page in pages) rows.put(JSONObject().put("reader", encodeDest(page.dest))
            .put("title", page.title).put("position", page.position).put("scroll", page.scroll?.json()).put("active", page.book == selected))
        prefs.edit().putString("pages", JSONObject().put("items", rows).toString()).apply()
    }
}

internal class PageControls(val store: ReadingPages, val route: Dest, saved: ReadingPage?, val open: () -> Unit) {
    val restoring = saved != null
    var resume = saved?.scroll
}
internal val LocalPageControls = staticCompositionLocalOf<PageControls?> { null }

@Composable
internal fun ReaderPagesEntry(beforeOpen: () -> Unit = {}) {
    val controls = LocalPageControls.current ?: return
    if (controls.route.pageBook() != null && !LocalPrivateReading.current) {
        TextButton(onClick = { beforeOpen(); controls.open() }, modifier = Modifier.testTag("reader_pages")) { Text("阅读页") }
    }
}

@Composable
internal fun ReadingPageTitle(book: ActivityBook, title: String) {
    val controls = LocalPageControls.current ?: return
    SideEffect { controls.store.title(book, title) }
}

@Composable
internal fun ReportNovelPage(key: String, index: Int, url: String, pct: Int, chapter: String, title: String = "") {
    val controls = LocalPageControls.current ?: return
    if (LocalPrivateReading.current || url.isBlank()) return
    val dest = when (val entry = controls.route) {
        is Dest.Novel -> entry.takeIf { it.key == key }?.copy(index = index, url = url, pct = pct)
        is Dest.OfflineNovel -> entry.takeIf { it.key == key }?.copy(index = index,
            row = OfflineStore.OfflineNovelRow(index, url, chapter), pct = pct)
        else -> null
    } ?: return
    SideEffect { controls.store.position(dest, title, "$chapter · $pct%") }
}

@Composable
internal fun ReportMangaPage(source: String, comic: String, index: Int, chapter: String, label: String,
                             originalPage: Int, title: String = "") {
    val controls = LocalPageControls.current ?: return
    if (LocalPrivateReading.current || chapter.isBlank() || originalPage < 1) return
    val dest = when (val entry = controls.route) {
        is Dest.Manga -> entry.takeIf { it.source == source && it.comicId == comic }?.copy(index = index,
            startChapterId = chapter, startLabel = label, requireChapterId = true, trusted = true, note = "", page = originalPage)
        is Dest.OfflineManga -> entry.takeIf { it.source == source && it.comicId == comic }
            ?.copy(chapterId = chapter, page = originalPage)
        else -> null
    } ?: return
    SideEffect { controls.store.position(dest, title, "${label.ifBlank { chapter }} · 原第 $originalPage 页") }
}

@Composable
internal fun ReadingPagesDialog(store: ReadingPages, selected: ActivityBook?, switch: (ReadingPage) -> Unit,
                                close: (ReadingPage) -> Unit, shelf: () -> Unit, dismiss: () -> Unit) {
    AlertDialog(onDismissRequest = dismiss, title = { Text("阅读页") }, text = {
        if (store.pages.isEmpty()) Text("从书架打开小说或漫画后，可在这里切换阅读页。")
        else LazyColumn(Modifier.fillMaxWidth().heightIn(max = 480.dp).testTag("reading_pages_list")) {
            items(store.pages, key = { encodePageBook(it.book) }) { page ->
                val identity = if (page.book.kind == "novel") "小说 · ${page.book.key}" else "漫画 · ${page.book.source} / ${page.book.key}"
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { switch(page) }, modifier = Modifier.weight(1f).semantics {
                        this.selected = page.book == selected
                    }) {
                        Column(Modifier.fillMaxWidth()) {
                            if (page.book == selected) Text("当前阅读", style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.primary)
                            Text(page.title)
                            Text(identity,
                                style = MaterialTheme.typography.labelSmall)
                            if (page.position.isNotBlank()) Text(page.position, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                    TextButton(onClick = { close(page) }, modifier = Modifier.semantics {
                        contentDescription = "关闭阅读页 ${page.title}，$identity"
                    }) { Text("关闭") }
                }
            }
        }
    }, confirmButton = { TextButton(onClick = shelf) { Text("去书架选书") } },
        dismissButton = { TextButton(onClick = dismiss) { Text("返回") } })
}

private fun encodePageBook(book: ActivityBook) = JSONArray(listOf(book.kind, book.source, book.key)).toString()

/** Store the idle top paragraph and clipped pixels. An edited chapter uses the reader's normal fallback. */
@Composable
internal fun rememberPageList(key: String, chapter: ChapterContent, firstParagraph: Int, start: Int,
                              canRestore: Boolean, visible: Boolean): androidx.compose.foundation.lazy.LazyListState {
    val controls = LocalPageControls.current
    val book = ActivityBook("novel", key)
    val owned = controls?.takeIf { it.route.pageBook() == book && !LocalPrivateReading.current }
    val point = remember(key, chapter.url, chapter.revision) {
        owned?.resume?.takeIf { canRestore && it.url == chapter.url && it.revision == chapter.revision &&
            it.paragraph in -firstParagraph until chapter.paragraphs.size && it.offset >= 0 }
    }
    val list = rememberLazyListState(point?.let { it.paragraph + firstParagraph } ?: start, point?.offset ?: 0)
    LaunchedEffect(owned, list, chapter, visible) {
        if (owned == null || !visible || chapter.revision.isBlank()) return@LaunchedEffect
        owned.resume = null
        snapshotFlow {
            if (list.isScrollInProgress || list.layoutInfo.visibleItemsInfo.isEmpty()) null
            else PageScroll(chapter.url, chapter.revision, list.firstVisibleItemIndex - firstParagraph,
                list.firstVisibleItemScrollOffset)
        }.collect { if (it != null) owned.store.scroll(book, it) }
    }
    return list
}
