package com.webnovel.mobile

import android.os.SystemClock
import android.view.ViewTreeObserver
import androidx.compose.foundation.interaction.DragInteraction
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

internal val LocalNovelReadingClock = staticCompositionLocalOf<() -> Long> { SystemClock::elapsedRealtime }

@Composable
internal fun NovelReadingPaceEditor(pace: NovelReadingPace, onSave: (NovelReadingPace) -> Unit) {
    var cjk by rememberSaveable(pace) { mutableStateOf(pace.cjkCpm.toString()) }
    var words by rememberSaveable(pace) { mutableStateOf(pace.wpm.toString()) }
    val range = NovelReadingPace.MIN..NovelReadingPace.MAX
    fun valid(text: String) = text.toIntOrNull() in range
    @Composable fun field(value: String, change: (String) -> Unit, label: String, tag: String) {
        OutlinedTextField(value, change, singleLine = true, label = { Text(label) },
            modifier = Modifier.fillMaxWidth().testTag(tag), isError = !valid(value),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
    }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("每项可设为 50 至 1500 的整数", style = MaterialTheme.typography.bodySmall)
        field(cjk, { cjk = it }, "中日韩文字（字/分钟）", "reading_cjk_cpm")
        field(words, { words = it }, "其他文字（词/分钟）", "reading_wpm")
        OutlinedButton(enabled = valid(cjk) && valid(words),
            onClick = { onSave(NovelReadingPace(cjk.toInt(), words.toInt())) }) { Text("保存速度") }
    }
}

