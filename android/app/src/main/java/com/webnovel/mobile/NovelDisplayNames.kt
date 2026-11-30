package com.webnovel.mobile

import org.json.JSONArray
import org.json.JSONObject

internal const val MAX_NOVEL_ALIASES = 32

internal fun validNovelAliasField(text: String): Boolean {
    if (text.isBlank() || text.codePointCount(0, text.length) !in 1..80) return false
    var i = 0
    while (i < text.length) {
        val point = text.codePointAt(i)
        if (point < 0x20 || point == 0x7f || point == 0x85 || point == 0x2028 || point == 0x2029 ||
            point in 0xd800..0xdfff) return false
        i += Character.charCount(point)
    }
    return true
}

internal data class NovelAlias(val source: String, val display: String, val enabled: Boolean = true)

internal data class NovelAliases(val enabled: Boolean = false, val rules: List<NovelAlias> = emptyList()) {
    init {
        require(rules.size <= MAX_NOVEL_ALIASES && rules.distinctBy { it.source }.size == rules.size &&
            rules.all { validNovelAliasField(it.source) && validNovelAliasField(it.display) })
    }

    val active = if (enabled) rules.filter { it.enabled } else emptyList()

    private fun jsonRules(forSearch: Boolean) = JSONArray().apply {
        for (rule in if (forSearch) active else rules) {
            val row = JSONObject().put("source", rule.source).put("display", rule.display)
            if (!forSearch) row.put("enabled", rule.enabled)
            put(row)
        }
    }

    fun encode(): String = JSONObject().put("enabled", enabled).put("aliases", jsonRules(forSearch = false)).toString()

    fun searchQuery(input: String): String = if (active.isEmpty()) input.trim() else input

    fun searchBody(query: String, cursor: String, han: NovelHanMode): JSONObject? =
        if (active.isNotEmpty()) JSONObject().put("q", query).put("cursor", cursor).put("han", han.key)
            .put("aliases", jsonRules(forSearch = true))
        else null

    companion object {
        fun decode(value: String?): NovelAliases {
            if (value == null) return NovelAliases()
            val json = JSONObject(value)
            val rows = json.getJSONArray("aliases")
            require(rows.length() <= MAX_NOVEL_ALIASES)
            return NovelAliases(json.get("enabled") as Boolean, List(rows.length()) { index ->
                val row = rows.getJSONObject(index)
                NovelAlias(row.get("source") as String, row.get("display") as String,
                    if (row.has("enabled")) row.get("enabled") as Boolean else true)
            })
        }
    }
}

// Layout offsets are UTF-16. Store only atomic replacements and individual Han
// characters whose UTF-16 width changes. Between these spans the mapping is linear.
internal class NovelDisplayParagraph(
    val source: String, val text: String = source, private val spans: List<Span> = emptyList(),
) {
    internal data class Span(val rawStart: Int, val rawEnd: Int, val shownStart: Int, val shownEnd: Int)

    fun sourceOffset(displayed: Int, end: Boolean = false): Int = map(displayed, fromRaw = false, end = end)
    fun displayOffset(raw: Int, end: Boolean = false): Int = map(raw, fromRaw = true, end = end)

    private fun map(value: Int, fromRaw: Boolean, end: Boolean): Int {
        val from = if (fromRaw) source else text
        var offset = value.coerceIn(0, from.length)
        if (offset in 1 until from.length && Character.isSurrogatePair(from[offset - 1], from[offset]))
            offset += if (end) 1 else -1
        val found = spans.binarySearchBy(offset) { if (fromRaw) it.rawEnd else it.shownEnd }
        if (found >= 0) return if (fromRaw) spans[found].shownEnd else spans[found].rawEnd
        val next = spans.getOrNull(-found - 1)
        if (next != null) {
            val start = if (fromRaw) next.rawStart else next.shownStart
            val dest = if (fromRaw) next.shownStart else next.rawStart
            if (offset <= start) return dest - (start - offset)
            if (!end) return dest
            return if (fromRaw) next.shownEnd else next.rawEnd
        }
        val destLength = if (fromRaw) text.length else source.length
        return destLength - (from.length - offset)
    }
}

internal class NovelDisplayTransform(rules: List<NovelAlias>, private val han: ((String) -> String)?) {
    // Only equal-position candidates compete. A longer prefix also has more UTF-16 units.
    private val byFirst = rules.sortedByDescending { it.source.length }.groupBy { it.source.first() }

    fun paragraph(source: String, imageTokens: Set<String> = emptySet()): NovelDisplayParagraph {
        if (source in imageTokens) return NovelDisplayParagraph(source)
        val result = StringBuilder()
        val spans = mutableListOf<NovelDisplayParagraph.Span>()
        var pending = 0
        fun unmatched(end: Int) {
            if (end == pending) return
            if (han == null) {
                result.append(source, pending, end)
                return
            }
            val slice = source.substring(pending, end)
            val converted = han(slice)
            if (slice !== converted) {
                var raw = pending
                var shown = 0
                while (shown < converted.length) {
                    val rawWidth = Character.charCount(source.codePointAt(raw))
                    val shownWidth = Character.charCount(converted.codePointAt(shown))
                    if (rawWidth != shownWidth) {
                        val at = result.length + shown
                        spans.add(NovelDisplayParagraph.Span(raw, raw + rawWidth, at, at + shownWidth))
                    }
                    raw += rawWidth
                    shown += shownWidth
                }
            }
            result.append(converted)
        }

        var at = 0
        while (at < source.length && byFirst.isNotEmpty()) {
            val rule = byFirst[source[at]]?.firstOrNull { source.startsWith(it.source, at) }
            if (rule == null) {
                at += Character.charCount(source.codePointAt(at))
            } else {
                unmatched(at)
                val shownStart = result.length
                result.append(rule.display)
                pending = at + rule.source.length
                spans.add(NovelDisplayParagraph.Span(at, pending, shownStart, result.length))
                at = pending
            }
        }
        if (pending == 0 && han == null) return NovelDisplayParagraph(source)
        unmatched(source.length)
        return NovelDisplayParagraph(source, result.toString(), spans)
    }
}
