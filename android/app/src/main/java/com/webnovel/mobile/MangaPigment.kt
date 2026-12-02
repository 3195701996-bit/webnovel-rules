package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorMatrixColorFilter
import android.graphics.Paint
import android.graphics.PorterDuff
import android.graphics.PorterDuffXfermode
import android.graphics.Rect
import android.graphics.RectF
import android.os.Build
import android.graphics.drawable.BitmapDrawable
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.asAndroidColorFilter
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.painter.Painter
import coil.compose.AsyncImagePainter

internal enum class MangaPigment(val key: String, val label: String, vararg colors: Int) {
    Original("", "原图"),
    Cyanotype("cyanotype", "蓝晒", 0x08172f, 0x163962, 0x337b9f, 0x8dbcca, 0xf6f1df),
    Amber("amber", "琥珀", 0x211526, 0x60334b, 0xa3584a, 0xe0a261, 0xfff2cb),
    Jade("jade", "青玉", 0x10252c, 0x255549, 0x59916b, 0xadca9d, 0xf5f1da);

    private val base = Paint().apply { color = Color.BLACK or (colors.firstOrNull() ?: 0) }
    // At luminance L, stop i covers the previous stops with opacity clamp(4L - (i-1)).
    // Only one ramp is fractional at any L. The final mask restores the original alpha.
    private val ramps = colors.drop(1).mapIndexed { i, color ->
        Paint(Paint.FILTER_BITMAP_FLAG).apply {
            colorFilter = ColorMatrixColorFilter(floatArrayOf(
                0f, 0f, 0f, 0f, Color.red(color).toFloat(),
                0f, 0f, 0f, 0f, Color.green(color).toFloat(),
                0f, 0f, 0f, 0f, Color.blue(color).toFloat(),
                4f * .2126f, 4f * .7152f, 4f * .0722f, 0f, -255f * i,
            ))
        }
    }
    private val stopColors = colors.drop(1).map { Color.BLACK or it }
    private val mask = Paint(Paint.FILTER_BITMAP_FLAG).apply { xfermode = PorterDuffXfermode(PorterDuff.Mode.DST_IN) }

    fun draw(canvas: Canvas, bitmap: Bitmap, src: Rect?, dest: RectF, adjustments: Paint?) {
        if (this == Original) {
            canvas.drawBitmap(bitmap, src, dest, adjustments)
            return
        }
        // Bound transient drawing to the visible crop, even for long strips and zoomed pages.
        val visible = RectF(canvas.clipBounds)
        if (!visible.intersect(dest)) return
        val layer = canvas.saveLayer(visible, adjustments)
        try {
            canvas.drawRect(visible, base)
            for ((i, ramp) in ramps.withIndex()) {
                if (Build.VERSION.SDK_INT < 29) {
                    // Early HWUI can premultiply RGB by a matrix alpha above 1 before clamping.
                    // Use only the stored mask alpha to composite the exact opaque ink color.
                    val maskLayer = canvas.saveLayer(visible, null)
                    canvas.drawBitmap(bitmap, src, dest, ramp)
                    canvas.drawColor(stopColors[i], PorterDuff.Mode.SRC_IN)
                    canvas.restoreToCount(maskLayer)
                } else canvas.drawBitmap(bitmap, src, dest, ramp)
            }
            if (bitmap.hasAlpha()) canvas.drawBitmap(bitmap, src, dest, mask)
        } finally {
            canvas.restoreToCount(layer)
        }
    }
}

@Composable
internal fun pigmentPagePainter(state: AsyncImagePainter.State.Success, pigment: MangaPigment): Painter {
    if (pigment == MangaPigment.Original) return state.painter
    val bitmap = (state.result.drawable as? BitmapDrawable)?.bitmap ?: return state.painter
    return remember(state.painter, bitmap, pigment) {
        object : Painter() {
            private val adjustments = Paint(Paint.FILTER_BITMAP_FLAG)
            override fun applyColorFilter(colorFilter: ColorFilter?): Boolean {
                adjustments.colorFilter = colorFilter?.asAndroidColorFilter()
                return true
            }
            override val intrinsicSize: Size = state.painter.intrinsicSize
            override fun DrawScope.onDraw() {
                pigment.draw(drawContext.canvas.nativeCanvas, bitmap, null, RectF(0f, 0f, size.width, size.height), adjustments)
            }
        }
    }
}
