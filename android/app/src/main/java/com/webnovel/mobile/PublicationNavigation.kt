package com.webnovel.mobile

import androidx.compose.ui.text.TextLayoutResult
import org.json.JSONArray
import org.json.JSONObject
import java.text.Normalizer
import kotlin.math.roundToInt

internal data class PublicationAnchor(
    val index: Int, val url: String, val revision: String, val paragraph: Int,
) {
    fun matches(chapter: ChapterContent): Boolean =
        chapter.downloaded && chapter.index > 0 && url.isNotBlank() && revision.isNotBlank() &&
            url == chapter.url && revision == chapter.revision &&
            (paragraph == -1 || paragraph in chapter.paragraphs.indices)
}

internal data class PublicationEntry(val label: String, val anchor: PublicationAnchor)

internal fun filterPublicationEntries(entries: List<PublicationEntry>, query: String): List<PublicationEntry> {
    fun normalize(text: String) = Normalizer.normalize(text, Normalizer.Form.NFKC).trim()
    val term = normalize(query)
    return if (term.isEmpty()) entries else entries.filter { normalize(it.label).contains(term, ignoreCase = true) }
}

internal data class PublicationNavigation(val pages: List<PublicationEntry>, val landmarks: List<PublicationEntry>) {
    fun availableIn(chapters: List<ChapterItem>): PublicationNavigation {
        val byIndex = chapters.associateBy { it.index }
        fun available(entry: PublicationEntry): Boolean {
            val chapter = byIndex[entry.anchor.index] ?: return false
            return chapter.downloaded && chapter.url == entry.anchor.url
        }
        return PublicationNavigation(pages.filter(::available), landmarks.filter { entry ->
            available(entry) && !(entry.anchor.paragraph == -1 &&
                entry.label.equals(byIndex[entry.anchor.index]?.label, ignoreCase = true))
        }.distinctBy { it.anchor })
    }

    companion object {
        fun parse(body: String): PublicationNavigation? {
            val root = runCatching { JSONObject(body) }.getOrNull() ?: return null
            fun entries(array: JSONArray) = buildList {
                for (i in 0 until array.length()) {
                    val row = array.optJSONObject(i) ?: continue
                    val label = (row.opt("label") as? String)?.trim().orEmpty()
                    val url = row.opt("url") as? String ?: continue
                    val revision = row.opt("revision") as? String ?: continue
                    val index = row.opt("index") as? Int ?: continue
                    val paragraph = row.opt("paragraph") as? Int ?: continue
                    if (label.isNotEmpty() && url.isNotBlank() && revision.isNotBlank() && index > 0 && paragraph >= -1) {
                        add(PublicationEntry(label, PublicationAnchor(index, url, revision, paragraph)))
                    }
                }
            }.distinct()
            return PublicationNavigation(
                entries(root.optJSONArray("pages") ?: return null),
                entries(root.optJSONArray("landmarks") ?: return null),
            )
        }
    }
}

// UTF-16 line start identifies the same text after reflow. Keep the clipped part of
// that line too, so unchanged typography round-trips even a partially visible line.
internal data class PublicationPosition(
    val anchor: PublicationAnchor, val character: Int = 0, val offsetPx: Int = 0,
) {
    fun scrollOffset(layout: TextLayoutResult, source: String = layout.layoutInput.text.text): Int {
        val line = layout.getLineForOffset(novelHanOffset(source, layout.layoutInput.text.text, character))
        return layout.getLineTop(line).roundToInt() + offsetPx.coerceAtMost(
            if (line == layout.lineCount - 1) Int.MAX_VALUE
            else (layout.getLineBottom(line) - layout.getLineTop(line)).roundToInt() - 1
        )
    }
}

internal class PublicationViewport {
    var capture: (() -> PublicationPosition?)? = null
}
