package com.webnovel.mobile

import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.roundToInt

/** All placement uses viewport pixels. Only normalized image coordinates cross decoder boundaries. */
internal data class LensRect(val left: Float, val top: Float, val right: Float, val bottom: Float) {
    val width get() = right - left
    val height get() = bottom - top

    fun contains(x: Float, y: Float) = x >= left && x < right && y >= top && y < bottom

    fun project(part: LensRect) = LensRect(left + part.left * width, top + part.top * height,
        left + part.right * width, top + part.bottom * height)

}

internal fun mangaLensImageRect(slot: LensRect, imageWidth: Int, imageHeight: Int, fit: Boolean): LensRect {
    val scale = if (fit) minOf(slot.width / imageWidth, slot.height / imageHeight) else slot.width / imageWidth
    val w = scale * imageWidth
    val h = scale * imageHeight
    // Compose's centered painter aligns the rounded scaled size inside the measured slot.
    val x = slot.left + ((slot.width.roundToInt() - w.roundToInt()) / 2f).roundToInt()
    val y = slot.top + ((slot.height.roundToInt() - h.roundToInt()) / 2f).roundToInt()
    return LensRect(x, y, x + w, y + h)
}

internal fun mangaLensFocusFraction(coordinate: Float, start: Float, extent: Float): Float {
    val halfPixel = minOf(.5f / extent, .5f)
    return ((coordinate - start) / extent).coerceIn(halfPixel, 1f - halfPixel)
}

internal const val MANGA_LENS_ZOOM = 2.5f

/** Destination of the entire image relative to the lens surface. Drawing clips it to the circle. */
internal fun mangaLensProjection(u: Float, v: Float, image: LensRect, diameter: Float): LensRect {
    val w = image.width * MANGA_LENS_ZOOM
    val h = image.height * MANGA_LENS_ZOOM
    val x = diameter / 2f - u * w
    val y = diameter / 2f - v * h
    return LensRect(x, y, x + w, y + h)
}

internal fun mangaLensWindow(x: Float, y: Float, width: Int, height: Int, diameter: Int, gap: Float): LensRect {
    val side = minOf(width, height, diameter).coerceAtLeast(1)
    val left = (x - side / 2f).roundToInt().coerceIn(0, width - side)
    val top = (if (y >= side + gap) y - side - gap else y + gap).roundToInt().coerceIn(0, height - side)
    return LensRect(left.toFloat(), top.toFloat(), (left + side).toFloat(), (top + side).toFloat())
}

internal data class LensPixels(val left: Int, val top: Int, val right: Int, val bottom: Int)

/** A buffered tile covers the whole lens while its focus moves within the same grid cell. */
internal fun mangaLensTile(u: Float, v: Float, image: LensRect, radius: Float, w: Int, h: Int): LensPixels {
    fun edges(t: Float, displayed: Float, source: Int): Pair<Int, Int> {
        val cell = 2f * radius / MANGA_LENS_ZOOM / displayed
        if (cell >= 1f) return 0 to source
        val start = floor(t.coerceIn(0f, 1f) / cell) * cell
        val lo = floor((start - cell / 2f) * source).toInt().coerceIn(0, source - 1)
        val hi = ceil((start + 1.5f * cell) * source).toInt().coerceIn(lo + 1, source)
        return lo to hi
    }
    val (left, right) = edges(u, image.width, w)
    val (top, bottom) = edges(v, image.height, h)
    return LensPixels(left, top, right, bottom)
}
