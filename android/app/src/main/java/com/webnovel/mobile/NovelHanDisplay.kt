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
internal fun NovelHanSettings.label(source: String, rules: List<NovelAlias>): String {
    if (source.isEmpty() || (rules.isEmpty() && request.convert == null)) return source
    val line = remember(source) { listOf(source) }
    return rememberHanParagraphs(line, emptySet(), this, rules).paragraphs.single().text
}

internal class NovelHanParagraphs(
    val paragraphs: List<NovelDisplayParagraph>, val mode: NovelHanMode, val ready: Boolean,
)

private class RenderedParagraphs(
    val request: NovelHanRequest, val rules: List<NovelAlias>, val mode: NovelHanMode,
    val paragraphs: List<NovelDisplayParagraph>,
)

@Composable
internal fun rememberHanParagraphs(
    source: List<String>, imageTokens: Set<String>, settings: NovelHanSettings,
    rules: List<NovelAlias> = emptyList(), list: LazyListState? = null,
    layouts: Map<Int, TextLayoutResult> = emptyMap(), firstParagraph: Int = 0,
): NovelHanParagraphs {
    val original = remember(source) { source.map { NovelDisplayParagraph(it) } }
    var rendered by remember(source, imageTokens) { mutableStateOf<RenderedParagraphs?>(null) }
    val request = settings.request
    val convert = request.convert
    val mode = if (convert == null) NovelHanMode.Original else request.mode
    val needsTransform = convert != null || rules.isNotEmpty()
    LaunchedEffect(source, imageTokens, request, convert, rules) {
        val next = if (!needsTransform) original else try {
            withContext(Dispatchers.Default) {
                val transform = NovelDisplayTransform(rules, convert)
                source.map { paragraph ->
                    ensureActive()
                    transform.paragraph(paragraph, imageTokens)
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            if (convert == null) throw e
            request.fail()
            return@LaunchedEffect
        }
        if (request !== settings.request) return@LaunchedEffect
        val item = list?.firstVisibleItemIndex ?: -1
        val row = item - firstParagraph
        val pixels = list?.firstVisibleItemScrollOffset ?: 0
        val before = layouts[item]
        val old = (rendered?.paragraphs ?: original).getOrNull(row)
        rendered = if (needsTransform) RenderedParagraphs(request, rules, mode, next) else null
        if (list == null || pixels == 0 || list.isScrollInProgress || before == null || old == null ||
            before.layoutInput.text.text != old.text || next[row].text == old.text) return@LaunchedEffect
        val line = before.getLineForVerticalPosition(pixels.toFloat())
        val sourceOffset = old.sourceOffset(before.getLineStart(line))
        val character = next[row].displayOffset(sourceOffset)
        val clipped = pixels - before.getLineTop(line).roundToInt()
        list.requestScrollToItem(item)
        snapshotFlow {
            list.isScrollInProgress || layouts[item]?.layoutInput?.text?.text == next[row].text
        }.first { it }
        if (!list.isScrollInProgress) {
            val after = layouts[item] ?: return@LaunchedEffect
            val newLine = after.getLineForOffset(character)
            list.scrollToItem(item, after.getLineTop(newLine).roundToInt() + clipped)
        }
    }
    val frame = rendered
    val dictionaryReady = request.mode == NovelHanMode.Original || convert != null || request.failed
    val ready = dictionaryReady && if (!needsTransform) frame == null
        else frame?.request === request && frame.rules == rules && frame.mode == mode
    return remember(frame, original, ready) {
        NovelHanParagraphs(frame?.paragraphs ?: original, frame?.mode ?: NovelHanMode.Original, ready)
    }
}
