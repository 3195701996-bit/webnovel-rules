package com.webnovel.mobile

import org.json.JSONArray
import org.json.JSONObject
import java.io.File

internal data class TimelineChapter(val id: String, val title: String, val ordinal: Int, val units: Int = 0,
                                    val available: Boolean = true)
internal data class TimelineMark(val chapter: String, val name: String, val unit: Int,
                                val excerpt: TimelineExcerpt? = null)
internal data class TimelineExcerpt(val revision: String, val paragraph: Int, val start: Int, val quote: String) {
    fun position(chapter: ChapterContent): PublicationPosition? {
        // The disk reader can omit more headings than the engine. Translate the saved
        // canonical paragraph to the exact displayed text before checking its quote.
        val disk = chapter.diskSource != null
        val address = chapter.recapAddress ?: return null
        if (revision.isBlank() || revision != address.revision) return null
        val row = paragraph - address.paragraphShift
        val lines = if (disk) NovelReadingTime.bodyParagraphs(chapter.content, chapter.name) else chapter.paragraphs
        val target = chapter.verifiedExcerpt(row, start, quote, lines) ?: return null
        return PublicationPosition(PublicationAnchor(chapter.index, chapter.url, chapter.revision, row), target.character)
    }
}

internal data class TimelineStop(val chapter: TimelineChapter, val mark: TimelineMark?, val fraction: Float) {
    val label get() = mark?.name ?: "章首 · ${chapter.title}" + if (chapter.available) "" else " · 正文不可用"
    val location get() = mark?.let {
        chapter.title + if (it.excerpt == null) " · 原第 ${it.unit} 页" else " · 第 ${it.unit} 段"
    } ?: chapter.title
}

internal data class ReadingTimeline(val stops: List<TimelineStop>, val notice: String = "", val currentUnitOffset: Int = 0)

/** Equal chapter sections. Where extent is unknown, order landmarks without guessing a page count. */
internal fun timelineStops(chapters: List<TimelineChapter>, marks: List<TimelineMark>): List<TimelineStop> {
    val ids = chapters.groupingBy { it.id }.eachCount()
    val unique = chapters.filter { it.id.isNotBlank() && ids[it.id] == 1 }
    val byChapter = marks.groupBy { it.chapter }
    return buildList {
        unique.forEachIndexed { index, ch ->
            add(TimelineStop(ch, null, index.toFloat() / unique.size))
            val ordered = byChapter[ch.id].orEmpty().sortedWith(compareBy({ it.unit }, { it.excerpt?.start ?: 0 }, { it.name }))
            val extentKnown = ch.units > 0 && (ordered.lastOrNull()?.unit ?: 0) <= ch.units
            // In an unloaded chapter the page/paragraph count is unknown. Keep adjacent
            // original positions together, even after navigating away from that chapter.
            val runs = if (extentKnown) 0 else ordered.indices.count { i ->
                i == 0 || ordered[i].unit - ordered[i - 1].unit > 1
            }
            var run = 0
            ordered.forEachIndexed { i, mark ->
                if (!extentKnown && (i == 0 || mark.unit - ordered[i - 1].unit > 1)) run++
                val within = if (extentKnown) (mark.unit - 1f) / ch.units else run.toFloat() / (runs + 1)
                add(TimelineStop(ch, mark, (index + within) / unique.size))
            }
        }
    }.sortedBy { it.fraction }
}

private fun JSONArray.timelineRows() = List(length()) { getJSONObject(it) }
private fun novelMarks(rows: List<JSONObject>) = rows.map { row ->
    val anchor = TimelineExcerpt(row.getString("revision"), row.getInt("paragraph"), row.getInt("start"), row.getString("quote"))
    require(anchor.paragraph >= 0 && anchor.start >= 0 && anchor.quote.isNotBlank())
    TimelineMark(row.getString("url"), row.optString("note").ifBlank { anchor.quote }, anchor.paragraph + 1, anchor)
}

