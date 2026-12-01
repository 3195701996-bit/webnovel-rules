package com.webnovel.mobile

import android.net.Uri
import android.os.Process
import androidx.compose.ui.test.*
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.net.URLEncoder
import java.util.UUID

/** #135. Run tools/android_daily_schedule_restart.sh to cross an actual app + engine process stop. */
@RunWith(AndroidJUnit4::class)
internal class NovelDailyScheduleUiTest : DailyPlanReaderHarness() {
    private val path = "/daily-plan/schedule"
    private fun schedule(date: String = today, page: Int = 1) = get("$path?day=$date&page=$page")
    private fun items(page: JSONObject): List<JSONObject> = page.getJSONArray("items").let { rows ->
        List(rows.length()) { rows.getJSONObject(it) }
    }

    private fun portion(number: Int): JSONObject {
        val page = (number - 1) / 20 + 1
        val rev = schedule(page = page).getString("revision")
        val encoded = URLEncoder.encode(rev, "UTF-8")
        val data = get("$path?day=$today&page=$page&number=$number&revision=$encoded")
        assertEquals(rev, data.getString("revision"))
        val part = data.getJSONObject("portion")
        val offset = (1..page).flatMap { items(schedule(page = it)) }
            .takeWhile { it.getInt("number") < number }.sumOf { it.getInt("chars") }
        assertEquals(number, part.getInt("number"))
        assertEquals(offset, manual.sourceOffset(part.getJSONObject("start")))
        assertEquals(offset + part.getInt("chars") - 1, manual.sourceOffset(part.getJSONObject("end")))
        return part
    }

    private fun scheduleTag(name: String) = hasTestTag("daily_schedule_$name")
    private fun openSchedule() {
        openPlan()
        find(tag("schedule") and hasText("阅读日程")).performScrollTo().performClick()
        if (InstrumentationRegistry.getArguments().getString("scheduleDebugRetry") == "1") {
            find(scheduleTag("retry") or scheduleTag("list"))
            if (ui.onAllNodes(scheduleTag("retry")).fetchSemanticsNodes().isNotEmpty()) tap("retry")
        }
        try {
            find(scheduleTag("list"))
        } catch (error: ComposeTimeoutException) {
            val reply = runBlocking { DailyScheduleApi(engine, endpoint.port, base, today).list() }
            val dialog = ui.onNode(scheduleTag("dialog")).printToString()
            throw AssertionError("Calendar returned page ${reply.page}, ${reply.items.size} rows. $dialog", error)
        }
    }

    private fun select(number: Int) {
        val row = scheduleTag("row_$number")
        find(scheduleTag("list")).performScrollToNode(row)
        find(row and isEnabled()).performClick()
    }

    private fun tap(name: String) = find(scheduleTag(name) and isEnabled()).performClick()

    private fun land(number: Int, which: String, expected: JSONObject = portion(number)) {
        val before = schedule()
        select(number)
        val count = engine.resolves.size
        tap(which)
        ui.waitUntil(15_000) {
            engine.resolves.size > count && ui.onAllNodes(scheduleTag("dialog")).fetchSemanticsNodes().isEmpty()
        }
        val request = engine.resolves[count].first
        assertTrue(request.getBoolean("read"))
        val anchor = expected.getJSONObject(which)
        val sent = request.getJSONObject("anchor")
        for (field in listOf("url", "index", "revision", "paragraph", "start", "quote")) {
            assertEquals(field, anchor.get(field), sent.get(field))
        }
        assertLanding(anchor)
        val after = schedule()
        assertEquals("opening the original text must not mark it read", before.toString(), after.toString())
    }

    private fun mark(number: Int, count: Int) {
        select(number)
        tap("mark_read")
        ui.waitUntil(10_000) { schedule().getInt("read_count") == count }
        find(scheduleTag("list"))
    }

    private fun rewindTomorrow() {
        find(scheduleTag("list")).performScrollToNode(scheduleTag("rewind"))
        tap("rewind")
        find(scheduleTag("start_on")).performTextReplacement(day(1))
        find(scheduleTag("apply") and isEnabled()).performScrollTo().performClick()
        ui.waitUntil(10_000) { schedule().getString("next_on") == day(1) }
    }

