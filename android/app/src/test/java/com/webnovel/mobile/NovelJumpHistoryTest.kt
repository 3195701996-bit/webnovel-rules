package com.webnovel.mobile

import org.junit.Assert.*
import org.junit.Test

class NovelJumpHistoryTest {
    private fun point(chapter: Int, paragraph: Int = 0, character: Int = 0): NovelJumpPoint {
        val anchor = PublicationAnchor(chapter, "local:survey:$chapter", "edition-$chapter", paragraph)
        return NovelJumpPoint(PublicationPosition(anchor, character), "同名测绘记录")
    }

    @Test fun backForwardAndBranchingReturnToTheLineActuallyLeft() {
        val path = NovelJumpHistory()
        val a = point(1, 4, 11)
        val b = point(2)
        val laterB = point(2, 7, 13)
        val c = point(3)
        path.record(a, b)
        path.record(laterB, c)
        assertEquals(listOf(a, laterB, c), path.entries)
        assertTrue(path.move(1, laterB, c, laterB))
        assertTrue(path.move(0, a, laterB, a))
        assertTrue(path.move(1, laterB, a, laterB))
        path.record(laterB, point(4))
        assertEquals(listOf(a, laterB, point(4)), path.entries)
        assertEquals(2, path.cursor)
        assertFalse(path.move(2, c, point(4), c))
    }

    @Test fun acceptsRenumberedChapterButRejectsWrongTextAndLateCallbacks() {
        val path = NovelJumpHistory()
        val a = point(1, 3, 12)
        val b = point(2)
        val renamed = a.copy(position = a.position.copy(anchor = a.position.anchor.copy(index = 4)), title = "复核")
        path.record(a, b)
        for (stale in listOf(point(4, 3, 12), point(1, 3, 13),
            a.copy(position = a.position.copy(anchor = a.position.anchor.copy(revision = "rewritten"))))) {
            assertFalse(path.move(0, a, b, stale))
            assertEquals(1, path.cursor)
        }
        assertTrue(path.move(0, a, b, renamed))
        assertEquals(renamed, path.entries[0])
        assertFalse(path.move(1, a, renamed, b))
        path.record(renamed, a)
        assertEquals(listOf(renamed, b), path.entries)
    }

    @Test fun readersCanDistinguishTwoHitsInTheSameParagraph() {
        val page = ChapterContent(1, "测线", true, "测线\n\n𠮷野港", null, null, 1)
        val position = point(1, 0).position
        assertSame(page.paragraphs, page.paragraphs)
        assertEquals(2, page.jumpPoint(position.copy(character = 2)).characterNumber)
        assertEquals(3, page.jumpPoint(position.copy(character = 3)).characterNumber)
    }

    @Test fun explicitlyPickingANonAdjacentStopWorksAndOldVisitsAreBounded() {
        val path = NovelJumpHistory()
        for (i in 1..55) path.record(point(i), point(i + 1))
        assertEquals(50, path.entries.size)
        val earliest = point(7)
        assertEquals(earliest, path.entries.first())
        assertTrue(path.move(0, earliest, point(56, 2), earliest))
        assertEquals(point(56, 2), path.entries.last())
        assertEquals(0, path.cursor)
        assertTrue(NovelJumpHistory().entries.isEmpty())
    }
}