internal suspend fun engineNovelTimeline(gateway: EngineGateway, port: Int, key: String, current: ChapterContent,
                                     localCatalog: Boolean): ReadingTimeline {
    val detail = gateway.httpText(port, bookPath(key))
    val chapters = if (detail.ok) EngineData.bookDetail(detail.body)?.chapters else null
    checkNotNull(chapters) { "章节目录读取失败" }
    val local = chapters.localNovelRows()
    val readable = local.toHashSet()
    val rows = (if (localCatalog) local else chapters).map {
        TimelineChapter(it.url, it.label, it.index, if (it.url == current.url) current.paragraphs.size else 0, it in readable)
    }
    val marks = gateway.httpText(port, bookPath(key, "/bookmarks")).parsed().getJSONArray("items")
    return ReadingTimeline(timelineStops(rows, novelMarks(marks.timelineRows())))
}

private fun savedRows(file: File, key: String): List<JSONObject> {
    if (!file.exists()) return emptyList()
    val root = JSONObject(file.readText())
    if (!root.has(key)) return emptyList()
    val book = root.getJSONObject(key)
    return book.keys().asSequence().map { book.getJSONObject(it) }.toList()
}

internal fun diskNovelTimeline(root: File, key: String, rows: List<OfflineStore.OfflineNovelRow>, current: ChapterContent): ReadingTimeline {
    val shift = current.recapAddress?.paragraphShift ?: 0
    val count = NovelReadingTime.bodyParagraphs(current.content, current.name).size + shift
    val chapters = rows.map { TimelineChapter(it.url, it.title.ifBlank { "第 ${it.index} 章" }, it.index,
        if (it.url == current.url) count else 0) }
    val marks = novelMarks(savedRows(File(root, "novel_bookmarks.json"), key))
    return ReadingTimeline(timelineStops(chapters, marks), currentUnitOffset = shift)
}

private fun mangaMark(row: JSONObject, embedded: Boolean): TimelineMark {
    val page = row.getInt("page")
    require(page > 0)
    val name = if (embedded) row.getString("name") else row.optString("note").ifBlank { "第 ${page} 页书签" }
    return TimelineMark(row.getString("chapter_id"), name, page)
}

internal suspend fun engineMangaTimeline(gateway: EngineGateway, port: Int, source: String, comic: String,
                                         chapters: List<MangaChapter>, current: String, pages: MangaChapterPages): ReadingTimeline {
    val json = gateway.httpText(port, mangaPath(source, comic, "/bookmarks")).parsed()
    val rows = chapters.mapIndexed { i, ch -> TimelineChapter(ch.id, ch.label.ifBlank { ch.id }, i,
        if (ch.id == current) maxOf(pages.count, pages.expectedCount, pages.pageNumbers.lastOrNull() ?: 0) else 0) }
    val marks = json.mangaPageMarks().map {
        require(it.page > 0)
        TimelineMark(it.chapter, it.embeddedName.ifBlank { it.note.ifBlank { "第 ${it.page} 页书签" } }, it.page)
    }
    return ReadingTimeline(timelineStops(rows, marks), json.optString("embedded_error"))
}

internal fun diskMangaTimeline(root: File, source: String, comic: String, catalog: OfflineStore.MangaFileCatalog): ReadingTimeline {
    val chapters = catalog.readingChapters.mapIndexed { i, ch ->
        TimelineChapter(ch.id, ch.label.ifBlank { ch.id }, i, catalog.chapters[i].second.size)
    }
    val work = "${OfflineStore.canonicalMangaSource(source)}:$comic"
    val personal = savedRows(File(root, "manga/_bookmarks.json"), work).map { mangaMark(it, false) }
    val info = if (source == "local_cbz") File(root, "manga/downloads/local_cbz/$comic/_info.json") else null
    val embedded = info?.takeIf { it.isFile }?.let { JSONObject(it.readText()).optJSONArray("embedded_bookmarks") }
    val marks = personal + embedded?.timelineRows().orEmpty().map { mangaMark(it, true) }
    val counts = chapters.associate { it.id to it.units }
    return ReadingTimeline(timelineStops(chapters, marks.filter { it.unit <= (counts[it.chapter] ?: 0) }),
        if (info != null && embedded == null) "旧文件页标需启动引擎读取" else "")
}