    // Assert every row, including future installments beyond the visible page.
    private fun checkCalendar(read: Set<Int>, rewound: Boolean, asOf: Int = 0) {
        val date = day(asOf)
        val summary = schedule(date)
        val all = (1..summary.getInt("pages")).flatMap { items(schedule(date, it)) }
        assertTrue(all.size > 20)
        assertEquals(summary.getInt("total"), all.size)
        assertEquals(read.size, summary.getInt("read_count"))
        assertEquals(all.first { it.getInt("number") !in read }.getInt("number"), summary.getInt("first_unread"))
        var pending = 0
        var delivered = 0
        for ((index, row) in all.withIndex()) {
            val number = index + 1
            val isRead = number in read
            val due = if (rewound && !isRead) day(++pending) else day(index - 9)
            assertEquals(number, row.getInt("number"))
            assertTrue(row.getInt("chars") > 0)
            assertEquals("date of installment $number", due, row.getString("due_on"))
            assertEquals("read state of $number", isRead, row.getBoolean("read"))
            assertEquals("availability of $number", isRead || due <= date, row.getBoolean("available"))
            if (!isRead && due <= date) delivered++
        }
        assertEquals(delivered, summary.getInt("due_count"))
        assertEquals(all.first { !it.getBoolean("read") }.getString("due_on"), summary.getString("next_on"))
        val legacy = plan(date)
        assertEquals(summary.getString("revision"), legacy.getString("revision"))
        assertEquals("legacy contiguous prefix", summary.getInt("first_unread") - 1, legacy.getInt("completed"))
        assertEquals(summary.getInt("first_unread"), legacy.getJSONObject("portion").getInt("number"))
    }

    private fun markViaApi(number: Int, revision: String, date: String = today): JSONObject {
        val command = JSONObject().put("action", "mark_read").put("number", number)
            .put("day", date).put("revision", revision)
        return engine.submit(endpoint.port, base + path, command).parsed()
    }

    private fun checkLibrary(baseline: JSONObject) {
        val detail = get("")
        assertEquals(manual.title, detail.getString("name"))
        assertEquals("外业测绘组", detail.getString("author"))
        assertEquals("epub", detail.getString("original_format"))
        assertEquals(manual.names, detail.getJSONArray("chapters").let { rows ->
            List(rows.length()) { rows.getJSONObject(it).getString("name") }
        })
        assertEquals(baseline.getJSONObject("detail").toString(), detail.toString())
        assertEquals(baseline.getJSONArray("marks").toString(), get("/bookmarks").getJSONArray("items").toString())
        val exported = File.createTempFile("schedule-export-", ".epub", context.cacheDir)
        try {
            runBlocking { Export.streamToUri(context, endpoint.port, endpoint.token, "$base/original", Uri.fromFile(exported)) }
            assertArrayEquals(source.readBytes(), exported.readBytes())
        } finally {
            exported.delete()
        }
    }

    private fun seedBacklog(): JSONObject {
        val detail = get("")
        val ch = get("/chapter/1")
        val anchor = JSONObject().put("url", ch.getString("url")).put("revision", ch.getString("revision"))
            .put("paragraph", 2).put("start", 3)
        engine.submit(endpoint.port, "$base/bookmarks", JSONObject().put("anchor", anchor)).parsed()
        val marks = get("/bookmarks").getJSONArray("items")
        markId = marks.getJSONObject(0).getString("id")
        mutate("create", day(-9), "", 1000).parsed()
        enterReader()
        openSchedule()
        checkCalendar(emptySet(), false)
        find(scheduleTag("due") and hasText("已到期未读 10 段"))
        find(scheduleTag("next_on") and hasText(day(-9), substring = true))
        assertEquals(10, schedule().getInt("due_count"))
        for (number in 1..11) {
            val row = scheduleTag("row_$number")
            find(scheduleTag("list")).performScrollToNode(row)
            if (number <= 10) find(row).assertIsEnabled() else find(row).assertIsNotEnabled()
        }
        tap("next")
        find(scheduleTag("page") and hasText("2 /", substring = true))
        find(scheduleTag("list")).performScrollToNode(scheduleTag("row_21"))
        find(scheduleTag("row_21")).assertIsNotEnabled()
        tap("prev")
        find(scheduleTag("page") and hasText("1 /", substring = true))
        mark(1, 1)
        land(4, "start")
        openSchedule()
        mark(4, 2)
        checkCalendar(setOf(1, 4), false)
        assertEquals(8, schedule().getInt("due_count"))
        find(scheduleTag("list")).performScrollToIndex(0)
        find(scheduleTag("due") and hasText("已到期未读 8 段"))
        return JSONObject().put("key", book.bookKey).put("day", today).put("pid", Process.myPid())
            .put("engine", endpoint.instanceId).put("detail", detail).put("marks", marks)
            .put("fourth", portion(4)).put("revision", schedule().getString("revision"))
    }

