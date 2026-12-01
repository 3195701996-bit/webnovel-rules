package com.webnovel.mobile

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONException
import org.json.JSONObject

@Composable
internal fun NovelDailyPlanDialog(
    gateway: EngineGateway, ep: EngineEndpoint, bookKey: String, positioning: Boolean,
    onDayChange: () -> Unit, onRead: (ChapterContent, NovelTextTarget) -> Unit, onClose: () -> Unit,
) {
    var day by remember { mutableStateOf(dailyPlanDay()) }
    var schedule by rememberSaveable(bookKey) { mutableStateOf(false) }
    var paused by remember { mutableStateOf(false) }
    var refresh by remember { mutableIntStateOf(0) }
    val cancelLanding by rememberUpdatedState(onDayChange)
    fun syncDay(): String {
        val local = dailyPlanDay()
        if (local != day) {
            day = local
            cancelLanding()
        }
        return local
    }
    val context = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    DisposableEffect(context, lifecycle) {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context, intent: Intent) { syncDay() }
        }
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_DATE_CHANGED)
            addAction(Intent.ACTION_TIME_CHANGED)
            addAction(Intent.ACTION_TIMEZONE_CHANGED)
            addAction(Intent.ACTION_TIME_TICK)
        }
        ContextCompat.registerReceiver(context, receiver, filter, ContextCompat.RECEIVER_NOT_EXPORTED)
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE) {
                paused = true
                cancelLanding()
            }
            if (event == Lifecycle.Event.ON_RESUME && paused) {
                paused = false
                syncDay()
                refresh++
            }
        }
        lifecycle.addObserver(observer)
        onDispose {
            lifecycle.removeObserver(observer)
            context.unregisterReceiver(receiver)
        }
    }
    val reminder = rememberDailyReminderControl(bookKey)
    val requestedDay = day
    val generation = refresh
    key(bookKey, ep, requestedDay, generation) {
        val current = { !paused && syncDay() == requestedDay && refresh == generation }
        if (schedule) {
            NovelDailyScheduleDialog(gateway, ep, bookKey, requestedDay, current, positioning, onRead, reminder,
                onBack = { cancelLanding(); schedule = false })
        } else {
            DailyPlanContent(gateway, ep, bookKey, requestedDay, current, positioning, onRead,
                onSchedule = { schedule = true }, onClose = onClose)
        }
    }
}

