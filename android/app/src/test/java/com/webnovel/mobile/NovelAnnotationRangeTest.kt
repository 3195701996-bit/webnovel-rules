package com.webnovel.mobile

import org.junit.Assert.*
import org.junit.Test

class NovelAnnotationRangeTest {
    private val source = AnnotationText(ChapterContent(1, "首章", true,
        "首章\n\n甲𠀀乙\n😀丁\n[插图]\n尾段", null, null, 1, imageMarkers = setOf("[插图]")))

    @Test fun realOffsetsRoundTripIncludingReversedSelectionAndExclusiveEnd() {
        val range = NoteRange(NoteEdge(0, 1), NoteEdge(1, 1), "𠀀乙\n😀")
        assertEquals(1, source.absolute(range.start))
        assertEquals(7, source.absolute(range.end))
        assertEquals(range, source.selection(1, 7))
        assertEquals(range, source.selection(7, 1))
        assertTrue(source.matches(range))
        assertFalse(source.matches(range.copy(quote = "𠀀乙\n😀丁")))
    }

    @Test fun invalidEdgesAndIllustrationsCannotBecomeHighlights() {
        assertNull(source.selection(2, 7))
        assertNull(source.selection(1, 6))
        assertNull(source.selection(1, 1))
        assertNull(source.selection(4, 5))
        assertNull(source.selection(5, source.text.length))
        assertNull(source.absolute(NoteEdge(-1, 1)))
        assertNull(source.absolute(NoteEdge(1, 3)))
        assertEquals(NoteEdge(1, 2), source.selection(5, 8)?.end)
    }
}
