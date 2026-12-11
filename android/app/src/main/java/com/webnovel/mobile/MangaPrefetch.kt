package com.webnovel.mobile

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.lazy.LazyListLayoutInfo
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.pager.PagerLayoutInfo
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.testTag

internal val mangaPrefetchDepths = listOf(0, 2, 5, 10)
internal const val DEFAULT_MANGA_PREFETCH = 2

internal fun mangaPrefetchDepth(value: Int) =
    value.takeIf { it in mangaPrefetchDepths } ?: DEFAULT_MANGA_PREFETCH

// Indices are slots in the current chapter's manifest, including for sparse local chapters.
// RTL changes their placement on screen. Forward reading still advances through these slots.
internal fun mangaPrefetchWindow(visible: Set<Int>, count: Int, depth: Int): IntRange {
    val last = visible.maxOrNull() ?: return IntRange.EMPTY
    return (last + 1)..minOf(count - 1, last + mangaPrefetchDepth(depth))
}

// Test positive-area intersection after the reader's centered scale and pan. Lazy layouts
// can retain an item exactly on a viewport edge, and can precompose unplaced items.
internal fun mangaIntersectsViewport(start: Int, end: Int, viewport: Int, zoom: Float, pan: Float): Boolean {
    val center = viewport / 2f
    val clippedStart = start.coerceAtLeast(0)
    val clippedEnd = end.coerceAtMost(viewport)
    return clippedStart < clippedEnd &&
        (clippedStart - center) * zoom + center + pan < viewport &&
        (clippedEnd - center) * zoom + center + pan > 0
}

// A short final image cannot be aligned to the top: LazyColumn backfills the
// previous image to fill its viewport. At the end, a fully visible final image
// owns progress, rather than that preceding image's remaining strip.
internal fun mangaScrollProgressSlot(count: Int, first: Int,
                                     lastStart: Int?, lastEnd: Int?, viewportStart: Int, viewportEnd: Int): Int {
    if (count <= 0) return 0
    // The chapter's action row may still be below the viewport. It is not a
    // reading page, so canScrollForward must not demote a fully visible image.
    if (lastStart != null && lastEnd != null && lastEnd > lastStart &&
        lastStart >= viewportStart && lastEnd <= viewportEnd) return count - 1
    return first.coerceIn(0, count - 1)
}

internal fun LazyListState.mangaProgressSlot(count: Int): Int {
    val layout = layoutInfo
    val last = layout.visibleItemsInfo.firstOrNull { it.index == count - 1 }
    return mangaScrollProgressSlot(count, firstVisibleItemIndex,
        last?.offset, last?.let { it.offset + it.size }, layout.viewportStartOffset, layout.viewportEndOffset)
}

internal fun LazyListLayoutInfo.visibleMangaSlots(count: Int, zoom: Float, pan: Offset): Set<Int> {
    val width = viewportSize.width
    if (!mangaIntersectsViewport(0, width, width, zoom, pan.x)) return emptySet()
    return visibleItemsInfo.mapNotNullTo(mutableSetOf()) { item ->
        val top = item.offset - viewportStartOffset
        item.index.takeIf { it < count &&
            mangaIntersectsViewport(top, top + item.size, viewportSize.height, zoom, pan.y) }
    }
}

internal fun PagerLayoutInfo.visibleMangaSlots(
    spreads: List<IntRange>, zoom: Float, pan: Offset, reversedOnScreen: Boolean,
): Set<Int> {
    val height = viewportSize.height
    if (!mangaIntersectsViewport(0, height, height, zoom, pan.y)) return emptySet()
    // PageInfo.offset increases in logical scroll order, even in reverseLayout.
    val logicalPan = if (reversedOnScreen) -pan.x else pan.x
    return buildSet {
        for (screen in visiblePagesInfo) {
            val range = spreads[screen.index]
            val start = screen.offset - viewportStartOffset
            // Row subtracts its rounding excess from the first composed child on odd widths.
            val firstWidth = if (range.first == range.last) pageSize
                else if (reverseLayout) (pageSize + 1) / 2 else pageSize / 2
            for (slot in range) {
                val left = if (slot == range.first) start else start + firstWidth
                val right = if (slot == range.last) start + pageSize else start + firstWidth
                if (mangaIntersectsViewport(left, right, viewportSize.width, zoom, logicalPan)) add(slot)
            }
        }
    }
}

@Composable
internal fun MangaPrefetchMenu(depth: Int, expanded: Boolean, onExpand: (Boolean) -> Unit, onSelect: (Int) -> Unit) {
    Box {
        TextButton(onClick = { onExpand(true) }, modifier = Modifier.testTag("manga_prefetch")) {
            Text("预读 · ${depth} 页")
        }
        DropdownMenu(expanded = expanded, onDismissRequest = { onExpand(false) }) {
            mangaPrefetchDepths.forEach { value ->
                val label = if (value == 0) "0 页（仅可见页）" else "本章后续 ${value} 页"
                DropdownMenuItem(text = { Text(if (depth == value) "✓ $label" else label) },
                    modifier = Modifier.testTag("manga_prefetch_$value"),
                    onClick = { onSelect(value); onExpand(false) })
            }
        }
    }
}
