package com.webnovel.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import org.json.JSONException

@Composable
internal fun NovelDailyScheduleDialog(
    gateway: EngineGateway, ep: EngineEndpoint, bookKey: String, day: String, currentDay: () -> Boolean,
    positioning: Boolean, onRead: (ChapterContent, NovelTextTarget) -> Unit, reminder: @Composable () -> Unit, onBack: () -> Unit,
) {
    val api = remember(gateway, ep, bookKey, day) { DailyScheduleApi(gateway, ep.port, bookPath(bookKey), day) }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var view by remember { mutableStateOf<DailySchedule?>(null) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf<String?>(null) }
    var editing by remember { mutableStateOf(false) }
    var startOn by remember { mutableStateOf(day) }

    suspend fun checkCurrent() {
        currentCoroutineContext().ensureActive()
        if (!currentDay()) throw CancellationException("设备日期或阅读会话已变化")
    }
    suspend fun show(data: DailySchedule) {
        checkCurrent()
        view = data
        editing = false
    }
    suspend fun changed(data: DailySchedule) {
        DailyReminders.changed(context, bookKey)
        show(data)
    }
    fun perform(expected: DailySchedule?, work: suspend () -> Unit) {
        if (busy || positioning || view !== expected || !currentDay()) return
        busy = true
        message = null
        scope.launch(Dispatchers.Main.immediate) {
            try {
                checkCurrent()
                try {
                    work()
                } catch (e: ScheduleChanged) {
                    checkCurrent()
                    if (expected == null) throw e
                    // Discard the old selection. A fresh default page also handles a replaced, shorter plan.
                    show(api.list())
                    message = e.message
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                checkCurrent()
                view = null
                editing = false
                message = if (e is JSONException) "日程数据不完整，请重新加载。" else e.message ?: "日程加载失败。"
            } finally {
                busy = false
            }
        }
    }
    fun back() {
        val current = view
        if (!busy && !positioning && current != null && (current.portion != null || editing)) {
            perform(current) { show(api.list(current.page)) }
        } else {
            scope.cancel()
            onBack()
        }
    }
    LaunchedEffect(Unit) { perform(null) { show(api.list()) } }
    AlertDialog(
        modifier = Modifier.testTag("daily_schedule_dialog"),
        onDismissRequest = ::back,
        title = { Text(if (editing) "重排未读日程" else "阅读日程") },
        text = {
            val state = view
            val portion = state?.portion
            val listState = key(state?.page) { rememberLazyListState() }
            Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                if (busy || positioning) LinearProgressIndicator(Modifier.fillMaxWidth())
                message?.let { Text(it, Modifier.testTag("daily_schedule_error"), color = MaterialTheme.colorScheme.error) }
                when {
                    state == null -> if (!busy && message != null) {
                        reminder()
                        TextButton(onClick = { perform(null) { show(api.list()) } }, modifier = Modifier.testTag("daily_schedule_retry")) {
                            Text("重新加载")
                        }
                    }
                    editing -> Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("从第 ${state.firstUnread} 段开始，未读段每天开放一段。已读段保留原日期。")
                        val valid = validPlanDay(startOn) && startOn >= day
                        OutlinedTextField(value = startOn, onValueChange = { startOn = it }, label = { Text("起始日期") },
                            supportingText = { Text("格式 YYYY-MM-DD，最早可选 $day") }, isError = !valid,
                            enabled = !busy, singleLine = true, modifier = Modifier.fillMaxWidth().testTag("daily_schedule_start_on"))
                        Button(onClick = { perform(state) { changed(api.rewind(state, startOn)) } }, enabled = valid && !busy,
                            modifier = Modifier.testTag("daily_schedule_apply")) { Text("确认重排") }
                    }
                    portion != null -> {
                        val item = state.items.single { it.number == portion.number }
                        ScheduleDetail(portion, item, !busy && !positioning, onJump = { end ->
                            perform(state) {
                                val (chapter, target) = api.read(state, end)
                                checkCurrent()
                                onRead(chapter, target)
                            }
                        }, onMark = { perform(state) { changed(api.markRead(state)) } })
                    }
                    else -> ScheduleList(state, listState, !busy && !positioning, reminder,
                        onPage = { page -> perform(state) { show(api.list(page)) } },
                        onSelect = { number -> perform(state) { show(api.inspect(state, number)) } },
                        onRewind = { startOn = day; message = null; editing = true })
                }
            }
        },
        confirmButton = {
            TextButton(onClick = ::back, modifier = Modifier.testTag("daily_schedule_back")) {
                Text(if ((editing || view?.portion != null) && !busy && !positioning) "返回日程" else "返回每日计划")
            }
        },
    )
}

