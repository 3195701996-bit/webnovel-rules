package com.webnovel.mobile

import android.content.Context
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlin.math.roundToInt

internal enum class NovelGuideMode(val label: String) {
    Off("关闭辅助"), Line("行标尺"), Paragraph("逐段聚焦")
}

internal data class NovelGuidePrefs(val mode: NovelGuideMode = NovelGuideMode.Off, val percent: Int = 35) {
    companion object {
        const val MIN = 15
        const val MAX = 85
    }
}

internal class NovelGuideSettings(ctx: Context) {
    private val store = ctx.getSharedPreferences("novel_reading_guide", Context.MODE_PRIVATE)
    var value by mutableStateOf(NovelGuidePrefs(
        NovelGuideMode.entries.find { it.name == store.getString("mode", null) } ?: NovelGuideMode.Off,
        store.getInt("position", 35).coerceIn(NovelGuidePrefs.MIN, NovelGuidePrefs.MAX),
    ))
        private set

    fun update(prefs: NovelGuidePrefs) {
        value = prefs
        store.edit().putString("mode", prefs.mode.name).putInt("position", prefs.percent).apply()
    }
}

@Composable
internal fun rememberNovelGuideSettings(): NovelGuideSettings {
    val context = LocalContext.current.applicationContext
    return remember(context) { NovelGuideSettings(context) }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun NovelGuideControls(settings: NovelGuideSettings) {
    val prefs = settings.value
    Text("阅读辅助", color = WnColors.ink)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        NovelGuideMode.entries.forEach { mode ->
            FilterChip(selected = prefs.mode == mode, onClick = { settings.update(prefs.copy(mode = mode)) },
                label = { Text(mode.label) })
        }
    }
    when (prefs.mode) {
        NovelGuideMode.Off -> Unit
        NovelGuideMode.Line -> {
            Text("标尺位置 · 距正文顶部 ${prefs.percent}%", color = WnColors.ink)
            Slider(value = prefs.percent.toFloat(), onValueChange = { settings.update(prefs.copy(percent = it.roundToInt())) },
                valueRange = NovelGuidePrefs.MIN.toFloat()..NovelGuidePrefs.MAX.toFloat(),
                modifier = Modifier.semantics { contentDescription = "标尺位置" })
        }
        NovelGuideMode.Paragraph -> Text("滚动时聚焦顶部段落，也可用「上一段」「下一段」逐段阅读。",
            color = WnColors.inkDim, style = MaterialTheme.typography.bodySmall)
    }
}

internal data class NovelGuideMark(val item: Int, val line: Int? = null, val top: Float = 0f, val bottom: Float = 0f)

internal fun NovelGuideMark?.textColor(item: Int, ink: Color, paper: Color): Color =
    if (this != null && line == null && this.item != item) lerp(ink, paper, 0.24f) else ink

internal fun Modifier.novelGuideMark(item: Int, mark: NovelGuideMark?, ink: Color): Modifier {
    if (mark == null || mark.item != item) return this
    val description = mark.line?.let { "标尺在段内第 ${it + 1} 行" } ?: "当前聚焦段落"
    return semantics { stateDescription = description }.drawBehind {
        val top = if (mark.line == null) 0f else mark.top
        val bottom = if (mark.line == null) size.height else mark.bottom
        drawRect(ink.copy(alpha = 0.09f), Offset(0f, top), Size(size.width, bottom - top))
        if (mark.line != null) {
            val stroke = 1.dp.toPx()
            drawLine(ink.copy(alpha = 0.48f), Offset(0f, bottom - stroke / 2),
                Offset(size.width, bottom - stroke / 2), stroke)
        }
    }
}

/** Coordinates are in lazy-list pixels, including its negative leading content padding. */
internal fun guideSampleY(aim: Int, viewportStart: Int, viewportEnd: Int, textTop: Int, height: Int): Int? {
    val start = maxOf(viewportStart, textTop)
    val end = minOf(viewportEnd, textTop + height)
    return if (start < end) aim.coerceIn(start, end - 1) else null
}

