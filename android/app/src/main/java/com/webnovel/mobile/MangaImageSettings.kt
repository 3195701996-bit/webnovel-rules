package com.webnovel.mobile

internal data class MangaImageSettings(
    val contrast: Int = 100,
    val saturation: Int = 100,
    val inverted: Boolean = false,
) {
    companion object {
        val contrastRange = 50..200
        val saturationRange = 0..200
        val Default = MangaImageSettings()
    }

    fun bounded() = copy(contrast = contrast.coerceIn(contrastRange), saturation = saturation.coerceIn(saturationRange))

    /** Android's 4×5 RGBA matrix. Keep the original painter when no adjustment is active. */
    fun colorMatrix(): FloatArray? {
        val settings = bounded()
        if (settings == Default) return null
        val c = settings.contrast / 100f
        val s = settings.saturation / 100f
        // Blend RGB with luminance, scale about middle gray, then optionally invert RGB.
        val scale = if (inverted) -c else c
        val offset = 127.5f * (1f - scale)
        val r = 0.213f * (1f - s) * scale
        val g = 0.715f * (1f - s) * scale
        val b = 0.072f * (1f - s) * scale
        val diagonal = s * scale
        return floatArrayOf(
            r + diagonal, g, b, 0f, offset,
            r, g + diagonal, b, 0f, offset,
            r, g, b + diagonal, 0f, offset,
            0f, 0f, 0f, 1f, 0f,
        )
    }
}