private val DailyScheduleItem.dateLabel: String
    get() = dueOn ?: if (read) "日期未记录" else "日期待定"

@Composable
private fun ScheduleList(
    state: DailySchedule, listState: LazyListState, enabled: Boolean, reminder: @Composable () -> Unit,
    onPage: (Int) -> Unit, onSelect: (Int) -> Unit, onRewind: () -> Unit,
) {
    Column {
        LazyColumn(Modifier.fillMaxWidth().weight(1f, fill = false).testTag("daily_schedule_list"), state = listState) {
            item {
                Text("${state.status.label} · 已读 ${state.readCount} / ${state.total} 段", Modifier.testTag("daily_schedule_progress"))
                Text("已到期未读 ${state.dueCount} 段", Modifier.testTag("daily_schedule_due"))
                state.firstUnread?.let { number ->
                    Text("最早未读：第 $number 段 · ${state.nextOn ?: "日期待定"}", Modifier.testTag("daily_schedule_next_on"))
                }
                reminder()
                if (state.canRewind) {
                    TextButton(onClick = onRewind, enabled = enabled, modifier = Modifier.testTag("daily_schedule_rewind")) {
                        Text("重排未读日程")
                    }
                }
            }
            items(state.items, key = { it.number }) { item ->
                val label = when {
                    item.read -> "已读 · 可重读"
                    item.available -> "未读 · 已开放"
                    state.status == DailyPlanStatus.Paused -> "未读 · 已暂停"
                    else -> "未读 · 未开放"
                }
                ListItem(
                    modifier = Modifier.fillMaxWidth().testTag("daily_schedule_row_${item.number}")
                        .clickable(enabled = enabled && item.available) { onSelect(item.number) },
                    headlineContent = { Text("第 ${item.number} 段 · ${item.chars} 字") },
                    supportingContent = { Text("${item.dateLabel} · $label") },
                )
                HorizontalDivider()
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = { onPage(state.page - 1) }, enabled = enabled && state.page > 1,
                modifier = Modifier.testTag("daily_schedule_prev")) { Text("上一页") }
            Text("${state.page} / ${state.pages}", Modifier.testTag("daily_schedule_page"))
            TextButton(onClick = { onPage(state.page + 1) }, enabled = enabled && state.page < state.pages,
                modifier = Modifier.testTag("daily_schedule_next")) { Text("下一页") }
        }
    }
}

@Composable
private fun ScheduleDetail(
    portion: DailyPortion, item: DailyScheduleItem, enabled: Boolean, onJump: (Boolean) -> Unit, onMark: () -> Unit,
) {
    Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("第 ${portion.number} 段 · ${portion.chars} 字", Modifier.testTag("daily_schedule_portion"),
            style = MaterialTheme.typography.titleMedium)
        Text("${item.dateLabel} · ${if (item.read) "已读" else "未读"}")
        for ((end, match) in listOf(false to portion.start, true to portion.end)) {
            val label = if (end) "终点" else "起点"
            Text("$label · ${match.title} · 第 ${match.anchor.paragraph + 1} 段第 ${match.start + 1} 字")
            OutlinedButton(onClick = { onJump(end) }, enabled = enabled,
                modifier = Modifier.testTag(if (end) "daily_schedule_end" else "daily_schedule_start")) {
                Text("前往$label")
            }
        }
        if (!item.read) {
            Button(onClick = onMark, enabled = enabled, modifier = Modifier.testTag("daily_schedule_mark_read")) {
                Text("标为已读")
            }
        }
    }
}