    private fun rereadAndRewind(baseline: JSONObject) {
        assertEquals(today, baseline.getString("day"))
        assertEquals(baseline.getString("revision"), schedule().getString("revision"))
        checkCalendar(setOf(1, 4), false)
        assertEquals(baseline.getJSONObject("fourth").toString(), portion(4).toString())
        land(4, "end", baseline.getJSONObject("fourth"))
        val repeated = markViaApi(4, schedule().getString("revision"))
        assertEquals(2, repeated.getInt("read_count"))
        assertEquals(8, repeated.getInt("due_count"))
        checkCalendar(setOf(1, 4), false)
        openSchedule()
        rewindTomorrow()
        checkCalendar(setOf(1, 4), true)
        checkCalendar(setOf(1, 4), true, asOf = 1)
        assertEquals(0, schedule().getInt("due_count"))
        assertEquals(1, schedule(day(1)).getInt("due_count"))
        find(scheduleTag("list")).performScrollToIndex(0)
        find(scheduleTag("due") and hasText("已到期未读 0 段"))
        find(scheduleTag("next_on") and hasText(day(1), substring = true))
        find(scheduleTag("row_2")).assertIsNotEnabled()
        land(4, "start", baseline.getJSONObject("fourth"))
        checkLibrary(baseline)
    }

    @Test fun tenDaysWithNoncontiguousReads() {
        val args = InstrumentationRegistry.getArguments()
        val phase = args.getString("schedulePhase")
        if (phase == null) {
            importManual()
            val before = seedBacklog()
            rereadAndRewind(before)
            return
        }
        require(phase in listOf("seed", "reopen"))
        val id = UUID.fromString(args.getString("scheduleRunId")).toString()
        manual = SurveyManual(id)
        val state = File(ui.activity.cacheDir, "schedule-test-$id.json")
        if (phase == "seed") {
            importManual()
            check(!state.exists())
            state.writeText(seedBacklog().toString())
            keepBook = true
        } else {
            val before = JSONObject(state.readText())
            try {
                importManual(before.getString("key"))
                assertNotEquals("app process", before.getInt("pid"), Process.myPid())
                assertNotEquals("embedded engine instance", before.getString("engine"), endpoint.instanceId)
                markId = before.getJSONArray("marks").getJSONObject(0).getString("id")
                enterReader(resume = true)
                openSchedule()
                rereadAndRewind(before)
            } finally {
                state.delete()
            }
        }
    }

    @Test fun defaultPageFollowsFirstUnreadAcrossTwentyRowBoundary() {
        importManual()
        val created = mutate("create", day(-23), "", 1000).parsed().getJSONObject("plan")
        assertTrue(created.getInt("total") >= 24)
        var revision = created.getString("revision")
        for (n in 1..19) revision = markViaApi(n, revision).getString("revision")
        enterReader()
        openSchedule()
        find(scheduleTag("page") and hasText("1 /", substring = true))
        // Only installment 20 is available and unread on this page. Four more are due on page 2.
        find(scheduleTag("due") and hasText("已到期未读 5 段"))
        mark(20, 20)
        tap("back")
        val current = plan()
        assertEquals(21, current.getJSONObject("portion").getInt("number"))
        expectPlan(current, "进行中")
        press("schedule")
        find(scheduleTag("page") and hasText("2 /", substring = true))
        find(scheduleTag("due") and hasText("已到期未读 4 段"))
        find(scheduleTag("row_21")).assertIsEnabled()
        land(24, "end")
    }

    @Test fun staleSelectionRefreshesAndReadRowsOpenWhilePausedAndDone() {
        importManual()
        val created = mutate("create", day(-2), "", 20000).parsed().getJSONObject("plan")
        assertEquals(2, created.getInt("total"))
        enterReader()
        openSchedule()
        mark(1, 1)
        val first = portion(1)
        val second = portion(2)
        select(2)
        find(scheduleTag("mark_read") and isEnabled())
        val paused = mutate("pause", today, schedule().getString("revision")).parsed().getJSONObject("plan")
        tap("mark_read")
        find(scheduleTag("error"))
        find(scheduleTag("progress") and hasText("已暂停 · 已读 1 / 2 段"))
        find(scheduleTag("row_2")).assertIsNotEnabled()
        ui.onNode(scheduleTag("rewind")).assertDoesNotExist()
        assertEquals(paused.getString("revision"), schedule().getString("revision"))
        tap("back")
        expectPlan(paused, "已暂停")
        press("schedule")
        land(1, "start", first)
        openPlan()
        val active = applyAction("resume", paused.getString("revision"))
        expectPlan(active, "进行中")
        press("schedule")
        rewindTomorrow()
        assertEquals(0, schedule().getInt("due_count"))
        val last = schedule(day(1))
        assertEquals(1, last.getInt("due_count"))
        markViaApi(2, last.getString("revision"), day(1))
        tap("back")
        expectPlan(plan(), "已完成")
        press("schedule")
        find(scheduleTag("progress") and hasText("已完成 · 已读 2 / 2 段"))
        find(scheduleTag("due") and hasText("已到期未读 0 段"))
        ui.onNode(scheduleTag("rewind")).assertDoesNotExist()
        ui.onNode(scheduleTag("next_on")).assertDoesNotExist()
        land(2, "end", second)
        assertEquals("done", schedule().getString("status"))
    }
}
