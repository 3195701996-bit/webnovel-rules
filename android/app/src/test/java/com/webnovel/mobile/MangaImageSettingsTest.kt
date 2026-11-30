package com.webnovel.mobile

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MangaImageSettingsTest {
    private fun pixel(settings: MangaImageSettings, r: Int, g: Int, b: Int, a: Int): FloatArray {
        val matrix = requireNotNull(settings.colorMatrix())
        return FloatArray(4) { channel ->
            val row = channel * 5
            (matrix[row] * r + matrix[row + 1] * g + matrix[row + 2] * b +
                matrix[row + 3] * a + matrix[row + 4]).coerceIn(0f, 255f)
        }
    }

    @Test fun defaultsBypassTheFilter() {
        assertEquals(MangaImageSettings(100, 100, false), MangaImageSettings.Default)
        assertNull(MangaImageSettings.Default.colorMatrix())
    }

    @Test fun settingsOutsideTheSliderRangesMatchTheirNearestEndpoint() {
        for ((raw, bounded) in listOf(
            MangaImageSettings(Int.MIN_VALUE, Int.MAX_VALUE, true) to MangaImageSettings(50, 200, true),
            MangaImageSettings(Int.MAX_VALUE, Int.MIN_VALUE) to MangaImageSettings(200, 0),
        )) {
            assertEquals(bounded, raw.bounded())
            assertArrayEquals(bounded.colorMatrix()!!, raw.colorMatrix()!!, 0f)
        }
    }

    @Test fun zeroSaturationUsesLuminanceAndPreservesAlpha() {
        val gray = MangaImageSettings(saturation = 0)
        assertArrayEquals(floatArrayOf(54.315f, 54.315f, 54.315f, 71f), pixel(gray, 255, 0, 0, 71), .001f)
        assertArrayEquals(floatArrayOf(96f, 96f, 96f, 0f), pixel(gray, 96, 96, 96, 0), .001f)
    }

    @Test fun contrastScalesAroundMiddleGrayAndClipsAtBothEnds() {
        assertArrayEquals(floatArrayOf(0f, 128.5f, 255f, 255f),
            pixel(MangaImageSettings(contrast = 200), 16, 128, 200, 255), .001f)
        assertArrayEquals(floatArrayOf(63.75f, 127.75f, 191.25f, 255f),
            pixel(MangaImageSettings(contrast = 50), 0, 128, 255, 255), .001f)
    }

    @Test fun inversionPreservesOpacityAndComplementsEveryColorChannel() {
        assertArrayEquals(floatArrayOf(255f, 56f, 0f, 93f),
            pixel(MangaImageSettings(inverted = true), 0, 199, 255, 93), .001f)
    }

    @Test fun combinedAdjustmentsMatchLuminanceBlendThenContrastThenInversion() {
        assertArrayEquals(floatArrayOf(173.196f, 143.196f, 116.196f, 32f),
            pixel(MangaImageSettings(150, 50, true), 80, 120, 156, 32), .001f)
    }
}
