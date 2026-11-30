package com.webnovel.mobile

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

internal data class NovelJumpPoint(val position: PublicationPosition, val title: String, val characterNumber: Int = 0) {
    // The ordinal can change after an update. Only a stable chapter and text position identify a visit.
    fun sameText(other: NovelJumpPoint): Boolean {
        val a = position.anchor
        val b = other.position.anchor
        return a.url == b.url && a.revision == b.revision && a.paragraph == b.paragraph &&
            position.character == other.position.character
    }
}

internal fun ChapterContent.jumpPoint(position: PublicationPosition): NovelJumpPoint {
    val line = paragraphs.getOrNull(position.anchor.paragraph)
    val character = if (line == null || position.character <= 0) 0
        else line.codePointCount(0, position.character.coerceAtMost(line.length)) + 1
    return NovelJumpPoint(position, name, character)
}

/** Owned by one open book. No shelf, progress or preference writes. */
internal class NovelJumpHistory {
    private data class Trail(val points: List<NovelJumpPoint> = emptyList(), val cursor: Int = -1)
    private var trail by mutableStateOf(Trail())
    val entries get() = trail.points
    val cursor get() = trail.cursor

    fun record(origin: NovelJumpPoint, destination: NovelJumpPoint) {
        if (origin.sameText(destination)) return
        // If the reader kept reading before jumping again, return to the line they just left.
        val retained = entries.take(cursor.coerceAtLeast(0)).toMutableList()
        retained.add(origin)
        retained.add(destination)
        val points = retained.takeLast(50)
        trail = Trail(points, points.lastIndex)
    }

    /** The caller resolves the selected point before moving. Stale callbacks cannot edit another entry. */
    fun move(index: Int, expected: NovelJumpPoint, origin: NovelJumpPoint, resolved: NovelJumpPoint): Boolean {
        if (index == cursor || entries.getOrNull(index) != expected || !expected.sameText(resolved)) return false
        val updated = entries.toMutableList()
        updated[cursor] = origin
        updated[index] = resolved
        trail = Trail(updated, index)
        return true
    }
}
