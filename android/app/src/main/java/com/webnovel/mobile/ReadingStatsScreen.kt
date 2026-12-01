package com.webnovel.mobile

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.Uri
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Locale
import java.util.TimeZone

internal enum class StatsPeriod(val label: String, val wire: String, val field: Int) {
    Day("日", "week", Calendar.DATE), Week("周", "week", Calendar.WEEK_OF_YEAR),
    Month("月", "month", Calendar.MONTH), Year("年", "year", Calendar.YEAR)
}

private class StatsDates(zone: TimeZone) {
    private val format = SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).apply { timeZone = zone }
    private val calendar = Calendar.getInstance(zone)
    private fun at(date: String) {
        calendar.time = requireNotNull(format.parse(date))
        calendar.set(Calendar.HOUR_OF_DAY, 12)
    }
    fun step(date: String, period: StatsPeriod, delta: Int): String {
        at(date)
        calendar.add(period.field, delta)
        return format.format(calendar.time)
    }
    fun leading(date: String): Int {
        at(date)
        return (calendar.get(Calendar.DAY_OF_WEEK) + 5) % 7
    }
}

internal fun readingDuration(ms: Long): String {
    if (ms in 1..999) return "不足 1 秒"
    val sec = ms / 1000
    if (sec < 60) return "${sec} 秒"
    if (sec < 3600) return "${sec / 60} 分 ${sec % 60} 秒"
    return "${sec / 3600} 小时 ${sec / 60 % 60} 分"
}

internal data class ReadingDay(val date: String, val ms: Long, val minutes: Int, val achieved: Boolean) {
    fun targetLabel(today: String) = when {
        minutes == 0 -> "当天未设目标"
        achieved -> "已达标 · 目标 $minutes 分钟"
        date > today -> "目标 $minutes 分钟"
        else -> "未达标 · 目标 $minutes 分钟"
    }
}
internal data class ReadingSummary(val today: String, val start: String, val end: String, val total: Long,
                                   val days: List<ReadingDay>, val goal: ReadingGoal)

internal suspend fun readingSummary(gateway: MangaSearchGateway, port: Int, period: StatsPeriod,
                                    zone: String, date: String?): ReadingSummary {
    val path = "/api/reading-stats?period=${period.wire}&tz=${Uri.encode(zone)}" +
        (date?.let { "&date=${Uri.encode(it)}" } ?: "")
    val reply = gateway.httpText(port, path)
    check(reply.ok) { "读取统计失败（HTTP ${reply.code}）" }
    val json = JSONObject(reply.body)
    check(json.getBoolean("ok"))
    val rows = json.getJSONArray("days")
    return ReadingSummary(json.getString("today"), json.getString("start"), json.getString("end"), json.getLong("total_ms"),
        List(rows.length()) { i ->
            val row = rows.getJSONObject(i)
            ReadingDay(row.getString("date"), row.getLong("duration_ms"), row.getInt("goal_minutes"), row.getBoolean("achieved"))
        }, ReadingGoal.from(json.getJSONObject("goal")))
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ReadingStatsEntries(open: (Dest) -> Unit) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = { open(Dest.ReadingStats) }, modifier = Modifier.testTag("open_reading_stats")) { Text("阅读统计") }
        OutlinedButton(onClick = { open(Dest.ReadingGoal) }, modifier = Modifier.testTag("open_reading_goal")) { Text("阅读目标") }
    }
}