@Composable
private fun DailyPlanContent(
    gateway: EngineGateway, ep: EngineEndpoint, bookKey: String, day: String, currentDay: () -> Boolean,
    positioning: Boolean, onRead: (ChapterContent, NovelTextTarget) -> Unit, onSchedule: () -> Unit, onClose: () -> Unit,
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var view by remember { mutableStateOf<DailyPlanView?>(null) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    var target by remember { mutableStateOf(DAILY_PLAN_TARGET.toString()) }

    suspend fun checkCurrent() {
        currentCoroutineContext().ensureActive()
        if (!currentDay()) throw CancellationException("设备日期已变化")
    }
    fun perform(work: suspend () -> Unit) {
        if (busy || positioning || !currentDay()) return
        busy = true
        message = null
        scope.launch(Dispatchers.Main.immediate) {
            try {
                checkCurrent()
                work()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                checkCurrent()
                view = null
                message = if (e is JSONException) "计划数据不完整，请重新加载。" else e.message ?: "加载失败，请重试。"
            } finally {
                busy = false
            }
        }
    }
    suspend fun fetch(): HttpText {
        checkCurrent()
        return gateway.httpText(ep.port, bookPath(bookKey, "/daily-plan?day=$day"))
    }
    suspend fun show(reply: HttpText) {
        checkCurrent()
        val updated = reply.currentDailyPlan(day, ::fetch)
        checkCurrent()
        view = updated
        target = DAILY_PLAN_TARGET.toString()
    }
    fun mutate(expected: DailyPlanView, action: DailyPlanAction) {
        if (view !== expected) return
        perform {
            val body = expected.command(action, day, target.toIntOrNull())
            val reply = gateway.httpPost(ep.port, bookPath(bookKey, "/daily-plan"), body.toString())
            DailyReminders.changed(context, bookKey)
            show(reply)
        }
    }
    fun read(plan: DailyPlanView.Current, match: NovelReferenceMatch) {
        if (view !== plan || !plan.available) return
        perform {
            val body = JSONObject().put("anchor", match.location()).put("read", true)
            val reply = gateway.httpPost(ep.port, bookPath(bookKey, "/locations/resolve"), body.toString())
            checkCurrent()
            val stale = "原文位置已变化，请核对当前版本的计划。"
            if (reply.code == 409) {
                show(fetch())
                if ((view as? DailyPlanView.Current)?.revision == plan.revision) {
                    view = null
                    message = stale
                }
            } else {
                val (chapter, hit) = withContext(Dispatchers.Default) {
                    match.exactExcerpt(reply.parsed(), stale, sameOrdinal = true)
                }
                checkCurrent()
                val current = fetch().dailyPlanView(day)
                checkCurrent()
                if (current == plan) onRead(chapter, hit) else {
                    view = current
                    message = "计划已变化，请重新选择。"
                }
            }
        }
    }
    fun close() {
        scope.cancel()
        onClose()
    }
    LaunchedEffect(Unit) { perform { show(fetch()) } }
    AlertDialog(
        modifier = Modifier.testTag("daily_plan_dialog"),
        onDismissRequest = ::close,
        title = { Text("每日分段阅读计划") },
        text = {
            val state = view
            Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (busy || positioning) Text("正在读取…")
                else {
                    val problem = message ?: (state as? DailyPlanView.EditionChanged)?.message
                    if (problem != null) Text(problem, Modifier.testTag("daily_plan_error"), color = MaterialTheme.colorScheme.error)
                    when (state) {
                        null -> if (message != null) {
                            TextButton(onClick = { perform { show(fetch()) } }, modifier = Modifier.testTag("daily_plan_retry")) {
                                Text("重新加载")
                            }
                        }
                        DailyPlanView.Ineligible -> Text("此书不支持每日分段阅读计划。")
                        DailyPlanView.Empty, is DailyPlanView.EditionChanged -> {
                            val replacing = state is DailyPlanView.EditionChanged
                            Text(if (replacing) "重新制定会清除旧计划的完成记录，从当前版本的第一段开始。"
                                else "按目标字数分段，每天开放一段。读完可点「完成本段」，也可在阅读日程中查看已开放的各段。")
                            val valid = target.toIntOrNull()?.let { it in dailyPlanTargets } == true
                            OutlinedTextField(value = target, onValueChange = { target = it },
                                label = { Text("每段目标字数") }, singleLine = true,
                                supportingText = { Text("100 至 20000 字，建议 1500 字") },
                                isError = !valid, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                modifier = Modifier.fillMaxWidth().testTag("daily_plan_target"))
                            Button(onClick = { mutate(state, DailyPlanAction.Create) }, enabled = valid,
                                modifier = Modifier.testTag(if (replacing) "daily_plan_recreate" else "daily_plan_create")) {
                                Text(if (replacing) "重新制定计划" else "创建计划")
                            }
                        }
                        is DailyPlanView.Current -> {
                            Text(state.status.label, Modifier.testTag("daily_plan_status"), style = MaterialTheme.typography.titleMedium)
                            Text("已完成 ${state.completed} / ${state.total} 段", Modifier.testTag("daily_plan_progress"))
                            Text("每段目标 ${state.targetChars} 字")
                            OutlinedButton(onClick = onSchedule, modifier = Modifier.testTag("daily_plan_schedule")) {
                                Text("阅读日程")
                            }
                            state.portion?.let { portion ->
                                HorizontalDivider()
                                Text("第 ${portion.number} 段 · ${portion.chars} 字", Modifier.testTag("daily_plan_portion"))
                                if (!state.available) {
                                    val reason = when {
                                        state.status == DailyPlanStatus.Paused -> "计划已暂停"
                                        state.readyOn > day -> "${state.readyOn} 开放"
                                        else -> "本段暂未开放"
                                    }
                                    Text(reason, Modifier.testTag("daily_plan_locked"))
                                }
                                Text("起点 · ${portion.start.title} · 第 ${portion.start.anchor.paragraph + 1} 段第 ${portion.start.start + 1} 字")
                                Text("终点 · ${portion.end.title} · 第 ${portion.end.anchor.paragraph + 1} 段第 ${portion.end.start + 1} 字")
                                Row {
                                    TextButton(onClick = { read(state, portion.start) }, enabled = state.available,
                                        modifier = Modifier.testTag("daily_plan_start")) { Text("前往起点") }
                                    TextButton(onClick = { read(state, portion.end) }, enabled = state.available,
                                        modifier = Modifier.testTag("daily_plan_end")) { Text("前往终点") }
                                }
                                Button(onClick = { mutate(state, DailyPlanAction.Complete) }, enabled = state.available,
                                    modifier = Modifier.testTag("daily_plan_complete")) { Text("完成本段") }
                            }
                            when (state.status) {
                                DailyPlanStatus.Active -> TextButton(onClick = { mutate(state, DailyPlanAction.Pause) },
                                    modifier = Modifier.testTag("daily_plan_pause")) { Text("暂停计划") }
                                DailyPlanStatus.Paused -> TextButton(onClick = { mutate(state, DailyPlanAction.Resume) },
                                    modifier = Modifier.testTag("daily_plan_resume")) { Text("恢复计划") }
                                DailyPlanStatus.Done -> Unit
                            }
                        }
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = ::close, modifier = Modifier.testTag("daily_plan_close")) { Text("关闭") } },
    )
}