@Composable
internal fun NovelTimedGuidedViewport(
    guide: NovelGuidePrefs, title: String,
    paragraphs: List<String>, images: Set<String>, state: LazyListState, layouts: Map<Int, TextLayoutResult>,
    firstParagraphItem: Int, display: NovelHanParagraphs, visible: Boolean, ink: Color, reported: NovelReadingUnits? = null,
    shownImages: Map<Int, Boolean>, countMarkers: Set<String> = images, positioned: Boolean = false, restoredEnd: Boolean = false,
    recap: RecapPage? = null, content: @Composable (NovelGuideMark?) -> Unit,
) {
    val ctx = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val nowMs = LocalNovelReadingClock.current
    var pace by remember(ctx) { mutableStateOf(NovelReadingPace.load(ctx)) }
    val index by produceState<NovelReadingIndex?>(null, paragraphs, countMarkers, title) {
        value = withContext(Dispatchers.Default) { NovelReadingIndex(paragraphs, countMarkers, title) }
    }
    var manuallyFinished by rememberSaveable { mutableStateOf(false) }
    var moved by remember { mutableStateOf(false) }
    LaunchedEffect(state) {
        state.interactionSource.interactions.collect { if (it is DragInteraction.Start) moved = true }
    }
    val remaining by remember(state, layouts, index, reported, positioned, restoredEnd, display) {
        derivedStateOf {
            val text = index ?: return@derivedStateOf null
            val info = state.layoutInfo
            if (info.visibleItemsInfo.isEmpty()) return@derivedStateOf if (paragraphs.isEmpty()) NovelReadingTime.zero else null
            if ((manuallyFinished && !state.canScrollForward) || (!state.canScrollForward &&
                (state.canScrollBackward && (!positioned || moved) || restoredEnd && !moved)))
                return@derivedStateOf NovelReadingTime.zero
            // Use the same reading edge as publication/search anchors. A previous item's trailing
            // padding can still be visible above this edge after scrollToItem(paragraph).
            val first = state.firstVisibleItemIndex
            val y = state.firstVisibleItemScrollOffset
            val layout = layouts[first]
            val character = when {
                y <= 0 || layout == null -> 0
                y >= layout.size.height -> Int.MAX_VALUE
                else -> {
                    val start = layout.getLineStart(layout.getLineForVerticalPosition(y.toFloat()))
                    val paragraph = display.paragraphs.getOrNull(first - firstParagraphItem)
                    if (paragraph?.text == layout.layoutInput.text.text) paragraph.sourceOffset(start) else 0
                }
            }
            val consumed = text.read(first - firstParagraphItem, character)
            (reported ?: text.total).minusRead(consumed)
        }
    }
    var dialog by rememberSaveable { mutableStateOf(false) }
    val bodyInView by remember(state, layouts, shownImages, firstParagraphItem) {
        derivedStateOf {
            val info = state.layoutInfo
            info.visibleItemsInfo.any { item ->
                val text = layouts[item.index]
                val height = if (shownImages[item.index] == true) item.size
                    else text?.takeIf { it.layoutInput.text.isNotBlank() }?.size?.height ?: 0
                item.index >= firstParagraphItem && height > 0 && item.offset < info.viewportEndOffset &&
                    item.offset + height > info.viewportStartOffset
            }
        }
    }
    VisibleReading("novel", visible && !dialog && bodyInView)
    var sample by remember { mutableStateOf<NovelReadingSample?>(null) }
    val view = LocalView.current
    val session = sample
    var timing by remember(session) { mutableStateOf(false) }
    if (session != null) {
        val sync by rememberUpdatedState { focused: Boolean ->
            val foreground = visible && !dialog && focused && owner.lifecycle.currentState == Lifecycle.State.RESUMED
            session.update(nowMs(), foreground, remaining)
            timing = session.running
        }
        DisposableEffect(view, owner, session) {
            // RESUME and window focus arrive independently, particularly when returning from a
            // dialog or another activity. Charge time at the actual event, even between frames.
            val tree = view.viewTreeObserver
            val focusObserver = ViewTreeObserver.OnWindowFocusChangeListener { focused -> sync(focused) }
            val lifecycleObserver = LifecycleEventObserver { _, _ -> sync(view.hasWindowFocus()) }
            tree.addOnWindowFocusChangeListener(focusObserver)
            owner.lifecycle.addObserver(lifecycleObserver)
            sync(view.hasWindowFocus())
            onDispose {
                owner.lifecycle.removeObserver(lifecycleObserver)
                if (tree.isAlive) tree.removeOnWindowFocusChangeListener(focusObserver)
                // The list may already have a new chapter or jump position. Never sample it here.
                session.pause(nowMs())
            }
        }
        LaunchedEffect(session, visible, dialog, index, reported) {
            snapshotFlow { remaining }.collect { sync(view.hasWindowFocus()) }
        }
    }

    Column(Modifier.fillMaxSize()) {
        Box(Modifier.weight(1f)) {
            NovelGuidedViewport(guide, state, layouts, paragraphs, images, firstParagraphItem, ink, content)
        }
        val minutes = remaining?.let { (it.estimatedSeconds(pace) + 59) / 60 }
        val label = when (minutes) {
            null -> "正在估算本章用时"
            0L -> "本章剩余 0 分钟"
            else -> "本章约剩 ${minutes} 分钟"
        }
        // Recovery shares the existing time-control row. Its focus-dependent
        // visibility must not insert another row above the reading viewport.
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        TextButton(onClick = {
            dialog = true
            session?.pause(nowMs(), remaining)
            timing = false
        }, modifier = Modifier.weight(1f).heightIn(min = 48.dp).testTag("novel_reading_time").semantics {
            if (session != null) stateDescription = if (timing) "实测计时中" else "实测已暂停"
        },
            colors = ButtonDefaults.textButtonColors(contentColor = ink)) {
            Icon(Icons.Outlined.Schedule, contentDescription = null, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
            Text(label, Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.width(8.dp))
            Text(if (sample == null) "阅读速度" else "查看实测", style = MaterialTheme.typography.labelMedium,
                maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        if (recap != null) RecordRecapViewport(recap, state, layouts, display, firstParagraphItem, countMarkers, visible && !dialog)
        }
    }

    if (dialog) {
        fun save(value: NovelReadingPace, measured: NovelReadingUnits? = null) {
            value.persist(ctx, measured)
            pace = value
            sample = null
            dialog = false
        }
        AlertDialog(onDismissRequest = { dialog = false }, title = { Text("阅读速度") },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    NovelReadingPaceEditor(pace) { save(it) }
                    HorizontalDivider()
                    Text("实测校准", style = MaterialTheme.typography.titleSmall)
                    val suggestion = session?.suggestion(pace)
                    Text(if (session == null) pace.calibrationNote(ctx) + "开始后照常阅读、滚动，再点页脚查看实测。"
                        else "本次前台阅读 ${session.elapsedMs / 1000} 秒，已读 ${session.read.cjkChars} 字、${session.read.words} 词。",
                        modifier = Modifier.testTag("novel_calibration_summary"))
                    if (suggestion == null)
                        Text("样本不足 30 秒或 30 个字词时，继续按设定速度估算。切后台或打开面板会暂停计时。",
                            style = MaterialTheme.typography.bodySmall)
                    if (suggestion != null) {
                        Text("建议 ${suggestion.cjkCpm} 字/分钟、${suggestion.wpm} 词/分钟。" +
                            if (session.read.cjkChars > 0 && session.read.words > 0) "混合段落按原速率比例折算。" else "")
                        Button(onClick = { save(suggestion, session.read) }) { Text("采用实测速率") }
                    }
                    if (session == null) {
                        OutlinedButton(enabled = remaining?.let { it != NovelReadingTime.zero } == true, onClick = {
                            sample = NovelReadingSample()
                            dialog = false
                        }) { Text("开始本章实测") }
                    } else {
                        TextButton(onClick = { sample = null }) { Text("清除本次样本") }
                    }
                    if (remaining?.let { it != NovelReadingTime.zero } == true &&
                        !state.canScrollForward) {
                        OutlinedButton(onClick = {
                            val rest = remaining
                            if (rest != null) sample?.apply {
                                resume(nowMs(), rest)
                                pause(nowMs(), NovelReadingTime.zero)
                            }
                            manuallyFinished = true
                            dialog = false
                        }) { Text("已读到章末") }
                    }
                }
            }, confirmButton = { TextButton(onClick = { dialog = false }) { Text("关闭") } })
    }
}
