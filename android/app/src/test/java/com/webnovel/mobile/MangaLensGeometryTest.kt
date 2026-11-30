package com.webnovel.mobile

import org.junit.Assert.*
import org.junit.Test

class MangaLensGeometryTest {
    @Test fun fittedSpreadUsesEachSlotAndRejectsTheGutter() {
        val right = mangaLensImageRect(LensRect(400f, 0f, 801f, 600f), 800, 400, fit = true)
        assertEquals(200f, right.top, .01f)
        assertFalse(right.contains(400f, 100f))
        assertEquals(.5f, mangaLensFocusFraction(600.5f, right.left, right.width), .0001f)
        assertEquals(.5f / right.width, mangaLensFocusFraction(-5f, right.left, right.width), 0f)
        assertEquals(1f - .5f / right.height, mangaLensFocusFraction(601f, right.top, right.height), 0f)
        val scroll = mangaLensImageRect(LensRect(0f, -900f, 300f, 300f), 1000, 4000, fit = false)
        assertEquals(.75f, mangaLensFocusFraction(0f, scroll.top, scroll.height), 0f)
    }

    @Test fun lensRemainsInsideSmallAndWideViewportsAtEveryCorner() {
        for ((w, h) in listOf(88 to 130, 360 to 640, 853 to 393)) {
            for (x in listOf(-50f, w / 2f, w + 10f)) for (y in listOf(0f, h / 2f, h + 20f)) {
                val r = mangaLensWindow(x, y, w, h, 128, 12f)
                assertTrue(r.left >= 0 && r.top >= 0 && r.right <= w && r.bottom <= h)
                assertEquals(minOf(w, h, 128).toFloat(), r.width, 0f)
                assertEquals(r.width, r.height, 0f)
            }
        }
    }

    @Test fun tinyImageAtFarEdgeFitsEntirelyInsideLens() {
        val image = LensRect(210f, 80f, 240f, 100f)
        assertEquals(LensPixels(0, 0, 900, 600), mangaLensTile(1f, 1f, image, 64f, 900, 600))
        assertEquals(.5f, mangaLensFocusFraction(-20f, 4f, .4f), 0f)
    }

    @Test fun tilesCoverLensAtEdgesAndGridBoundariesOfTallOriginal() {
        val image = LensRect(0f, -4000f, 320f, 24000f)
        for (u in listOf(0f, .05f, .25f, .5f, .99999f, 1f))
            for (v in listOf(0f, .001f, .48f, .5f, .99f, 1f)) {
                val tile = mangaLensTile(u, v, image, 64f, 1000, 87500)
                val proj = mangaLensProjection(u, v, image, 128f)
                val dst = proj.project(LensRect(tile.left / 1000f, tile.top / 87500f,
                    tile.right / 1000f, tile.bottom / 87500f))
                assertTrue(dst.left <= maxOf(proj.left, 0f) && dst.top <= maxOf(proj.top, 0f))
                assertTrue(dst.right >= minOf(proj.right, 128f) && dst.bottom >= minOf(proj.bottom, 128f))
            }
    }

    @Test fun originalSurveyTickSurvivesInsideLensWhenPageDecodeLostIt() {
        // 1600 px field sheet, 200 px preview. One-pixel staff graduations average out at 1:8.
        val original = ByteArray(1600 * 800) { i ->
            if (i / 1600 in 100 until 700 && i % 2 == 0) 0 else 255.toByte()
        }
        fun pixel(x: Int, y: Int) = original[y * 1600 + x].toInt() and 255
        val preview = ByteArray(200 * 100) { i ->
            val ox = i % 200 * 8
            val oy = i / 200 * 8
            ((0 until 8).sumOf { dy -> (0 until 8).sumOf { dx -> pixel(ox + dx, oy + dy) } } / 64).toByte()
        }
        val page = LensRect(0f, 0f, 200f, 100f)
        val projection = mangaLensProjection(.5f, .5f, page, 128f)
        val tile = mangaLensTile(.5f, .5f, page, 64f, 1600, 800)
        val dst = projection.project(LensRect(tile.left / 1600f, tile.top / 800f, tile.right / 1600f, tile.bottom / 800f))
        val samples = (32 until 96).map { x ->
            val previewX = (((x + .5f - projection.left) / projection.width) * 200).toInt()
            assertEquals(127, preview[50 * 200 + previewX].toInt())
            val sourceX = tile.left + (((x + .5f - dst.left) / dst.width) * (tile.right - tile.left)).toInt()
            val expectedX = ((x + .5 - 64) * 8 / 2.5 + 800).toInt()
            assertEquals(expectedX, sourceX)
            pixel(sourceX, 400)
        }
        assertTrue(samples.containsAll(listOf(0, 255)))
    }
}
