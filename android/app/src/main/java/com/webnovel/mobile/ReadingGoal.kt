package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

internal data class ReadingGoal(val minutes: Int, val todayMs: Long, val currentStreak: Int, val bestStreak: Int,
                                val achievedDays: Int) {
    companion object {
        fun from(row: JSONObject) = ReadingGoal(row.getInt("minutes"), row.getLong("today_ms"), row.getInt("current_streak"),
            row.getInt("best_streak"), row.getInt("achieved_days"))
    }
}

internal suspend fun saveReadingGoal(gateway: MangaSearchGateway, port: Int, zone: String, minutes: Int) {
    require(minutes in 0..1440)
    val response = gateway.httpPut(port, "/api/reading-stats/goal", JSONObject().put("minutes", minutes).put("tz", zone).toString())
    check(response.ok) { "目标保存失败（HTTP ${response.code}），请重试。" }
    val json = JSONObject(response.body)
    check(json.getBoolean("ok") && json.getInt("minutes") == minutes) { "请重新打开核对目标。" }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ReadingGoalForm(goal: ReadingGoal, today: String, zone: String, save: suspend (Int) -> Unit) {
    val scope = rememberCoroutineScope()
    var value by rememberSaveable(today, goal.minutes) { mutableStateOf(goal.minutes.takeIf { it > 0 }?.toString().orEmpty()) }
    var saving by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val minutes = value.toIntOrNull()
    fun submit(target: Int) {
        if (saving) return
        saving = true
        error = ""
        scope.launch {
            try { save(target) }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "目标保存失败，请重试。" }
            finally { saving = false }
        }
    }
    Text("$today · $zone", style = MaterialTheme.typography.bodySmall)
    Text("今日已读 " + readingDuration(goal.todayMs), modifier = Modifier.testTag("goal_today"))
    if (goal.minutes == 0) Text("每日目标已关闭") else {
        val target = goal.minutes * 60_000L
        Text(if (goal.todayMs >= target) "今日已达标 · ${goal.minutes} 分钟" else "每日目标 ${goal.minutes} 分钟")
        LinearProgressIndicator(progress = { (goal.todayMs.toFloat() / target).coerceIn(0f, 1f) }, modifier = Modifier.fillMaxWidth())
    }
    Text("当前连续 ${goal.currentStreak} 天 · 最长连续 ${goal.bestStreak} 天")
    Text("累计达标 ${goal.achievedDays} 天")
    OutlinedTextField(value, { value = it }, singleLine = true, enabled = !saving,
        label = { Text("每日目标（分钟）") }, supportingText = { Text("1 至 1440 分钟，设置和关闭均从今天生效。") },
        isError = value.isNotEmpty() && minutes !in 1..1440,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        modifier = Modifier.fillMaxWidth().testTag("goal_minutes"))
    if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button(onClick = { minutes?.let(::submit) }, enabled = !saving && minutes in 1..1440 && minutes != goal.minutes,
            modifier = Modifier.testTag("save_reading_goal")) { Text(if (saving) "保存中…" else "保存目标") }
        if (goal.minutes > 0) OutlinedButton(onClick = { submit(0) }, enabled = !saving) { Text("关闭目标") }
    }
}
