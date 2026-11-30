package com.webnovel.mobile

import java.net.URI
import java.net.URLDecoder
import org.junit.Assert.*
import org.junit.Test

class MangaEinkExportTest {
    private fun query(options: EinkExportOptions, chapterId: String? = null): Map<String, String> {
        val uri = URI(options.suffix(chapterId))
        assertEquals("/eink-export", uri.path)
        assertNull(uri.fragment)
        return uri.rawQuery.split("&").associate { part ->
            part.substringBefore("=") to URLDecoder.decode(part.substringAfter("="), "UTF-8")
        }
    }

    @Test fun wholeBookUsesAllFiveDefaultsAndOmitsChapterId() {
        assertEquals(mapOf("width" to "1072", "height" to "1448", "palette" to "gray16",
            "format" to "cbz", "direction" to "auto"), query(EinkExportOptions()))
    }

    @Test fun selectedDiskIdentityRoundTripsAsOneParameterInBothFormats() {
        val id = "测站 A+B&段=%2F#01"
        for (format in EinkFormat.entries) {
            for (palette in einkPalettes.keys) {
                for (direction in einkDirections.keys) {
                    val request = EinkExportOptions(320, 4096, palette, format, direction)
                    assertEquals(mapOf("width" to "320", "height" to "4096", "palette" to palette,
                        "format" to format.extension, "direction" to direction, "chapter_id" to id),
                        query(request, id))
                }
            }
        }
    }

    @Test fun resolutionBoundsAreInclusiveOnBothAxes() {
        for (value in listOf(319, 4097)) {
            assertThrows(IllegalArgumentException::class.java) { EinkExportOptions(width = value).suffix(null) }
            assertThrows(IllegalArgumentException::class.java) { EinkExportOptions(height = value).suffix(null) }
        }
        val request = query(EinkExportOptions(4096, 320))
        assertEquals("4096", request["width"])
        assertEquals("320", request["height"])
        for (preset in einkPresets) {
            val fields = query(EinkExportOptions(preset.width, preset.height))
            assertEquals(preset.width.toString(), fields["width"])
            assertEquals(preset.height.toString(), fields["height"])
        }
    }

    @Test fun pickerTypesAndOptionsMatchTheApi() {
        assertEquals(setOf("gray16", "gray4", "color"), einkPalettes.keys)
        assertEquals(setOf("auto", "rtl", "ltr"), einkDirections.keys)
        assertEquals(mapOf("cbz" to "application/vnd.comicbook+zip", "epub" to "application/epub+zip"),
            EinkFormat.entries.associate { it.extension to it.mimeType })
        assertThrows(IllegalArgumentException::class.java) { EinkExportOptions(palette = "gray").suffix(null) }
        assertThrows(IllegalArgumentException::class.java) { EinkExportOptions(direction = "").suffix(null) }
    }
}
