package com.webnovel.mobile

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.URLEncoder

private const val scheduleSize = 20
private const val invalidSchedule = "日程数据不完整，请重新加载。"

internal data class DailyScheduleItem(
    val number: Int, val chars: Int, val dueOn: String?, val read: Boolean, val available: Boolean,
)

internal data class DailySchedule(
    val revision: String, val status: DailyPlanStatus, val total: Int, val readCount: Int,
    val firstUnread: Int?, val dueCount: Int, val nextOn: String?, val page: Int, val pages: Int,
    val items: List<DailyScheduleItem>, val portion: DailyPortion?,
) {
    val canRewind get() = status == DailyPlanStatus.Active && firstUnread != null
}

private fun JSONObject.nullableDay(key: String): String? =
    if (get(key) === JSONObject.NULL) null else planText(key).also { check(validPlanDay(it)) { invalidSchedule } }

internal class ScheduleChanged(message: String = "阅读日程已变化，请重新选择。") : IllegalStateException(message)

private fun HttpText.scheduleData(): JSONObject {
    if (code == 409) {
        val problem = JSONObject(body)
        if (problem.optString("code") in setOf("conflict", "locked", "edition_changed")) {
            throw ScheduleChanged(problem.optString("error").ifBlank { "阅读日程已变化，请重新选择。" })
        }
    }
    return parsed()
}

private fun JSONObject.schedule(day: String): DailySchedule {
    val status = planStatus()
    val total = planInt("total")
    val readCount = planInt("read_count")
    val first = if (get("first_unread") === JSONObject.NULL) null else planInt("first_unread")
    val dueCount = planInt("due_count")
    val next = nullableDay("next_on")
    val page = planInt("page")
    val pages = planInt("pages")
    check(total > 0 && readCount in 0..total && dueCount in 0..(total - readCount) &&
        pages == (total - 1) / scheduleSize + 1 && page in 1..pages) { invalidSchedule }
    check((status == DailyPlanStatus.Done) == (readCount == total) && (first == null) == (readCount == total) &&
        (first == null || first in 1..total && first - 1 <= readCount) && (first != null || next == null)) { invalidSchedule }

    val offset = (page - 1) * scheduleSize
    val rows = getJSONArray("items")
    check(rows.length() == minOf(scheduleSize, total - offset)) { invalidSchedule }
    val items = List(rows.length()) { i ->
        val row = rows.getJSONObject(i)
        val item = DailyScheduleItem(row.planInt("number"), row.planInt("chars"), row.nullableDay("due_on"),
            row.planBool("read"), row.planBool("available"))
        val released = status == DailyPlanStatus.Active && item.dueOn != null && item.dueOn <= day
        check(item.number == offset + i + 1 && item.chars > 0 && item.available == (item.read || released) &&
            (item.read || first != null && item.number >= first) &&
            (item.number != first || !item.read && item.dueOn == next)) { invalidSchedule }
        item
    }
    val portion = if (get("portion") === JSONObject.NULL) null else getJSONObject("portion").dailyPortion()
    return DailySchedule(planText("revision"), status, total, readCount, first, dueCount, next, page, pages, items, portion)
}

// The engine owns delivery dates, the read set and paging. Only an explicit command writes to the schedule.
internal class DailyScheduleApi(
    private val gateway: MangaSearchGateway, private val port: Int, private val book: String, private val day: String,
) {
    private val path = "$book/daily-plan/schedule"

    suspend fun list(page: Int? = null): DailySchedule {
        val suffix = if (page == null) "" else "&page=$page"
        val data = gateway.httpText(port, "$path?day=$day$suffix").scheduleData().schedule(day)
        // Another reader may have replaced the plan with a shorter one between page taps.
        val requested = page?.coerceAtMost(data.pages) ?: (((data.firstUnread ?: 1) - 1) / scheduleSize + 1)
        check(data.page == requested && data.portion == null) { invalidSchedule }
        return data
    }

    suspend fun inspect(snapshot: DailySchedule, number: Int): DailySchedule {
        val item = snapshot.items.single { it.number == number }
        check(item.available) { "本段尚未开放。" }
        val revision = URLEncoder.encode(snapshot.revision, "UTF-8")
        val reply = gateway.httpText(port, "$path?day=$day&page=${snapshot.page}&number=$number&revision=$revision")
        val data = reply.scheduleData().schedule(day)
        if (data.revision != snapshot.revision) throw ScheduleChanged()
        val portion = data.portion
        check(data.page == snapshot.page && data.items.singleOrNull { it.number == number } == item &&
            portion?.number == number && portion.chars == item.chars) { invalidSchedule }
        return data
    }

    suspend fun read(snapshot: DailySchedule, end: Boolean): Pair<ChapterContent, NovelTextTarget> {
        val selected = checkNotNull(snapshot.portion)
        // Recheck authorization when the reader actually opens, even after a long-lived detail view.
        val fresh = inspect(snapshot, selected.number)
        if (fresh.portion != selected) throw ScheduleChanged("原文位置已变化，请重新选择。")
        val match = if (end) selected.end else selected.start
        val body = JSONObject().put("anchor", match.location()).put("read", true)
        val reply = gateway.httpPost(port, "$book/locations/resolve", body.toString())
        val stale = "原文位置已变化，请重新选择。"
        if (reply.code == 409) throw ScheduleChanged(stale)
        return withContext(Dispatchers.Default) {
            val resolved = reply.parsed()
            try {
                match.exactExcerpt(resolved, stale, sameOrdinal = true)
            } catch (e: IllegalStateException) {
                throw ScheduleChanged(stale)
            }
        }
    }

    suspend fun markRead(snapshot: DailySchedule): DailySchedule {
        val number = checkNotNull(snapshot.portion).number
        check(snapshot.items.single { it.number == number }.available) { "本段尚未开放。" }
        return write(snapshot, JSONObject().put("action", "mark_read").put("number", number))
    }

    suspend fun rewind(snapshot: DailySchedule, startOn: String): DailySchedule {
        require(snapshot.canRewind && validPlanDay(startOn) && startOn >= day) { "请选择今天或以后的起始日期。" }
        return write(snapshot, JSONObject().put("action", "rewind").put("start_on", startOn))
    }

    private suspend fun write(snapshot: DailySchedule, command: JSONObject): DailySchedule {
        command.put("day", day).put("revision", snapshot.revision).put("page", snapshot.page)
        val data = gateway.httpPost(port, path, command.toString()).scheduleData().schedule(day)
        check(data.page == snapshot.page) { invalidSchedule }
        return data.copy(portion = null)
    }
}
