package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class NovelReadingGuideTest {
    @Test fun samplesWrappedTextInListCoordinates() {
        assertEquals(150, guideSampleY(150, -16, 464, -300, 1200))
        assertEquals(-16, guideSampleY(-100, -16, 464, -300, 1200))
        assertEquals(463, guideSampleY(600, -16, 464, -300, 1200))
    }

    @Test fun gapSnapsOnlyToVisibleTextPixels() {
        assertEquals(79, guideSampleY(87, 0, 400, 50, 30))
        assertEquals(95, guideSampleY(87, 0, 400, 95, 30))
        assertNull(guideSampleY(100, 0, 400, 400, 20))
        assertNull(guideSampleY(100, 0, 400, -100, 100))
        assertNull(guideSampleY(100, 0, 400, 105, 0))
    }

    @Test fun steppingSkipsChartPlatesInBothDirections() {
        val lines = listOf("图例", "海图甲", "海图乙", "潮位换算")
        val plates = setOf("海图甲", "海图乙")
        for (first in 0..1) {
            assertEquals(first + 3, adjacentGuideItem(lines, plates, first, first, 1))
            assertEquals(first, adjacentGuideItem(lines, plates, first, first + 3, -1))
            assertNull(adjacentGuideItem(lines, plates, first, first, -1))
            assertNull(adjacentGuideItem(lines, plates, first, first + 3, 1))
        }
    }

    @Test fun emptyAndImageOnlyChaptersHaveNoFocusSteps() {
        assertNull(adjacentGuideItem(emptyList(), emptySet(), 1, 0, 1))
        assertNull(adjacentGuideItem(listOf("等深线图"), setOf("等深线图"), 1, 0, 1))
    }
}
