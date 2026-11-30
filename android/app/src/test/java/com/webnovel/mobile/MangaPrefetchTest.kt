package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class MangaPrefetchTest {
    @Test fun budgetStartsAfterEveryVisibleSlotAndEndsAtTheChapterBoundary() {
        val visible = setOf(5, 4, 3)
        for (depth in listOf(0, 2, 5, 10)) {
            assertEquals((6 until 6 + depth).toList(), mangaPrefetchWindow(visible, 30, depth).toList())
        }
        assertEquals(listOf(6), mangaPrefetchWindow(visible, 7, 10).toList())
        assertTrue(mangaPrefetchWindow(setOf(6), 7, 10).isEmpty())
        assertTrue(mangaPrefetchWindow(emptySet(), 30, 10).isEmpty())
    }

    @Test fun edgeContactIsNotVisibleAndZoomUsesThePannedViewport() {
        assertFalse(mangaIntersectsViewport(-80, 0, 100, 1f, 0f))
        assertFalse(mangaIntersectsViewport(100, 160, 100, 1f, 0f))
        assertFalse(mangaIntersectsViewport(100, 130, 100, 2f, -100f))
        assertTrue(mangaIntersectsViewport(-80, 1, 100, 1f, 0f))
        assertTrue(mangaIntersectsViewport(99, 160, 100, 1f, 0f))
        assertFalse(mangaIntersectsViewport(50, 100, 100, 2f, 50f))
        assertTrue(mangaIntersectsViewport(50, 100, 100, 2f, 49f))
    }

    @Test fun unsupportedStoredDepthFallsBackToTwoPages() {
        assertEquals(2, DEFAULT_MANGA_PREFETCH)
        for (depth in mangaPrefetchDepths) assertEquals(depth, mangaPrefetchDepth(depth))
        for (depth in listOf(-1, 1, 3, 9, 11, 999)) assertEquals(2, mangaPrefetchDepth(depth))
    }
}
