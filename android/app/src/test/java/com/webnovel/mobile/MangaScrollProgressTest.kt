package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Test

class MangaScrollProgressTest {
    @Test fun finalShortImageOwnsProgressDespitePreviousPageBackfill() {
        // 1-based page 3 is fully visible, with 80px of page 2 above it.
        assertEquals(2, mangaScrollProgressSlot(3,1,80,650,0,800))
        // Extra room below the image can belong to chapter buttons, not another page.
        assertEquals(2, mangaScrollProgressSlot(3,1,80,650,0,1000))
    }

    @Test fun incompleteLastImageAndUnmeasuredPlaceholderDoNotAdvanceProgress() {
        assertEquals(1, mangaScrollProgressSlot(3,1,250,900,0,800))
        assertEquals(1, mangaScrollProgressSlot(3,1,-20,650,0,800))
        assertEquals(1, mangaScrollProgressSlot(3,1,80,80,0,800))
        assertEquals(1, mangaScrollProgressSlot(3,1,null,null,0,800))
    }

    @Test fun paddingAndChapterTailAreNotPageNumbers() {
        assertEquals(2, mangaScrollProgressSlot(3,1,-12,650,-12,800))
        assertEquals(2, mangaScrollProgressSlot(3,3,null,null,0,800))
        assertEquals(0, mangaScrollProgressSlot(0,0,null,null,0,800))
    }
}
