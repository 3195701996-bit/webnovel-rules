package com.webnovel.mobile

import java.net.URLEncoder

internal enum class EinkFormat(val extension: String, val mimeType: String) {
    CBZ("cbz", "application/vnd.comicbook+zip"),
    EPUB("epub", "application/epub+zip"),
}

internal data class EinkResolution(val width: Int, val height: Int) {
    val label get() = "$width × $height"
}

internal val einkDefault = EinkResolution(1072, 1448)
internal val einkPresets = listOf(einkDefault, EinkResolution(758, 1024), EinkResolution(1264, 1680),
    EinkResolution(1404, 1872))
internal val einkPalettes = mapOf("gray16" to "16 级灰度", "gray4" to "4 级灰度", "color" to "彩色")
internal val einkDirections = mapOf("auto" to "原书", "rtl" to "右至左", "ltr" to "左至右")
internal val einkPixels = 320..4096

internal data class EinkExportOptions(
    val width: Int = einkDefault.width,
    val height: Int = einkDefault.height,
    val palette: String = "gray16",
    val format: EinkFormat = EinkFormat.CBZ,
    val direction: String = "auto",
) {
    fun suffix(chapterId: String?): String {
        require(width in einkPixels && height in einkPixels)
        require(palette in einkPalettes && direction in einkDirections)
        return buildString {
            append("/eink-export?width=$width&height=$height&palette=$palette")
            append("&format=${format.extension}&direction=$direction")
            if (chapterId != null) append("&chapter_id=" + URLEncoder.encode(chapterId, "UTF-8"))
        }
    }
}
