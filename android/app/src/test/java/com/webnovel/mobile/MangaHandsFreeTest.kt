package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MangaHandsFreeTest {
    @Test fun scrollDistanceTracksTimeAcrossRefreshRates() {
        for (frames in listOf(30, 60, 90, 120)) {
            val distance = mangaScrollDistance(180f, 1_000_000_000L / frames)
            assertEquals(180f, distance * frames, 0.001f)
        }
    }

    @Test fun stalledFrameDoesNotCatchUpWithAPageJump() {
        assertEquals(0f, mangaScrollDistance(60f, -1L), 0f)
        assertEquals(6f, mangaScrollDistance(60f, 4_000_000_000L), 0.001f)
    }

    @Test fun advancesLogicalScreensAndStopsOnFinalSpread() {
        val spreads = mangaSpreads(6, pairPages = true, widePages = setOf(2))
        assertEquals(listOf(0..1, 2..2, 3..4, 5..5), spreads)
        assertEquals(2..2, spreads[nextMangaAutoScreen(0, spreads.size)!!])
        assertEquals(5..5, spreads[nextMangaAutoScreen(2, spreads.size)!!])
        assertNull(nextMangaAutoScreen(3, spreads.size))
    }

    @Test fun emptySingleAndInvalidScreenHaveNoSuccessor() {
        assertNull(nextMangaAutoScreen(0, 0))
        assertNull(nextMangaAutoScreen(0, 1))
        assertNull(nextMangaAutoScreen(-1, 3))
        assertNull(nextMangaAutoScreen(3, 3))
    }
}
