package com.webnovel.mobile

import android.graphics.Bitmap
import android.os.Build
import android.graphics.drawable.BitmapDrawable
import android.graphics.drawable.Drawable

internal enum class MangaPageBackground(val label: String, val fixedArgb: Int? = null) {
    Default("默认"),
    Black("黑色", 0xff000000.toInt()),
    Gray("灰色", 0xff555555.toInt()),
    Adaptive("按页自适应"),
}

/** Sample the displayed software bitmap in place, with equal weight on each edge. */
internal fun mangaEdgeArgb(drawable: Drawable): Int? {
    val bitmap = (drawable as? BitmapDrawable)?.bitmap ?: return null
    if (bitmap.isRecycled || (Build.VERSION.SDK_INT >= 26 && bitmap.config == Bitmap.Config.HARDWARE)) return null
    return mangaEdgeArgb(bitmap.width, bitmap.height, bitmap::getPixel)
}

internal inline fun mangaEdgeArgb(width: Int, height: Int, pixel: (Int, Int) -> Int): Int? {
    if (width <= 0 || height <= 0) return null
    var count = 0
    var red = 0
    var green = 0
    var blue = 0
    for (step in 0 until 8) {
        val x = ((2L * step + 1) * width / 16).toInt()
        val y = ((2L * step + 1) * height / 16).toInt()
        for (edge in 0 until 4) {
            val argb = when (edge) {
                0 -> pixel(x, 0)
                1 -> pixel(x, height - 1)
                2 -> pixel(0, y)
                else -> pixel(width - 1, y)
            }
            if ((argb ushr 24) < 192) continue
            red += (argb ushr 16) and 255
            green += (argb ushr 8) and 255
            blue += argb and 255
            count++
        }
    }
    if (count < 16) return null
    return (255 shl 24) or (((red + count / 2) / count) shl 16) or
        (((green + count / 2) / count) shl 8) or ((blue + count / 2) / count)
}
