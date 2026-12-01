package com.webnovel.mobile

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test

class MangaHistoryPageTest {
    @Test fun pageMarkersInTitlesAndLegacyPadding() {
        val position = "合订 P90 卷 p002 "
        assertEquals(2, EngineData.pageFromPos(position))
        assertEquals(1, EngineData.pageFromPos("合订 P90 卷"))
        val saved = MangaShortcutPosition.from(JSONObject().put("pos", position))
        assertEquals("合订 P90 卷", saved.label)
        assertEquals(2, saved.page)
    }
}
