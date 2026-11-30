package com.webnovel.mobile

import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import java.time.Instant
import java.util.TimeZone

class NovelDailyPlanTest {
    private val day = "2026-12-01"
    private val paragraph = "📐甲组整平仪器后复测标尺。".repeat(1800)
    private val chars = paragraph.codePointCount(0, paragraph.length)
    private val last = 1499
    private val url = "local-survey/chapter-1"

    private fun location(at: Int): JSONObject {
        val index = paragraph.offsetByCodePoints(0, at)
        return JSONObject().put("url", url).put("revision", "chapter-v1").put("index", 1)
            .put("title", "水准复测").put("paragraph", 0).put("start", at)
            .put("quote", paragraph.substring(index, paragraph.offsetByCodePoints(index, 1)))
            .put("before", "").put("after", "")
    }
    private fun plan() = JSONObject().put("status", "active").put("revision", "plan-v1")
        .put("target_chars", 1500).put("completed", 0).put("total", 16).put("ready_on", day)
        .put("available", true).put("portion", JSONObject().put("number", 1).put("chars", last + 1)
            .put("start", location(0)).put("end", location(last)))

    private fun parse(plan: Any = plan(), eligible: Boolean = true, date: String = day) =
        HttpText(200, JSONObject().put("eligible", eligible).put("plan", plan).toString()).dailyPlanView(date)

    private fun reading(at: Int): JSONObject {
        val chapter = JSONObject().put("index", 1).put("name", "水准复测").put("url", url)
            .put("downloaded", true).put("revision", "chapter-v1").put("total", 1)
            .put("content", "水准复测\n\n$paragraph").put("skip_title", true)
        return JSONObject().put("count", 1).put("chapter", chapter).put("items", org.json.JSONArray().put(location(at)))
    }

    @Test fun emptyAndChangedEditionAreDistinctExplicitCreateCommands() {
        val empty = parse(JSONObject.NULL)
        val changed = HttpText(409, """{"code":"edition_changed","error":"原文已变化","revision":"repair-token"}""").dailyPlanView(day)
        for ((view, token) in listOf(empty to "", changed to "repair-token")) {
            for (target in listOf(100, DAILY_PLAN_TARGET, 20_000)) {
                val body = view.command(DailyPlanAction.Create, day, target)
                assertEquals(4, body.length())
                assertEquals("create", body.getString("action"))
                assertEquals(token, body.getString("revision"))
                assertEquals(day, body.getString("day"))
                assertEquals(target, body.get("target_chars"))
            }
            for (invalid in listOf(null, 99, 20_001)) assertThrows(IllegalStateException::class.java) {
                view.command(DailyPlanAction.Create, day, invalid)
            }
            assertThrows(IllegalStateException::class.java) { view.command(DailyPlanAction.Complete, day) }
        }
        assertThrows(IllegalStateException::class.java) {
            parse(JSONObject.NULL, eligible = false).command(DailyPlanAction.Create, day, 1500)
        }
    }

    @Test fun pauseFutureAndMissedDaysKeepTheSamePortionAndRevision() {
        val active = parse() as DailyPlanView.Current
        val locked = parse(plan().put("ready_on", "2026-12-02").put("available", false)) as DailyPlanView.Current
        val paused = parse(plan().put("status", "paused").put("available", false)) as DailyPlanView.Current
        val later = parse(date = "2026-12-17") as DailyPlanView.Current
        assertEquals(active.portion, later.portion)
        for (view in listOf(locked, paused)) {
            assertEquals(active.portion, view.portion)
            assertThrows(IllegalStateException::class.java) { view.command(DailyPlanAction.Complete, day) }
        }
        for ((view, action) in listOf(active to DailyPlanAction.Pause, paused to DailyPlanAction.Resume, later to DailyPlanAction.Complete)) {
            val body = view.command(action, "2026-12-17", DAILY_PLAN_TARGET)
            assertEquals(action.name.lowercase(), body.getString("action"))
            assertEquals("2026-12-17", body.getString("day"))
            assertEquals(view.revision, body.getString("revision"))
            assertFalse(body.has("target_chars"))
        }
        val done = parse(plan().put("completed", 16).put("status", "done").put("available", false)
            .put("portion", JSONObject.NULL)) as DailyPlanView.Current
        assertNull(done.portion)
        for (action in DailyPlanAction.entries) assertThrows(IllegalStateException::class.java) {
            done.command(action, day, 1500)
        }
    }