@Composable
internal fun rememberStatsDate(): Pair<String, String> {
    fun snapshot(): Pair<String, String> {
        val zone = TimeZone.getDefault()
        return zone.id to dailyPlanDay(zone = zone)
    }
    var current by remember { mutableStateOf(snapshot()) }
    val app = LocalContext.current.applicationContext
    val owner = LocalLifecycleOwner.current
    DisposableEffect(app, owner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) current = snapshot()
        }
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) { current = snapshot() }
        }
        ContextCompat.registerReceiver(app, receiver, IntentFilter().apply {
            addAction(Intent.ACTION_DATE_CHANGED)
            addAction(Intent.ACTION_TIME_CHANGED)
            addAction(Intent.ACTION_TIMEZONE_CHANGED)
        }, ContextCompat.RECEIVER_NOT_EXPORTED)
        owner.lifecycle.addObserver(observer)
        onDispose {
            app.unregisterReceiver(receiver)
            owner.lifecycle.removeObserver(observer)
        }
    }
    return current
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ReadingStatsScreen(gateway: EngineGateway, ep: EngineEndpoint?, back: () -> Unit, goals: Boolean = false) {
    val ctx = LocalContext.current
    val queue = remember(ctx) { ReadingIntervals.get(ctx) }
    val writeFailure by queue.writeFailure.collectAsState()
    val (zoneId, currentDay) = rememberStatsDate()
    val dates = remember(zoneId) { StatsDates(TimeZone.getTimeZone(zoneId)) }
    var period by rememberSaveable { mutableStateOf(StatsPeriod.Week) }
    var date by rememberSaveable { mutableStateOf<String?>(null) }
    var attempt by remember { mutableIntStateOf(0) }
    var pending by remember { mutableStateOf<Int?>(null) }
    var summary by remember(ep, period, date, zoneId, currentDay, attempt) { mutableStateOf<ReadingSummary?>(null) }
    var error by remember(ep, period, date, zoneId, currentDay, attempt) { mutableStateOf("") }

    LaunchedEffect(gateway, ep, period, date, zoneId, currentDay, attempt) {
        try {
            if (ep != null) {
                try {
                    queue.flush(gateway, ep.port)
                } catch (e: CancellationException) { throw e }
                catch (_: Exception) { error = "本机阅读时长同步失败" }
                summary = readingSummary(gateway, ep.port, period, zoneId, date)
            }
            pending = queue.count()
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "读取统计失败" }
    }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(WnSpace.md),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        TextButton(onClick = back) { Text("返回书架") }
        Text(if (goals) "阅读目标" else "阅读统计", style = MaterialTheme.typography.titleLarge)
        if (writeFailure) Text("本机存储写入失败，部分阅读时长未保存。")
        if (ep == null) Text("本机引擎未就绪，恢复后可查看统计。")
        if (ep == null || (pending ?: 0) > 0) pending?.let { Text("本机待同步 $it 个区间") }
        if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
        if (ep == null) return@Column
        if (error.isNotEmpty() || (pending ?: 0) > 0) OutlinedButton(onClick = { attempt++ }) { Text("重试") }
        if (!goals) Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            StatsPeriod.entries.forEach { option ->
                FilterChip(selected = period == option, onClick = { period = option }, label = { Text(option.label) },
                    modifier = Modifier.weight(1f).testTag("stats_${option.name}"))
            }
        }
        val report = summary
        if (report == null) {
            if (error.isEmpty()) Text("正在读取统计…")
            return@Column
        }
        if (goals) {
            ReadingGoalForm(report.goal, report.today, zoneId, save = { minutes ->
                saveReadingGoal(gateway, ep.port, zoneId, minutes)
                attempt++
            })
            return@Column
        }
        val anchor = date ?: report.today
        val day = report.days.firstOrNull { it.date == anchor }
        Text(if (period == StatsPeriod.Day) anchor else "${report.start} 至 ${report.end}")
        Text("阅读时长 · " + readingDuration(if (period == StatsPeriod.Day) day?.ms ?: 0 else report.total),
            style = MaterialTheme.typography.titleMedium, modifier = Modifier.testTag("stats_total"))
        Text("按 $zoneId 统计前台阅读时长", style = MaterialTheme.typography.bodySmall)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            TextButton(onClick = { date = dates.step(anchor, period, -1) }, enabled = report.start > "1970-01-01") { Text("上一${period.label}") }
            TextButton(onClick = { date = null; attempt++ }) { Text("今天") }
            TextButton(onClick = { date = dates.step(anchor, period, 1) },
                enabled = (if (period == StatsPeriod.Day) anchor else report.end) < report.today) { Text("下一${period.label}") }
        }
        fun openDay(d: String) { date = d; period = StatsPeriod.Day }
        when (period) {
            StatsPeriod.Day -> day?.let { Text(it.targetLabel(report.today)) }
            StatsPeriod.Week -> report.days.forEach { row ->
                TextButton(onClick = { openDay(row.date) }) { Text("${row.date} · ${readingDuration(row.ms)}") }
            }
            StatsPeriod.Month -> ReadingCalendar(report.days, dates.leading(report.start), report.today, ::openDay)
            StatsPeriod.Year -> report.days.groupBy { it.date.take(7) }.forEach { (month, days) ->
                TextButton(onClick = { date = days.first().date; period = StatsPeriod.Month }) {
                    Text("$month · ${readingDuration(days.sumOf { it.ms })}")
                }
            }
        }
    }
}

@Composable
private fun ReadingCalendar(days: List<ReadingDay>, leading: Int, today: String, open: (String) -> Unit) {
    Text("阅读日历", style = MaterialTheme.typography.titleMedium)
    Text("底色越深，阅读时间越长。点日期可查看当天时长与目标。", style = MaterialTheme.typography.bodySmall)
    Row(Modifier.fillMaxWidth()) {
        "一二三四五六日".forEach { Box(Modifier.weight(1f), Alignment.Center) { Text(it.toString()) } }
    }
    val slots = List<ReadingDay?>(leading) { null } + days
    slots.chunked(7).forEach { week ->
        Row(Modifier.fillMaxWidth()) {
            repeat(7) { i ->
                val row = week.getOrNull(i)
                val cell = Modifier.weight(1f).heightIn(min = 48.dp)
                if (row == null) Spacer(cell) else {
                    val color = MaterialTheme.colorScheme.primary.copy(alpha = when {
                        row.ms >= 3_600_000 -> .36f
                        row.ms >= 900_000 -> .24f
                        row.ms > 0 -> .12f
                        else -> 0f
                    })
                    Box(cell.background(color).clickable { open(row.date) }.semantics {
                        contentDescription = "${row.date}，阅读 ${readingDuration(row.ms)}，${row.targetLabel(today)}"
                    }, Alignment.Center) { Text(row.date.takeLast(2).toInt().toString()) }
                }
            }
        }
    }
}
