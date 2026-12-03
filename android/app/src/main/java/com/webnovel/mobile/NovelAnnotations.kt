package com.webnovel.mobile

import android.net.Uri
import androidx.compose.ui.graphics.Color
import org.json.JSONObject

internal enum class AnnotationColor(val wire: String, val label: String, val ink: Color) {
    Yellow("yellow", "黄色", Color(0xFFFFE498)),
    Green("green", "绿色", Color(0xFFB7E7BD)),
    Blue("blue", "蓝色", Color(0xFFBBDDF8)),
    Rose("rose", "玫红", Color(0xFFF6C3D0));

    companion object {
        fun parse(value: String) = entries.first { it.wire == value }
    }
}

internal data class NoteEdge(val paragraph: Int, val offset: Int) {
    fun json() = JSONObject().put("paragraph", paragraph).put("offset", offset)
    constructor(json: JSONObject) : this(json.getInt("paragraph"), json.getInt("offset"))
}

internal data class NoteRange(val start: NoteEdge, val end: NoteEdge, val quote: String) {
    constructor(json: JSONObject) : this(NoteEdge(json.getJSONObject("start")),
        NoteEdge(json.getJSONObject("end")), json.getString("quote"))
}

/** Android selects UTF-16 insertion offsets in a single selectable chapter.
 * The service counts Unicode code points within each original body paragraph. */
internal class AnnotationText(val chapter: ChapterContent) {
    private val paragraphs = chapter.paragraphs
    private val starts = IntArray(paragraphs.size)
    val text = buildString {
        paragraphs.forEachIndexed { i, line ->
            if (i > 0) append('\n')
            starts[i] = length
            append(line)
        }
    }

    fun absolute(edge: NoteEdge): Int? {
        val line = paragraphs.getOrNull(edge.paragraph) ?: return null
        if (edge.offset !in 0..line.codePointCount(0, line.length)) return null
        return starts[edge.paragraph] + line.offsetByCodePoints(0, edge.offset)
    }

    private fun edge(at: Int): NoteEdge? {
        if (starts.isEmpty() || at !in 0..text.length ||
            at in 1 until text.length && Character.isSurrogatePair(text[at - 1], text[at])) return null
        val found = starts.binarySearch(at)
        val paragraph = if (found >= 0) found else -found - 2
        return NoteEdge(paragraph, text.codePointCount(starts[paragraph], at))
    }

    fun selection(anchor: Int, focus: Int): NoteRange? {
        val a = minOf(anchor, focus)
        val b = maxOf(anchor, focus)
        if (a == b) return null
        val start = edge(a) ?: return null
        val end = edge(b) ?: return null
        if ((start.paragraph..end.paragraph).any { paragraphs[it] in chapter.imageMarkers }) return null
        return NoteRange(start, end, text.substring(a, b)).takeUnless { it.quote.isBlank() }
    }

    fun matches(range: NoteRange): Boolean {
        val a = absolute(range.start) ?: return false
        val b = absolute(range.end) ?: return false
        return b > a && b - a == range.quote.length && text.startsWith(range.quote, a) &&
            (range.start.paragraph..range.end.paragraph).none { paragraphs[it] in chapter.imageMarkers }
    }
}

internal class BookAnnotation(val json: JSONObject) {
    val id = json.getString("id")
    val revision = json.getString("revision")
    val url = json.getString("url")
    val title = json.getString("title")
    val chapterRevision = json.getString("chapter_revision")
    val color = AnnotationColor.parse(json.getString("color"))
    val note = json.getString("note")
    val range = NoteRange(json)
}

internal data class AnnotationSpan(val start: Int, val end: Int, val color: AnnotationColor)

internal class AnnotationApi(private val gateway: EngineGateway, private val port: Int, val key: String) {
    suspend fun syncVault(context: android.content.Context) = ExcerptVault.sync(context, gateway, port, key)
    private fun HttpText.result(): JSONObject {
        val data = parsed()
        check(data.optBoolean("ok")) { data.optString("error", "笔记请求失败，请重试。") }
        return data
    }

    var epubExchange = false
        private set

    suspend fun list(url: String? = null): List<BookAnnotation> {
        val query = url?.let { "?chapter_url=${Uri.encode(it)}" }.orEmpty()
        val reply = gateway.httpText(port, bookPath(key, "/annotations$query")).result()
        epubExchange = reply.optBoolean("epub_exchange")
        val items = reply.getJSONArray("items")
        return List(items.length()) { BookAnnotation(items.getJSONObject(it)) }
    }

    suspend fun exportReadest(selected: Map<String, String>, thoughts: Boolean): JSONObject {
        val refs = org.json.JSONArray()
        selected.forEach { (id, revision) -> refs.put(JSONObject().put("id", id).put("revision", revision)) }
        val body = JSONObject().put("items", refs).put("include_notes", thoughts)
        return gateway.httpPost(port, bookPath(key, "/annotations/readest/export"), body.toString()).result()
    }

    suspend fun importReadest(file: JSONObject, confirm: String): JSONObject {
        val body = JSONObject().put("file", file).put("confirm", confirm)
        return gateway.httpPost(port, bookPath(key, "/annotations/readest/import"), body.toString()).result()
    }

    suspend fun topicMark(id: String): BookAnnotation = BookAnnotation(
        gateway.httpText(port, bookPath(key, "/annotations/${Uri.encode(id)}")).result().getJSONObject("item"))

