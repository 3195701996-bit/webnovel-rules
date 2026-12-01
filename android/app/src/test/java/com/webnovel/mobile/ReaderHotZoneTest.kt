package com.webnovel.mobile

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ReaderHotZoneTest {
    @Test fun hotspotStaysSmallInPortraitAndLandscape() {
        for ((width, height) in listOf(390f to 844f, 540f to 390f)) {
            assertTrue(isReaderControlHotZone(width * .5f, height * .5f, width, height, 1f))
            assertTrue(isReaderControlHotZone(width * .39f, height * .43f, width, height, 1f))
            assertTrue(isReaderControlHotZone(width * .61f, height * .57f, width, height, 1f))
            for ((x, y) in listOf(.38f to .5f, .62f to .5f, .5f to .42f, .5f to .58f)) {
                assertFalse(isReaderControlHotZone(width * x, height * y, width, height, 1f))
            }
        }
    }

    @Test fun wideWindowCapsHitBoxAt96DpAcrossDensities() {
        for (density in listOf(1f, 2.75f)) {
            fun hit(x: Float, y: Float) = isReaderControlHotZone(
                x * density, y * density, 1200f * density, 900f * density, density)
            assertTrue(hit(552f, 402f))
            assertTrue(hit(648f, 498f))
            assertFalse(hit(649f, 450f))
            assertFalse(hit(600f, 499f))
        }
    }

    @Test fun invalidLayoutNeverRevealsControls() {
        assertFalse(isReaderControlHotZone(0f, 0f, 0f, 0f, 1f))
        assertFalse(isReaderControlHotZone(0f, 0f, -1f, 100f, 1f))
        assertFalse(isReaderControlHotZone(Float.POSITIVE_INFINITY, 50f, Float.POSITIVE_INFINITY, 100f, 1f))
        assertFalse(isReaderControlHotZone(50f, Float.NaN, 100f, 100f, 1f))
    }
}
