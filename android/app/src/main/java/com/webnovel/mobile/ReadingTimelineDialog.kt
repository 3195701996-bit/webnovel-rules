package com.webnovel.mobile

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Timeline
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.*
import androidx.compose.ui.input.pointer.changedToUp
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.math.abs
import kotlin.math.roundToInt

@Composable
internal fun TimelineButton(open: () -> Unit) {
    IconButton(onClick = open, modifier = Modifier.testTag("open_reading_timeline")) {
        Icon(Icons.Outlined.Timeline, contentDescription = "阅读时间线")
    }
}

internal fun timelineGroups(stops: List<TimelineStop>, distance: Float): List<IntRange> = buildList {
    var first = 0
    for (i in 1 until stops.size) {
        if (stops[i].fraction - stops[first].fraction > distance) {
            add(first until i)
            first = i
        }
    }
    if (first < stops.size) add(first until stops.size)
}

@Composable
internal fun ReadingTimelineDialog(currentId: String, currentUnit: Int, load: suspend () -> ReadingTimeline,
                                   close: () -> Unit, jump: suspend (TimelineStop) -> Unit) {
    var data by remember { mutableStateOf<ReadingTimeline?>(null) }
    var error by remember { mutableStateOf("") }
    var retry by remember { mutableIntStateOf(0) }
    LaunchedEffect(retry) {
        error = ""
        try { data = withContext(Dispatchers.IO) { load() } }
        catch (e: CancellationException) { throw e }
        catch (_: Exception) { error = "读取章节或书签失败，可返回正文或重试。" }
    }
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    fun choose(stop: TimelineStop) {
        if (busy) return
        if (!stop.chapter.available) {
            error = "本章没有可定位的本地正文，请下载后重开时间线。"
            return
        }
        busy = true
        error = ""
        scope.launch {
            try { jump(stop) }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "位置已变化，请核对。" }
            finally { busy = false }
        }
    }
    Dialog(onDismissRequest = close) {
        Surface(shape = MaterialTheme.shapes.large) {
            BoxWithConstraints(Modifier.fillMaxWidth().padding(12.dp)) {
                val trackWidth = (maxWidth - 24.dp).coerceAtLeast(1.dp)
                val density = LocalDensity.current
                val stops = data?.stops.orEmpty()
                val groups = remember(stops, trackWidth, density.fontScale) {
                    timelineGroups(stops, 16f * density.fontScale.coerceAtLeast(1f) / trackWidth.value)
                }
                var selected by remember(stops) { mutableIntStateOf(stops.indexOfLast { stop ->
                    stop.chapter.id == currentId && (stop.mark?.unit ?: 0) <= currentUnit + (data?.currentUnitOffset ?: 0)
                }.coerceAtLeast(0)) }
                var preview by remember(stops) { mutableStateOf<Int?>(null) }
                var expanded by remember(stops) { mutableStateOf<Int?>(null) }
                val at = preview ?: selected
                val active = stops.getOrNull(at)
                val list = rememberLazyListState()
                LaunchedEffect(error) {
                    if (error.isNotBlank() && stops.isNotEmpty()) list.requestScrollToItem(1)
                }
                LazyColumn(Modifier.fillMaxWidth().testTag("timeline_panel"), state = list) {
                    item {
                        Text("阅读时间线", style = MaterialTheme.typography.titleLarge)
                        TextButton(onClick = close) { Text("返回正文") }
                    }
                    if (active == null) item {
                        Text(error.ifEmpty { if (data == null) "读取章节和书签…" else "没有可定位的章节" })
                        if (error.isNotEmpty()) TextButton(onClick = { retry++ }) { Text("重试") }
                    } else {
                        item {
                            Text("按章排列，拖动预览，松手定位。", style = MaterialTheme.typography.bodySmall)
                            if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
                            if (busy) Text("正在核对位置…")
                            data?.notice?.takeIf { it.isNotBlank() }?.let { Text(it) }
                            TimelineTrack(stops, groups, at, preview = { preview = it }, select = { selected = it },
                                commit = { choose(stops[it]) })
                            Text(active.label, style = MaterialTheme.typography.titleSmall, modifier = Modifier.testTag("timeline_preview"))
                            if (active.mark != null) Text(active.location, style = MaterialTheme.typography.bodySmall)
                        }
                        groups.forEach { group ->
                            if (group.first == group.last) item {
                                TimelineRow(stops[group.first]) { choose(stops[group.first]) }
                            } else {
                                item {
                                    val count = group.last - group.first + 1
                                    val first = stops[group.first].chapter
                                    val last = stops[group.last].chapter
                                    val label = if (first.id == last.id) first.title else "${first.title} 至 ${last.title}"
                                    TextButton(onClick = { expanded = if (expanded == group.first) null else group.first },
                                        modifier = Modifier.fillMaxWidth().testTag("timeline_group_${group.first}")) {
                                        Text("$label · $count 个相邻位置 · " +
                                            if (expanded == group.first) "收起" else "展开")
                                    }
                                }
                                if (expanded == group.first) items(group.toList()) { i ->
                                    TimelineRow(stops[i]) { choose(stops[i]) }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun TimelineRow(stop: TimelineStop, open: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = open).heightIn(min = 48.dp).padding(6.dp),
        verticalArrangement = Arrangement.Center) {
        Text(stop.label)
        if (stop.mark != null) Text(stop.location, style = MaterialTheme.typography.bodySmall)
    }
}

@Composable
private fun TimelineTrack(stops: List<TimelineStop>, groups: List<IntRange>, at: Int, preview: (Int?) -> Unit,
                          select: (Int) -> Unit, commit: (Int) -> Unit) {
    val onPreview by rememberUpdatedState(preview)
    val onCommit by rememberUpdatedState(commit)
    val ink = MaterialTheme.colorScheme.primary
    val line = MaterialTheme.colorScheme.outline
    fun nearest(fraction: Float): Int {
        val found = stops.binarySearchBy(fraction) { it.fraction }
        if (found >= 0) return found
        val right = (-found - 1).coerceIn(stops.indices)
        val left = (right - 1).coerceAtLeast(0)
        return if (abs(stops[left].fraction - fraction) < abs(stops[right].fraction - fraction)) left else right
    }
    Canvas(Modifier.fillMaxWidth().height(48.dp).testTag("timeline_track").semantics {
        contentDescription = "阅读时间线滑杆"
        stateDescription = stops[at].label + "，" + stops[at].location
        progressBarRangeInfo = ProgressBarRangeInfo(at.toFloat(), 0f..stops.lastIndex.toFloat())
        setProgress { value -> onCommit(value.roundToInt().coerceIn(stops.indices)); true }
    }.onKeyEvent { event ->
        when (event.key) {
            Key.DirectionLeft, Key.DirectionRight -> {
                if (event.type == KeyEventType.KeyDown) select((at + if (event.key == Key.DirectionLeft) -1 else 1).coerceIn(stops.indices))
                true
            }
            Key.Enter, Key.DirectionCenter, Key.Spacebar -> {
                if (event.type == KeyEventType.KeyUp) onCommit(at)
                true
            }
            else -> false
        }
    }.focusable().pointerInput(stops) {
        val inset = 12.dp.toPx()
        fun target(x: Float) = nearest(((x - inset) / (size.width - 2 * inset).coerceAtLeast(1f)).coerceIn(0f, 1f))
        awaitEachGesture {
            val down = awaitFirstDown()
            down.consume()
            onPreview(target(down.position.x))
            try {
                while (true) {
                    val event = awaitPointerEvent()
                    val change = event.changes.firstOrNull { it.id == down.id } ?: break
                    if (change.isConsumed || event.changes.size != 1) break
                    val index = target(change.position.x)
                    if (change.changedToUp()) {
                        change.consume()
                        onCommit(index)
                        break
                    }
                    if (!change.pressed) break
                    onPreview(index)
                    change.consume()
                }
            } finally { onPreview(null) }
        }
    }) {
        val pad = 12.dp.toPx()
        fun x(i: Int) = pad + stops[i].fraction * (size.width - 2 * pad)
        drawLine(line, Offset(pad, center.y), Offset(size.width - pad, center.y), 2.dp.toPx())
        groups.forEach { group ->
            val pos = Offset((x(group.first) + x(group.last)) / 2, center.y)
            if (group.any { stops[it].mark == null }) drawLine(ink, pos - Offset(0f, 9.dp.toPx()), pos + Offset(0f, 9.dp.toPx()), 2.dp.toPx())
            if (group.any { stops[it].mark != null })
                drawCircle(ink, if (group.first == group.last) 3.dp.toPx() else 5.dp.toPx(), pos)
        }
        drawCircle(ink, 8.dp.toPx(), Offset(x(at), center.y))
    }
}