internal fun adjacentGuideItem(paragraphs: List<String>, images: Set<String>, first: Int, item: Int, step: Int): Int? {
    val indices = if (step > 0) maxOf(0, item - first + 1)..paragraphs.lastIndex
                  else minOf(paragraphs.lastIndex, item - first - 1) downTo 0
    return indices.firstOrNull { paragraphs[it] !in images }?.plus(first)
}

private data class ManualFocus(val item: Int, val firstVisible: Int, val scrollOffset: Int)

@Composable
internal fun NovelGuidedViewport(
    prefs: NovelGuidePrefs, state: LazyListState, layouts: Map<Int, TextLayoutResult>,
    paragraphs: List<String>, images: Set<String>, firstParagraphItem: Int,
    ink: Color, content: @Composable (NovelGuideMark?) -> Unit,
) {
    var manual by remember(prefs.mode, state) { mutableStateOf<ManualFocus?>(null) }
    LaunchedEffect(manual, state) {
        val anchor = manual ?: return@LaunchedEffect
        snapshotFlow { state.firstVisibleItemIndex != anchor.firstVisible ||
            state.firstVisibleItemScrollOffset != anchor.scrollOffset }.first { it }
        manual = null
    }
    val mark by remember(prefs, state, layouts, paragraphs, firstParagraphItem) {
        derivedStateOf {
            if (prefs.mode == NovelGuideMode.Off) return@derivedStateOf null
            val info = state.layoutInfo
            val start = info.viewportStartOffset
            val end = info.viewportEndOffset
            val aim = if (prefs.mode == NovelGuideMode.Line) start + (end - start) * prefs.percent / 100 else 0
            val pinned = manual?.takeIf { it.firstVisible == state.firstVisibleItemIndex &&
                it.scrollOffset == state.firstVisibleItemScrollOffset }?.item
            var nearest: NovelGuideMark? = null
            var distance = Int.MAX_VALUE
            for (item in info.visibleItemsInfo) {
                if (item.index - firstParagraphItem !in paragraphs.indices) continue
                val layout = layouts[item.index] ?: continue // illustrations have no text layout
                val y = guideSampleY(aim, start, end, item.offset, layout.size.height) ?: continue
                if (item.index == pinned) return@derivedStateOf NovelGuideMark(item.index)
                val delta = kotlin.math.abs(y - aim)
                if (delta >= distance) continue
                distance = delta
                nearest = if (prefs.mode == NovelGuideMode.Paragraph) NovelGuideMark(item.index) else {
                    val line = layout.getLineForVerticalPosition((y - item.offset).toFloat())
                    NovelGuideMark(item.index, line, layout.getLineTop(line), layout.getLineBottom(line))
                }
            }
            nearest
        }
    }
    val scope = rememberCoroutineScope()
    Column(Modifier.fillMaxSize()) {
        Box(Modifier.weight(1f)) { content(mark) }
        if (prefs.mode == NovelGuideMode.Paragraph) {
            val current = mark?.item ?: state.firstVisibleItemIndex
            fun stepTo(item: Int) {
                scope.launch {
                    val info = state.layoutInfo
                    val visible = info.visibleItemsInfo.find { it.index == item }
                    if (visible == null || visible.offset < info.viewportStartOffset ||
                        visible.offset + visible.size > info.viewportEndOffset) state.scrollToItem(item)
                    manual = ManualFocus(item, state.firstVisibleItemIndex, state.firstVisibleItemScrollOffset)
                }
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically) {
                val prev = adjacentGuideItem(paragraphs, images, firstParagraphItem, current, -1)
                val next = adjacentGuideItem(paragraphs, images, firstParagraphItem, current, 1)
                val colors = ButtonDefaults.textButtonColors(contentColor = ink, disabledContentColor = ink.copy(alpha = 0.38f))
                TextButton(onClick = { prev?.let(::stepTo) }, enabled = prev != null, colors = colors) { Text("上一段") }
                Text(mark?.let { "第 ${it.item - firstParagraphItem + 1} 段" }.orEmpty(),
                    color = ink, style = MaterialTheme.typography.labelSmall)
                TextButton(onClick = { next?.let(::stepTo) }, enabled = next != null, colors = colors) { Text("下一段") }
            }
        }
    }
}
