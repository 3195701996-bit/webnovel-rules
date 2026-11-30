package com.webnovel.mobile

import android.view.KeyEvent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MangaReaderKeyNavigationTest {
    @Test
    fun controllerBackAndExplicitChapterActionsAreIndependentOfLayout() {
        for (paged in listOf(false, true)) {
            for (rtl in listOf(false, true)) {
                fun action(code: Int) = readerKeyAction(code, paged, rtl, controller = true)
                assertEquals(ReaderKeyAction.BACK, action(KeyEvent.KEYCODE_BUTTON_B))
                assertEquals(ReaderKeyAction.BACK, action(KeyEvent.KEYCODE_BACK))
                assertEquals(ReaderKeyAction.PREVIOUS_CHAPTER, action(KeyEvent.KEYCODE_BUTTON_L1))
                assertEquals(ReaderKeyAction.NEXT_CHAPTER, action(KeyEvent.KEYCODE_BUTTON_R1))
                assertEquals(ReaderKeyAction.NEXT_PAGE, action(KeyEvent.KEYCODE_DPAD_DOWN))
                assertEquals(if (paged && rtl) ReaderKeyAction.NEXT_PAGE else ReaderKeyAction.PREVIOUS_PAGE,
                    action(KeyEvent.KEYCODE_DPAD_LEFT))
            }
        }
        assertNull(readerKeyAction(KeyEvent.KEYCODE_BACK, paged = true))
    }

    @Test
    fun widePagesKeepTheirOwnScreenAndPhysicalArrowsFollowTheBook() {
        assertEquals(listOf(0..0, 1..1, 2..3, 4..4, 5..6), mangaSpreads(7, true, setOf(1, 4)))
        assertEquals(listOf(0..0, 1..1, 2..2), mangaSpreads(3, false, setOf(1)))
        assertEquals(ReaderKeyAction.NEXT_PAGE, readerKeyAction(android.view.KeyEvent.KEYCODE_DPAD_LEFT, true, true))
        assertEquals(ReaderKeyAction.PREVIOUS_PAGE, readerKeyAction(android.view.KeyEvent.KEYCODE_DPAD_RIGHT, true, true))
        assertEquals(ReaderKeyAction.NEXT_PAGE, readerKeyAction(android.view.KeyEvent.KEYCODE_PAGE_DOWN, true, true))
    }

    @Test
    fun pagingKeysFollowTheActiveReadingDirection() {
        assertEquals(
            ReaderKeyAction.PREVIOUS_PAGE,
            readerKeyAction(KeyEvent.KEYCODE_DPAD_LEFT, paged = true),
        )
        assertEquals(
            ReaderKeyAction.NEXT_PAGE,
            readerKeyAction(KeyEvent.KEYCODE_DPAD_RIGHT, paged = true),
        )
        assertNull(readerKeyAction(KeyEvent.KEYCODE_DPAD_LEFT, paged = false))
        assertNull(readerKeyAction(KeyEvent.KEYCODE_DPAD_RIGHT, paged = false))
    }

    @Test
    fun pageAndChapterKeysWorkInEitherReadingMode() {
        for (paged in listOf(false, true)) {
            assertEquals(
                ReaderKeyAction.PREVIOUS_PAGE,
                readerKeyAction(KeyEvent.KEYCODE_PAGE_UP, paged),
            )
            assertEquals(
                ReaderKeyAction.NEXT_PAGE,
                readerKeyAction(KeyEvent.KEYCODE_PAGE_DOWN, paged),
            )
            assertEquals(
                ReaderKeyAction.PREVIOUS_CHAPTER,
                readerKeyAction(KeyEvent.KEYCODE_MOVE_HOME, paged),
            )
            assertEquals(
                ReaderKeyAction.NEXT_CHAPTER,
                readerKeyAction(KeyEvent.KEYCODE_MOVE_END, paged),
            )
        }
    }

    @Test
    fun dpadVerticalKeysScrollContinuousReadingOnly() {
        assertEquals(
            ReaderKeyAction.PREVIOUS_PAGE,
            readerKeyAction(KeyEvent.KEYCODE_DPAD_UP, paged = false),
        )
        assertEquals(
            ReaderKeyAction.NEXT_PAGE,
            readerKeyAction(KeyEvent.KEYCODE_DPAD_DOWN, paged = false),
        )
        assertNull(readerKeyAction(KeyEvent.KEYCODE_DPAD_UP, paged = true))
        assertNull(readerKeyAction(KeyEvent.KEYCODE_DPAD_DOWN, paged = true))
    }
}
