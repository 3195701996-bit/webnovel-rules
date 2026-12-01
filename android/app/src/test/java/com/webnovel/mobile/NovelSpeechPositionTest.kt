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
