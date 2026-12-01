package com.webnovel.mobile

import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.text.TextLayoutResult
import kotlinx.coroutines.flow.first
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

internal fun filterPublicationEntries(
    entries: List<PublicationEntry>, query: String, displayed: Map<String, String> = emptyMap(),
): List<PublicationEntry> {
    fun normalize(text: String) = Normalizer.normalize(text, Normalizer.Form.NFKC).trim()
    val term = normalize(query)
    if (term.isEmpty()) return entries
    fun matches(label: String) = normalize(label).contains(term, ignoreCase = true)
    return entries.filter { matches(it.label) || displayed[it.label]?.let(::matches) == true }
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
    fun scrollOffset(layout: TextLayoutResult, paragraph: NovelDisplayParagraph): Int {
        val line = layout.getLineForOffset(paragraph.displayOffset(character))
        return layout.getLineTop(line).roundToInt() + offsetPx.coerceAtMost(
            if (line == layout.lineCount - 1) Int.MAX_VALUE
            else (layout.getLineBottom(line) - layout.getLineTop(line)).roundToInt() - 1
        )
    }
}

/** Position the requested paragraph at the top even when the rest of the chapter fits in the viewport. */
internal suspend fun LazyListState.alignPublicationItem(target: Int, offset: Int, extendEnd: (Int) -> Unit) {
    scrollToItem(target, offset)
    val layout = layoutInfo
    val placed = layout.visibleItemsInfo.firstOrNull { it.index == target } ?: return
    if (canScrollForward || placed.offset + offset <= 0) return
    val last = layout.visibleItemsInfo.last()
    val unused = (layout.viewportEndOffset - last.offset - last.size - layout.afterContentPadding).coerceAtLeast(0)
    val extension = unused + placed.offset + offset
    extendEnd(extension)
    val required = layout.afterContentPadding + extension
    snapshotFlow { layoutInfo.afterContentPadding }.first { it >= required }
    scrollToItem(target, offset)
}

internal class PublicationViewport {
    var capture: (() -> PublicationPosition?)? = null
    var parallel: (() -> ParallelCursor?)? = null
}
