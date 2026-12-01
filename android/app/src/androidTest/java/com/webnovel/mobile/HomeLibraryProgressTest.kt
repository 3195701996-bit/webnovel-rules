package com.webnovel.mobile

import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.util.UUID

class HomeLibraryProgressTest {
    @Test fun reopenedQueueRetainsEachBookAndNewerScrollSurvivesAnOlderAcknowledgement() = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val database = "home-progress-test-" + UUID.randomUUID()
        var queue = HomeLibraryProgress(ctx, database)
        fun record(account: String, book: String, page: Int) {
            val row = JSONObject().put("chapter_id", book).put("chapter_label", book).put("pos", "$book P$page")
            queue.fromDisk("$account~series", 0, row, "Fixture")
        }
        val delivered = mutableListOf<String>()
        var failing = true
        val gateway = object : MangaSearchGateway {
            override suspend fun httpText(port: Int, path: String, auth: Boolean) = error("Unexpected read")
            override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int, onEvent: (JSONObject) -> Unit): Int = error("Unexpected stream")
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                assertEquals("/api/manga/history", path)
                val row = JSONObject(requireNotNull(json))
                val account = row.getString("comic_id").substringBefore('~')
                if (failing && account == "a") return HttpText(503, "{}")
                if (account == "a" && row.getString("pos") == "one P2") record("a", "one", 3)
                delivered.add(account + ":" + row.getString("pos"))
                return HttpText(200, """{"ok":true}""")
            }
        }
        try {
            record("a", "one", 1)
            record("a", "one", 2)
            record("a", "two", 4)
            record("b", "one", 5)
            queue.close()
            queue = HomeLibraryProgress(ctx, database)
            queue.handoff(gateway, 0)
            assertEquals(listOf("b:one P5"), delivered)
            assertEquals(2, queue.count("a"))
            failing = false
            queue.handoff(gateway, 0, "a")
            assertEquals(1, queue.count("a"))
            queue.handoff(gateway, 0)
            queue.handoff(gateway, 0)
            assertEquals(listOf("b:one P5", "a:one P2", "a:two P4", "a:one P3"), delivered)
            assertEquals(0, queue.count("a"))
        } finally { queue.close(); ctx.deleteDatabase(database) }
    }
}