    @Test fun incompleteOrContradictoryResponsesDoNotAuthorizeChanges() {
        val bad = listOf(
            plan().put("completed", "0"), plan().put("total", 0), plan().put("revision", ""),
            plan().put("target_chars", 99), plan().put("status", "paused"), plan().put("ready_on", "2026-11-31"),
            plan().put("ready_on", "2026-12-02"), plan().put("portion", JSONObject.NULL),
            plan().apply { getJSONObject("portion").put("chars", 2) },
            plan().apply { getJSONObject("portion").getJSONObject("end").put("revision", "wrong-edition") },
            plan().apply { getJSONObject("portion").getJSONObject("start").put("start", "0") },
            plan().apply { remove("available") },
        )
        for (invalid in bad) assertThrows(Exception::class.java) { parse(invalid) }
        for (response in listOf(HttpText(200, """{"eligible":true}"""),
            HttpText(409, """{"code":"edition_changed","error":"正文已变化"}"""),
            HttpText(409, """{"code":"edition_changed","error":"正文已变化","revision":null}"""),
            HttpText(409, """{"code":"unavailable","error":"缺少章节"}"""))) {
            assertThrows(Exception::class.java) { response.dailyPlanView(day) }
        }
    }

    @Test fun conflictRefreshesOnceAndEditionRecoveryRequiresAnExplicitCommand() = runBlocking {
        var reads = 0
        val conflict = HttpText(409, """{"code":"conflict","error":"请刷新"}""")
        val changed = HttpText(409, """{"code":"edition_changed","revision":"new-token","error":"原文已变化"}""")
        val recovered = conflict.currentDailyPlan(day) { reads++; changed }
        assertEquals(1, reads)
        assertEquals(DailyPlanView.EditionChanged("new-token", "原文已变化"), recovered)
        assertEquals(recovered, changed.currentDailyPlan(day) { error("换版提示不得重试写入") })
        val secondConflict = runCatching { conflict.currentDailyPlan(day) { reads++; conflict } }
        assertTrue(secondConflict.isFailure)
        assertEquals(2, reads)
    }

    @Test fun dateFollowsDeviceZoneThroughMidnightAndCalendarYearEnd() {
        val instant = Instant.parse("2026-12-31T16:00:00Z").toEpochMilli()
        val shanghai = TimeZone.getTimeZone("Asia/Shanghai")
        assertEquals("2026-12-31", dailyPlanDay(instant - 1, shanghai))
        assertEquals("2027-01-01", dailyPlanDay(instant, shanghai))
        assertEquals("2026-12-31", dailyPlanDay(instant, TimeZone.getTimeZone("America/Los_Angeles")))
    }

    @Test fun boundariesUseOriginalCodePointsInALongRepeatedSurveyParagraph() {
        assertTrue(chars > 20_000)
        val portion = (parse() as DailyPlanView.Current).portion!!
        for ((at, boundary) in listOf(0 to portion.start, last to portion.end)) {
            val (chapter, target) = boundary.exactExcerpt(reading(at), "原文已变化", sameOrdinal = true)
            assertEquals(paragraph, chapter.paragraphs.single())
            assertEquals(0, target.paragraph)
            assertEquals(paragraph.offsetByCodePoints(0, at), target.character)
            assertEquals(boundary.quote, target.quote)
            assertEquals(1, target.quote.codePointCount(0, target.quote.length))
            assertEquals(at, boundary.location().getInt("start"))
        }
        assertTrue(paragraph.indexOf(portion.end.quote) < paragraph.offsetByCodePoints(0, last))
    }

    @Test fun relocatedAmbiguousOrStaleResolveCannotOpenTheReader() {
        val end = (parse() as DailyPlanView.Current).portion!!.end
        val block = "📐甲组整平仪器后复测标尺。"
        val earlier = last - block.codePointCount(0, block.length)
        assertEquals(end.quote, location(earlier).getString("quote"))
        val bad = listOf(
            reading(earlier), reading(last).put("count", 2),
            reading(last).apply { getJSONObject("chapter").put("revision", "chapter-v2") },
            reading(last).apply { getJSONObject("chapter").put("url", "local-survey/chapter-2") },
            reading(last).apply { getJSONObject("chapter").put("content", "测站数据已撤回") },
            reading(last).apply { getJSONObject("chapter").put("downloaded", false) },
            reading(last).apply { getJSONArray("items").getJSONObject(0).put("paragraph", 1) },
            reading(last).apply {
                getJSONArray("items").getJSONObject(0).put("index", 2)
                getJSONObject("chapter").put("index", 2)
            },
        )
        for (relocated in bad) assertThrows(IllegalStateException::class.java) {
            end.exactExcerpt(relocated, "原文已变化", sameOrdinal = true)
        }
    }
}
