package com.webnovel.mobile

import org.junit.Assert.*
import org.junit.Test

class RecentReadingWidgetTest {
    @Test fun progressBurstHasOnePendingPassAndRetainsLastWriteDuringRendering() {
        val queued = ArrayDeque<Runnable>()
        val gate = WidgetRefreshGate(queued::addLast)
        val rendered = mutableListOf<Int>()
        var position = 0
        fun write() {
            position++
            gate.request { rendered += position }
        }
        gate.request {
            rendered += position
            repeat(1200) { write() }
            assertEquals(1, queued.size)
        }
        repeat(1200) { write() }
        assertEquals(1, queued.size)
        queued.removeFirst().run()
        queued.removeFirst().run()
        assertTrue(queued.isEmpty())
        assertEquals(listOf(1200, 2400), rendered)
    }

    @Test fun successfulMutationRoutesMatchRealReadersAndShelfRemoval() {
        val edits = listOf("POST" to "/api/books/survey/progress", "POST" to "/api/manga/history",
            "DELETE" to "/api/books/survey", "DELETE" to "/api/manga/library/source/comic",
            "DELETE" to "/api/manga/source/comic/downloads", "POST" to "/api/manga/source/comic/chapters/delete")
        for ((method, path) in edits) assertTrue(path, RecentReadingWidget.affectsReading(method, path))
        for ((method, path) in listOf("GET" to "/api/books/survey/progress", "DELETE" to "/api/book/survey",
            "DELETE" to "/api/books/survey/bookmarks/an-id", "POST" to "/api/manga/source/comic/download")) {
            assertFalse(path, RecentReadingWidget.affectsReading(method, path))
        }
    }
}
