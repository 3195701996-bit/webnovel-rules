package com.webnovel.mobile

import org.junit.Assert.*
import org.junit.Test

class NovelSpeechPositionTest {
    private val lines = listOf("原名𠀀", "第二段原文")
    private val chapter = ChapterContent(2, "章名", true, lines.joinToString("\n"), 1, null, 2, url = "urn:section:2")
    private fun mark(source: List<String> = lines) =
        SpeechPosition.at("初版", chapter, speechRevision(source, emptySet()), 0, source.first())
    @Test fun survivesReopenAndReorderUsingOriginalText() {
        val position = SpeechPosition.decode(mark().encode())!!
        position.verify("初版", chapter.copy(index = 1, name = "新章名"), lines, emptySet())
        assertEquals(mark(), position)
        assertNull(SpeechPosition.decode("{broken"))
    }
    @Test fun repeatedImageMarkerUsesItsExactIndexAndRequiresTheOriginalChapterRevision() {
        val token = "〔插图 1〕"
        val source = listOf(token, "图册正文", token)
        val page = chapter.copy(revision = "原章修订", imageMarkers = setOf(token))
        val place = SpeechPosition.at("图册", page, speechRevision(source, page.imageMarkers), 2, token)
        val restored = SpeechPosition.decode(place.encode())!!
        assertEquals(token, restored.imageMarker)
        assertEquals(2, restored.paragraph)
        restored.verify("图册", page, source, page.imageMarkers)
        assertThrows(IllegalStateException::class.java) {
            restored.verify("图册", page.copy(revision = "新修订"), source, page.imageMarkers)
        }
    }

    @Test fun imageStopUsesCanonicalParagraphWhenTheDiskReaderFoldsRepeatedHeadings() {
        val marker = "〔插图 1〕"
        val raw = listOf(chapter.name, chapter.name, marker).joinToString("\n")
        val disk = chapter.copy(content = raw, diskSource = raw, revision = "disk", imageMarkers = setOf(marker))
        val canonical = disk.copy(diskSource = null, revision = disk.recapAddress!!.revision)
        val diskLines = listOf(marker)
        val engineLines = listOf(chapter.name, marker)
        val place = SpeechPosition.at("同版", disk, speechRevision(diskLines, disk.imageMarkers), 0, marker)
        assertEquals(1, place.paragraph)
        assertEquals(1, place.verify("同版", canonical, engineLines, canonical.imageMarkers))
        val fromEngine = SpeechPosition.at("同版", canonical, speechRevision(engineLines, canonical.imageMarkers), 1, marker)
        assertEquals(0, fromEngine.verify("同版", disk, diskLines, disk.imageMarkers))
    }

    @Test fun editionChangedBodyReplacedChapterAndDuplicateRequireReview() {
        fun refused(action: () -> Unit) = assertThrows(IllegalStateException::class.java, action)
        refused { mark().verify("再版", chapter, lines, emptySet()) }
        refused { mark().verify("初版", chapter.copy(url = "replacement"), lines, emptySet()) }
        refused { mark().verify("初版", chapter, lines + "校订", emptySet()) }
        refused { mark().verify("初版", chapter, lines, setOf(lines.first())) }
        val repeated = lines + lines.first()
        refused { mark(repeated).verify("初版", chapter, repeated, emptySet()) }
    }
}
