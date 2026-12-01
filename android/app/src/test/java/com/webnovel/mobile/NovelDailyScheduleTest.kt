package com.webnovel.mobile

import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.time.LocalDate

class NovelDailyScheduleTest {
    private val day = "2026-12-01"
    private val book = "/api/books/survey-manual"
    private val path = "$book/daily-plan/schedule"
    private val revision = "v 7/+=&章"
    private val block = "📐工程测量记录。"
    private val paragraph = block.repeat(300)
    private val wire = Wire()
    private val api = DailyScheduleApi(wire, 1, book, day)

    private class Wire : MangaSearchGateway {
        private data class Expected(val path: String, val command: JSONObject?, val reply: HttpText)
        private val queue = ArrayDeque<Expected>()
        fun expect(path: String, data: JSONObject, command: JSONObject? = null, status: Int = 200) {
            queue.addLast(Expected(path, command, HttpText(status, data.toString())))
        }
        fun done() = assertTrue("Missing requests: ${queue.size}", queue.isEmpty())
        private fun request(path: String, body: String?, auth: Boolean): HttpText {
            assertTrue(auth)
            val expected = queue.removeFirst()
            assertEquals(expected.path, path)
            assertEquals(expected.command?.toMap(), body?.let { JSONObject(it).toMap() })
            return expected.reply
        }
        override suspend fun httpText(port: Int, path: String, auth: Boolean) = request(path, null, auth)
        override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean) = request(path, json!!, auth)
        override suspend fun httpDelete(port: Int, path: String, auth: Boolean): HttpText = error("Unexpected DELETE")
        override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int, onEvent: (JSONObject) -> Unit): Int =
            error("Unexpected stream")
    }

    private fun anchor(at: Int): JSONObject {
        val start = paragraph.offsetByCodePoints(0, at)
        return JSONObject().put("index", 1).put("title", "工程测量记录").put("url", "survey/ch1")
            .put("revision", "chapter v1").put("paragraph", 0).put("start", at)
            .put("quote", paragraph.substring(start, paragraph.offsetByCodePoints(start, 1))).put("before", "").put("after", "")
    }
    private fun portion(number: Int) = JSONObject().put("number", number).put("chars", 100)
        .put("start", anchor((number - 1) * 100)).put("end", anchor(number * 100 - 1))
    private fun resolved(anchor: JSONObject) = JSONObject().put("count", 1).put("items", JSONArray().put(anchor))
        .put("chapter", JSONObject().put("index", 1).put("name", "工程测量记录").put("url", "survey/ch1")
            .put("revision", "chapter v1").put("downloaded", true).put("total", 1)
            .put("skip_title", true).put("content", "工程测量记录\n\n$paragraph"))

    private fun response(
        page: Int = 1, read: Set<Int> = emptySet(), status: String = "active", selection: Int? = null,
        dates: Map<Int, String> = emptyMap(), token: String = revision,
    ): JSONObject {
        val all = 1..23
        fun due(n: Int) = dates[n] ?: LocalDate.of(2026, 11, 10).plusDays(n - 1L).toString()
        val first = all.firstOrNull { it !in read }
        val rows = JSONArray()
        for (n in all.drop((page - 1) * 20).take(20)) {
            rows.put(JSONObject().put("number", n).put("chars", 100).put("due_on", due(n)).put("read", n in read)
                .put("available", n in read || status == "active" && due(n) <= day))
        }
        return JSONObject().put("revision", token).put("status", status).put("total", 23).put("read_count", read.size)
            .put("first_unread", first ?: JSONObject.NULL).put("next_on", first?.let { due(it) } ?: JSONObject.NULL)
            .put("due_count", all.count { it !in read && due(it) <= day && status == "active" })
            .put("page", page).put("pages", 2).put("items", rows).put("portion", selection?.let(::portion) ?: JSONObject.NULL)
    }
    private fun selectionPath(page: Int, n: Int) = "$path?day=$day&page=$page&number=$n&revision=v+7%2F%2B%3D%26%E7%AB%A0"
    private fun command(action: String, page: Int) =
        JSONObject().put("action", action).put("day", day).put("revision", revision).put("page", page)

    @Test fun defaultPageUsesEarliestUnreadAndExplicitPageKeepsBookWideBacklog() = runBlocking {
        val older = (1..20).toSet()
        wire.expect("$path?day=$day", response(page = 2, read = older))
        val current = api.list()
        assertEquals(listOf(21, 22, 23), current.items.map { it.number })
        assertEquals(listOf(true, true, false), current.items.map { it.available })
        assertEquals(21, current.firstUnread)
        assertEquals("2026-11-30", current.nextOn)
        wire.expect("$path?day=$day&page=1", response(read = older))
        val previous = api.list(1)
        assertTrue(previous.items.all { it.read && it.available })
        assertEquals(2, previous.dueCount)
        wire.expect("$path?day=$day&page=3", response(page = 2, read = older, token = "shorter-plan"))
        assertEquals(2, api.list(3).page)
        assertTrue(runCatching { api.inspect(current, 23) }.exceptionOrNull() is IllegalStateException)
        wire.done()
    }

    @Test fun readOlderBoundariesAtOriginalUnicodeOffsetsWhenPausedOrFinished() = runBlocking {
        for (status in listOf("paused", "done")) {
            val read = if (status == "paused") setOf(2) else (1..23).toSet()
            val summary = response(read = read, status = status).apply {
                // A completed row from an older plan may have no recorded delivery date.
                getJSONArray("items").getJSONObject(1).put("due_on", JSONObject.NULL)
            }
            wire.expect("$path?day=$day", summary)
            val list = api.list()
            assertFalse(list.canRewind)
            assertNull(list.items[1].dueOn)
            if (status == "paused") {
                assertFalse(list.items.first().available)
                assertTrue(runCatching { api.inspect(list, 1) }.exceptionOrNull() is IllegalStateException)
            } else {
                assertNull(list.firstUnread)
                assertNull(list.nextOn)
            }
            val detail = response(read = read, status = status, selection = 2).apply {
                getJSONArray("items").getJSONObject(1).put("due_on", JSONObject.NULL)
            }
            wire.expect(selectionPath(1, 2), detail)
            val selected = api.inspect(list, 2)
            for (end in listOf(false, true)) {
                val at = if (end) 199 else 100
                wire.expect(selectionPath(1, 2), detail)
                val anchor = anchor(at)
                wire.expect("$book/locations/resolve", resolved(anchor), JSONObject().put("read", true).put("anchor", anchor))
                val (chapter, target) = api.read(selected, end)
                assertEquals(paragraph, chapter.paragraphs.single())
                assertEquals(paragraph.offsetByCodePoints(0, at), target.character)
                assertEquals(anchor.getString("quote"), target.quote)
            }
        }
        wire.done()
    }

    @Test fun explicitMarkUsesVisibleRevisionAndPreservesNonContiguousReadSetOnReread() = runBlocking {
        wire.expect("$path?day=$day&page=2", response(page = 2))
        val list = api.list(2)
        wire.expect(selectionPath(2, 21), response(page = 2, selection = 21))
        val selected = api.inspect(list, 21)
        val marked = response(page = 2, read = setOf(21), token = "after-mark")
        wire.expect(path, marked, command("mark_read", 2).put("number", 21))
        val result = api.markRead(selected)
        assertNull(result.portion)
        assertEquals(1, result.readCount)
        assertEquals(1, result.firstUnread)
        assertEquals(21, result.dueCount)
        val inspect = "$path?day=$day&page=2&number=21&revision=after-mark"
        wire.expect(inspect, response(page = 2, read = setOf(21), token = "after-mark", selection = 21))
        val reread = api.inspect(result, 21)
        wire.expect(path, marked, command("mark_read", 2).put("number", 21).put("revision", "after-mark"))
        assertEquals(result, api.markRead(reread))
        wire.done()
    }

    @Test fun rewindAllowsOnePendingValidatesLocalDateAndDisplaysServerDates() = runBlocking {
        val read = (1..23).toSet() - 17
        wire.expect("$path?day=$day", response(read = read))
        val list = api.list()
        assertTrue(list.canRewind)
        for (invalid in listOf("2026-11-30", "2027-02-29", "12/03/2026")) {
            assertTrue(runCatching { api.rewind(list, invalid) }.exceptionOrNull() is IllegalArgumentException)
        }
        var snapshot = list
        for (date in listOf(day, "2026-12-02")) {
            wire.expect(path, response(read = read, dates = mapOf(17 to date), token = "after-$date"),
                command("rewind", 1).put("start_on", date).put("revision", snapshot.revision))
            val result = api.rewind(snapshot, date)
            snapshot = result
            assertEquals(date, result.nextOn)
            assertEquals(date == day, result.items.single { it.number == 17 }.available)
            assertEquals(list.items.filter { it.read }, result.items.filter { it.read })
        }
        wire.done()
    }

    @Test fun staleSelectionsCommandsAndRelocatedExcerptsNeverAuthorizeLandingOrReplay() = runBlocking {
        wire.expect("$path?day=$day", response())
        val list = api.list()
        val selectedPath = selectionPath(1, 2)
        val detail = response(selection = 2)
        wire.expect(selectedPath, detail)
        val selected = api.inspect(list, 2)
        for (code in listOf("conflict", "locked", "edition_changed")) {
            val stale = JSONObject().put("code", code).put("error", code)
            wire.expect(selectedPath, stale, status = 409)
            assertEquals(code, runCatching { api.read(selected, true) }.exceptionOrNull()?.message)
            wire.expect(path, stale, command("mark_read", 1).put("number", 2), status = 409)
            assertEquals(code, runCatching { api.markRead(selected) }.exceptionOrNull()?.message)
        }
        wire.expect(selectedPath, response(selection = 2, token = "replaced"))
        assertTrue(runCatching { api.read(selected, false) }.exceptionOrNull() is ScheduleChanged)
        wire.expect(selectedPath, detail)
        // The same quote occurs one full repeated block earlier, within the same paragraph and edition.
        val earlier = 100 - block.codePointCount(0, block.length)
        assertEquals(anchor(100).getString("quote"), anchor(earlier).getString("quote"))
        wire.expect("$book/locations/resolve", resolved(anchor(earlier)), JSONObject().put("read", true).put("anchor", anchor(100)))
        assertTrue(runCatching { api.read(selected, false) }.exceptionOrNull() is ScheduleChanged)
        wire.done()
    }

    @Test fun invalidPageWrongPortionAndUnlockedFutureRowAreRejected() = runBlocking {
        for (bad in listOf(response(page = 2), response().put("due_count", 24),
            response().apply { getJSONArray("items").getJSONObject(0).put("due_on", "2026-12-02") },
            response().apply { getJSONArray("items").remove(2) })) {
            wire.expect("$path?day=$day", bad)
            assertTrue(runCatching { api.list() }.exceptionOrNull() is IllegalStateException)
        }
        wire.expect("$path?day=$day", response())
        val list = api.list()
        for (bad in listOf(response(selection = 1), response(), response(selection = 2).apply {
            getJSONObject("portion").getJSONObject("end").put("revision", "other-edition")
        })) {
            wire.expect(selectionPath(1, 2), bad)
            assertTrue(runCatching { api.inspect(list, 2) }.exceptionOrNull() is IllegalStateException)
        }
        wire.done()
    }

    @Test fun originalPlanKeepsContiguousProgressWhenScheduleContainsLaterReadRows() = runBlocking {
        wire.expect("$path?day=$day", response(read = setOf(1, 4, 5)))
        val schedule = api.list()
        val plan = JSONObject().put("status", "active").put("revision", revision).put("total", 23)
            .put("completed", 1).put("target_chars", 100).put("ready_on", day).put("available", true)
            .put("portion", portion(2))
        val reply = HttpText(200, JSONObject().put("eligible", true).put("plan", plan).toString())
        val current = reply.dailyPlanView(day) as DailyPlanView.Current
        assertEquals(3, schedule.readCount)
        assertEquals(1, current.completed)
        assertEquals(schedule.firstUnread, current.portion?.number)
        assertEquals(schedule.revision, current.revision)
        wire.done()
        assertEquals(revision, current.command(DailyPlanAction.Complete, day).getString("revision"))
    }
}
