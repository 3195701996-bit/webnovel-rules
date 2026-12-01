package com.webnovel.mobile

import android.view.KeyEvent
import org.junit.Assert.*
import org.junit.Test

class MangaTurnSettingsTest {
    private fun MangaTurnSettings.at(x: Float, y: Float = 500f, paged: Boolean = true, rtl: Boolean = false) =
        tap(x, y, 1000f, 1000f, 1f, paged, rtl)

    @Test fun defaultsKeepPhysicalEdgesAndTheSmallCentralRectangle() {
        val s = MangaTurnSettings()
        assertEquals(ReaderKeyAction.NEXT_PAGE, s.at(950f))
        assertEquals(ReaderKeyAction.PREVIOUS_PAGE, s.at(950f, rtl = true))
        assertNull(s.at(950f, paged = false))
        assertEquals(ReaderKeyAction.MENU, s.at(500f))
        assertNull(s.at(551f))
        assertNull(s.at(500f, 552f))
        assertNull(s.at(380f))
    }

    @Test fun customZonesResizeWithTheCanvasAndCanDisableOneSide() {
        val s = MangaTurnSettings(MangaTapMode.Custom, MangaEdge.Next, MangaEdge.None, 20)
        for ((w,h) in listOf(320f to 640f, 960f to 400f)) {
            for (paged in listOf(false,true)) for (rtl in listOf(false,true)) {
                assertEquals(ReaderKeyAction.NEXT_PAGE, s.tap(w * .19f,h / 2,w,h,1f,paged,rtl))
                assertNull(s.tap(w * .21f,h / 2,w,h,1f,paged,rtl))
                assertNull(s.tap(w * .99f,h / 2,w,h,1f,paged,rtl))
                assertEquals(ReaderKeyAction.MENU, s.tap(w / 2,h / 2,w,h,1f,paged,rtl))
            }
        }
    }

    @Test fun swipeOnlyLeavesCenterAndKeyboardAvailable() {
        val s = MangaTurnSettings(mode = MangaTapMode.Swipe)
        assertNull(s.at(5f))
        assertNull(s.at(990f))
        assertEquals(ReaderKeyAction.MENU, s.at(500f))
        assertEquals(ReaderKeyAction.NEXT_PAGE, s.keyAction(KeyEvent.KEYCODE_PAGE_DOWN,true,false,false))
    }

    @Test fun rebindingReleasesTheOriginalKeyAndPreservesControllerNavigation() {
        val s = MangaTurnSettings(shortcuts = mapOf(MangaShortcut.Next to KeyEvent.KEYCODE_J,
            MangaShortcut.Previous to 0))
        assertNull(s.keyAction(KeyEvent.KEYCODE_PAGE_DOWN,true,false,false))
        assertNull(s.keyAction(KeyEvent.KEYCODE_PAGE_UP,true,false,false))
        assertEquals(ReaderKeyAction.NEXT_PAGE, s.keyAction(KeyEvent.KEYCODE_J,false,false,false))
        assertEquals(ReaderKeyAction.NEXT_PAGE, s.keyAction(KeyEvent.KEYCODE_DPAD_LEFT,true,true,true))
        assertEquals(ReaderKeyAction.MENU, s.keyAction(KeyEvent.KEYCODE_BUTTON_A,true,true,true))
        assertFalse(mangaBindableKey(KeyEvent.KEYCODE_BACK))
        assertFalse(mangaBindableKey(KeyEvent.KEYCODE_ENTER))
        assertTrue(mangaBindableKey(KeyEvent.KEYCODE_BUTTON_X))
    }
}
