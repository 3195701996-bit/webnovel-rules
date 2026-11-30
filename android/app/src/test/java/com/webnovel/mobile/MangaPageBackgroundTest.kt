package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MangaPageBackgroundTest {
    @Test fun samplesOnlyTheFourEdgesWithABoundedCost() {
        val counts = IntArray(4)
        val color = mangaEdgeArgb(4000, 10000) { x, y ->
            when {
                y == 0 -> { counts[0]++; 0xffff0000.toInt() }
                y == 9999 -> { counts[1]++; 0xff00ff00.toInt() }
                x == 0 -> { counts[2]++; 0xff0000ff.toInt() }
                x == 3999 -> { counts[3]++; 0xffffffff.toInt() }
                else -> error("Read an interior pixel")
            }
        }
        assertEquals(listOf(8, 8, 8, 8), counts.toList())
        assertEquals(0xff808080.toInt(), color)
    }

    @Test fun transparentOrInvalidEdgesFallBack() {
        assertNull(mangaEdgeArgb(0, 3) { _, _ -> error("Read an invalid bitmap") })
        assertNull(mangaEdgeArgb(48, 16) { _, y -> if (y == 0) -1 else 0x00ffffff })
        assertEquals(0xff004488.toInt(), mangaEdgeArgb(64, 64) { _, y ->
            if (y == 0 || y == 63) 0xff004488.toInt() else 0x40ffffff
        })
    }

    @Test fun tinyAndNarrowPagesStayInBounds() {
        for ((w, h) in listOf(1 to 1, 1 to 9000, 5000 to 1)) {
            assertEquals(-1, mangaEdgeArgb(w, h) { x, y ->
                require(x in 0 until w && y in 0 until h)
                -1
            })
        }
    }
}
