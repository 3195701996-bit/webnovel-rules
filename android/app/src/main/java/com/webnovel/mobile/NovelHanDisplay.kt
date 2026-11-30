package com.webnovel.mobile

import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withContext
import kotlin.math.roundToInt

internal class NovelHanRequest(val mode: NovelHanMode) {
    var convert by mutableStateOf<((String) -> String)?>(null)
    var failed by mutableStateOf(false)
        private set

    fun fail() {
        convert = null
        failed = true
    }
}

internal class NovelHanSettings(private val context: Context) {
    var request by mutableStateOf(NovelHanRequest(ReaderPrefs.novelHanMode(context)))
        private set

    fun select(mode: NovelHanMode) {
        if (mode == request.mode) return
        ReaderPrefs.setNovelHanMode(context, mode)
        request = NovelHanRequest(mode)
    }

    fun retry() {
        request = NovelHanRequest(request.mode)
    }
}

@Composable
internal fun rememberNovelHanSettings(): NovelHanSettings {
    val ctx = LocalContext.current
    val settings = remember(ctx) { NovelHanSettings(ctx) }
    val request = settings.request
    LaunchedEffect(ctx, request) {
        if (request.mode == NovelHanMode.Original) return@LaunchedEffect
        try {
            request.convert = withContext(Dispatchers.IO) { loadNovelHanConverter(ctx, request.mode) }
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            request.fail()
        }
    }
    return settings
}

@Composable
internal fun NovelHanControls(settings: NovelHanSettings) {
    val request = settings.request
    Text("阅读字形")
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        for (mode in NovelHanMode.entries) {
            FilterChip(selected = request.mode == mode, onClick = { settings.select(mode) },
                modifier = Modifier.testTag("novel_script_${mode.name.lowercase()}"),
                label = { Text(mode.label) })
        }
    }
    if (request.failed) NovelHanFailure(settings)
    else if (request.mode != NovelHanMode.Original && request.convert == null)
        Text("正在加载本机字形词表…", style = MaterialTheme.typography.bodySmall)
}

@Composable
internal fun NovelHanFailure(settings: NovelHanSettings) {
    if (settings.request.failed) Row(verticalAlignment = Alignment.CenterVertically) {
        Text("字形转换失败，暂时显示原文。", style = MaterialTheme.typography.bodySmall)
        TextButton(onClick = settings::retry, modifier = Modifier.testTag("novel_script_retry")) { Text("重试") }
    }
}

@Composable
internal fun NovelHanSettings.label(source: String): String {
    if (request.convert == null || source.isEmpty()) return source
    val line = remember(source) { listOf(source) }
    return rememberHanParagraphs(line, emptySet(), this).lines.single()
}

// Dictionary phrases preserve code-point counts in both directions, including phrases
// where one character widens and a later one narrows. Equal String lengths are insufficient.
internal fun novelHanOffset(from: String, to: String, offset: Int): Int {
    if (offset <= 0) return 0
    if (offset >= from.length) return to.length
    val edge = if (Character.isSurrogatePair(from[offset - 1], from[offset])) offset - 1 else offset
    return if (from === to) edge else to.offsetByCodePoints(0, from.codePointCount(0, edge))
}

internal class NovelHanParagraphs(val lines: List<String>, val mode: NovelHanMode, val ready: Boolean)

/** Only the rendered paragraphs change. Keep the source readable during dictionary IO and on failure. */
@Composable
internal fun rememberHanParagraphs(
    source: List<String>, markers: Set<String>, settings: NovelHanSettings,
    list: LazyListState? = null, layouts: Map<Int, TextLayoutResult> = emptyMap(), firstParagraph: Int = 0,
): NovelHanParagraphs {
    var rendered by remember(source, markers) {
        mutableStateOf<Pair<NovelHanRequest, List<String>>?>(null, referentialEqualityPolicy())
    }
    val request = settings.request
    val convert = request.convert
    LaunchedEffect(source, markers, request, convert, request.failed) {
        if (convert == null && request.mode != NovelHanMode.Original && !request.failed) return@LaunchedEffect
        val next = if (convert == null) source else try {
            withContext(Dispatchers.Default) {
                source.map { line ->
                    ensureActive()
                    if (line in markers) line else convert(line)
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            request.fail()
            source
        }

        if (request !== settings.request) return@LaunchedEffect
        // Preserve the first visible source character when a paragraph rewraps. Read the
        // outgoing layout before swapping text, then wait for the incoming measurement.
        val item = list?.firstVisibleItemIndex ?: -1
        val row = item - firstParagraph
        val pixels = list?.firstVisibleItemScrollOffset ?: 0
        val before = layouts[item]
        rendered = if (convert == null || request.failed) null else request to next
        if (list == null || pixels == 0 || list.isScrollInProgress || before == null || row !in source.indices)
            return@LaunchedEffect
        val oldText = before.layoutInput.text.text
        if (next[row] == oldText) return@LaunchedEffect
        val line = before.getLineForVerticalPosition(pixels.toFloat())
        val character = novelHanOffset(oldText, next[row], before.getLineStart(line))
        val clipped = pixels - before.getLineTop(line).roundToInt()
        // A shorter layout can move the old pixel offset into the next paragraph.
        // Anchor this item for the measurement, then apply the new line's offset.
        list.requestScrollToItem(item)
        snapshotFlow {
            list.isScrollInProgress || layouts[item]?.layoutInput?.text?.text == next[row]
        }.first { it }
        if (!list.isScrollInProgress) {
            val after = layouts[item] ?: return@LaunchedEffect
            val newLine = after.getLineForOffset(character)
            list.scrollToItem(item, after.getLineTop(newLine).roundToInt() + clipped)
        }
    }
    val shown = rendered?.second ?: source
    val ready = if (request.mode == NovelHanMode.Original || request.failed) rendered == null else rendered?.first === request
    val mode = rendered?.first?.mode ?: NovelHanMode.Original
    return remember(shown, mode, ready) { NovelHanParagraphs(shown, mode, ready) }
}