    suspend fun setTopics(id: String, revision: String, tags: List<String>) {
        val body = JSONObject().put("revision", revision).put("tags", org.json.JSONArray(tags))
        val reply = gateway.httpPost(port, bookPath(key, "/annotations/${Uri.encode(id)}/tags"), body.toString())
        if (reply.code == 409) throw TopicConflict()
        reply.result().getJSONObject("item")
        ExcerptVault.sourceChanged()
    }

    suspend fun export(selected: Map<String, String>, includeNotes: Boolean, vaultFields: Boolean = false): NoteExportPayload {
        val items = org.json.JSONArray()
        selected.forEach { (id, revision) -> items.put(JSONObject().put("id", id).put("revision", revision)) }
        val body = JSONObject().put("items", items).put("include_notes", includeNotes).put("vault_fields", vaultFields)
        val reply = gateway.httpPost(port, bookPath(key, "/annotations/export"), body.toString())
        return NoteExportPayload.read(reply, selected.keys, includeNotes)
    }

    suspend fun vaultPreview(id: String, base: String, disk: String, notes: Boolean): JSONObject {
        val body = JSONObject().put("base", base).put("disk", disk).put("include_notes", notes)
        return gateway.httpPost(port, bookPath(key, "/annotations/${Uri.encode(id)}/vault-preview"), body.toString()).result()
    }

    suspend fun vaultMerge(id: String, revision: String, fields: JSONObject, notes: Boolean): String {
        val body = JSONObject().put("revision", revision).put("fields", fields).put("include_notes", notes)
        return gateway.httpPost(port, bookPath(key, "/annotations/${Uri.encode(id)}/vault-merge"), body.toString())
            .result().getString("revision")
    }

    suspend fun create(chapter: ChapterContent, range: NoteRange, color: AnnotationColor, note: String) {
        val body = JSONObject().put("url", chapter.url).put("chapter_revision", chapter.revision)
            .put("start", range.start.json()).put("end", range.end.json()).put("quote", range.quote)
            .put("color", color.wire).put("note", note)
        gateway.httpPost(port, bookPath(key, "/annotations"), body.toString()).result().getJSONObject("item")
        ExcerptVault.sourceChanged()
    }

    suspend fun update(item: BookAnnotation, color: AnnotationColor, note: String) {
        val id = Uri.encode(item.id)
        val body = JSONObject().put("revision", item.revision).put("color", color.wire).put("note", note)
        gateway.httpPost(port, bookPath(key, "/annotations/$id"), body.toString()).result().getJSONObject("item")
        ExcerptVault.sourceChanged()
    }

    suspend fun delete(item: BookAnnotation) {
        val id = Uri.encode(item.id)
        val rev = Uri.encode(item.revision)
        gateway.httpDelete(port, bookPath(key, "/annotations/$id?revision=$rev")).result()
        ExcerptVault.sourceChanged()
    }

    private suspend fun location(item: BookAnnotation): JSONObject {
        val id = Uri.encode(item.id)
        val location = gateway.httpPost(port, bookPath(key, "/annotations/$id/resolve"), JSONObject().toString())
            .result().getJSONObject("location")
        check(location.getString("url") == item.url && location.getString("quote") == item.range.quote) {
            "引用与笔记不符，请核对原文。"
        }
        return location
    }

    suspend fun resolve(item: BookAnnotation): Pair<ChapterContent, NovelTextTarget> {
        val location = location(item)
        val index = location.getInt("index")
        val response = gateway.httpText(port, bookPath(key, "/chapter/$index?chapter_url=${Uri.encode(item.url)}"))
        val chapter = if (response.ok) EngineData.chapter(response.body) else null
        val range = NoteRange(location)
        check(chapter != null && chapter.downloaded && chapter.url == item.url && chapter.index == index &&
            chapter.revision == location.getString("revision") && AnnotationText(chapter).matches(range)) {
            "章节位置或原文已变化，请重新核对。"
        }
        val character = chapter.paragraphs[range.start.paragraph].offsetByCodePoints(0, range.start.offset)
        return chapter to NovelTextTarget(range.start.paragraph, character, "", followReflow = true)
    }

    suspend fun highlights(chapter: ChapterContent): Map<Int, List<AnnotationSpan>> {
        val items = list(chapter.url)
        if (items.isEmpty()) return emptyMap()
        val source = AnnotationText(chapter)
        val spans = mutableMapOf<Int, MutableList<AnnotationSpan>>()
        for (item in items) {
            if (item.url != chapter.url) continue
            val range = if (item.chapterRevision == chapter.revision) item.range else {
                // A changed revision requires the service's same-chapter context check.
                val loc = try { location(item) } catch (e: kotlinx.coroutines.CancellationException) { throw e }
                catch (_: Exception) { continue }
                if (loc.getString("revision") != chapter.revision) continue
                NoteRange(loc)
            }
            if (!source.matches(range)) continue
            for (n in range.start.paragraph..range.end.paragraph) {
                val line = chapter.paragraphs[n]
                val start = if (n == range.start.paragraph) line.offsetByCodePoints(0, range.start.offset) else 0
                val end = if (n == range.end.paragraph) line.offsetByCodePoints(0, range.end.offset) else line.length
                if (end > start) spans.getOrPut(n) { mutableListOf() }.add(AnnotationSpan(start, end, item.color))
            }
        }
        return spans
    }
}
