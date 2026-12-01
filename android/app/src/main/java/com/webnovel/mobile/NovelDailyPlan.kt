package com.webnovel.mobile

import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

internal const val DAILY_PLAN_TARGET = 1500
internal val dailyPlanTargets = 100..20000

// java.time requires API 26. The reader also runs on API 24 and 25.
internal fun dailyPlanDay(now: Long = System.currentTimeMillis(), zone: TimeZone = TimeZone.getDefault()): String =
    SimpleDateFormat("yyyy-MM-dd", Locale.US).apply { timeZone = zone }.format(Date(now))

private val isoDay = Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}")
internal fun validPlanDay(day: String): Boolean = isoDay.matches(day) &&
    SimpleDateFormat("yyyy-MM-dd", Locale.US).apply {
        isLenient = false
        timeZone = TimeZone.getTimeZone("UTC")
    }.parse(day, java.text.ParsePosition(0)) != null

internal data class DailyPortion(
    val number: Int, val chars: Int, val start: NovelReferenceMatch, val end: NovelReferenceMatch,
)

internal enum class DailyPlanStatus(val label: String) { Active("进行中"), Paused("已暂停"), Done("已完成") }

internal sealed interface DailyPlanView {
    data object Ineligible : DailyPlanView
    data object Empty : DailyPlanView
    data class EditionChanged(val revision: String, val message: String) : DailyPlanView
    data class Current(
        val revision: String, val status: DailyPlanStatus, val completed: Int, val total: Int,
        val targetChars: Int, val readyOn: String, val available: Boolean, val portion: DailyPortion?,
    ) : DailyPlanView
}

private const val invalidPlan = "计划数据不完整，请重新加载。"
internal fun JSONObject.planText(key: String) = (opt(key) as? String)?.takeIf { it.isNotBlank() } ?: error(invalidPlan)
internal fun JSONObject.planInt(key: String) = opt(key) as? Int ?: error(invalidPlan)
internal fun JSONObject.planBool(key: String) = opt(key) as? Boolean ?: error(invalidPlan)

internal fun JSONObject.planStatus() = when (planText("status")) {
    "active" -> DailyPlanStatus.Active
    "paused" -> DailyPlanStatus.Paused
    "done" -> DailyPlanStatus.Done
    else -> error(invalidPlan)
}

internal fun JSONObject.dailyPortion(): DailyPortion {
    val number = planInt("number")
    val chars = planInt("chars")
    val start = NovelReferenceMatch.from(getJSONObject("start"))
    val end = NovelReferenceMatch.from(getJSONObject("end"))
    check(number > 0 && chars > 0) { invalidPlan }
    if (start.anchor.url == end.anchor.url) {
        check(start.anchor.index == end.anchor.index && start.anchor.revision == end.anchor.revision &&
            (start.anchor.paragraph < end.anchor.paragraph ||
                start.anchor.paragraph == end.anchor.paragraph && end.start.toLong() - start.start + 1 == chars.toLong())) { invalidPlan }
    } else check(start.anchor.index < end.anchor.index) { invalidPlan }
    return DailyPortion(number, chars, start, end)
}

internal fun HttpText.dailyPlanView(day: String): DailyPlanView {
    if (code == 409) {
        val problem = JSONObject(body)
        if (problem.optString("code") == "edition_changed") {
            return DailyPlanView.EditionChanged(problem.planText("revision"), problem.planText("error"))
        }
    }
    val data = parsed()
    val eligible = data.planBool("eligible")
    if (data.get("plan") === JSONObject.NULL) return if (eligible) DailyPlanView.Empty else DailyPlanView.Ineligible
    check(eligible) { invalidPlan }
    val plan = data.getJSONObject("plan")
    val status = plan.planStatus()
    val total = plan.planInt("total")
    val completed = plan.planInt("completed")
    val target = plan.planInt("target_chars")
    val ready = plan.planText("ready_on")
    val available = plan.planBool("available")
    check(total > 0 && completed in 0..total && target in dailyPlanTargets && validPlanDay(ready) &&
        (status == DailyPlanStatus.Done) == (completed == total) &&
        (!available || status == DailyPlanStatus.Active && ready <= day)) { invalidPlan }
    val portion = if (plan.get("portion") === JSONObject.NULL) null else {
        plan.getJSONObject("portion").dailyPortion().also {
            check(it.number <= total && it.number - 1 == completed) { invalidPlan }
        }
    }
    check((portion == null) == (status == DailyPlanStatus.Done)) { invalidPlan }
    return DailyPlanView.Current(plan.planText("revision"), status, completed, total, target, ready, available, portion)
}

internal enum class DailyPlanAction { Create, Pause, Resume, Complete }

// Construct commands only from the currently displayed, validated response.
internal fun DailyPlanView.command(action: DailyPlanAction, day: String, target: Int? = null): JSONObject {
    require(validPlanDay(day))
    val revision = when (this) {
        DailyPlanView.Ineligible -> error(invalidPlan)
        DailyPlanView.Empty -> ""
        is DailyPlanView.EditionChanged -> revision
        is DailyPlanView.Current -> revision
    }
    val allowed = when (action) {
        DailyPlanAction.Create -> (this == DailyPlanView.Empty || this is DailyPlanView.EditionChanged) &&
            target != null && target in dailyPlanTargets
        DailyPlanAction.Pause -> this is DailyPlanView.Current && status == DailyPlanStatus.Active
        DailyPlanAction.Resume -> this is DailyPlanView.Current && status == DailyPlanStatus.Paused
        DailyPlanAction.Complete -> this is DailyPlanView.Current && status == DailyPlanStatus.Active &&
            available && readyOn <= day && portion != null
    }
    check(allowed) { "当前状态无法执行此操作，请重新加载。" }
    return JSONObject().put("action", action.name.lowercase(Locale.ROOT)).put("day", day).put("revision", revision)
        .apply { if (action == DailyPlanAction.Create) put("target_chars", target) }
}

// Refresh a stale revision once using GET. A failed POST can already have taken effect.
internal suspend fun HttpText.currentDailyPlan(day: String, fetch: suspend () -> HttpText): DailyPlanView {
    val conflict = code == 409 && runCatching { JSONObject(body).optString("code") == "conflict" }.getOrDefault(false)
    return (if (conflict) fetch() else this).dailyPlanView(day)
}
