package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.withContext

// Clip to complete painted lines. Padded rows, a composed prefetch and an illustration
// are not evidence of reading. Convert the two display edges back to raw Unicode scalars.
internal fun visibleRecapFrame(state: LazyListState, layouts: Map<Int, TextLayoutResult>,
    display: NovelHanParagraphs, first: Int, markers: Set<String>, shift: Int): List<RecapSpan> {
    if (state.isScrollInProgress || !display.ready) return emptyList()
    val info = state.layoutInfo
    return info.visibleItemsInfo.mapNotNull { item ->
        val n = item.index - first
        val row = display.paragraphs.getOrNull(n) ?: return@mapNotNull null
        val layout = layouts[item.index] ?: return@mapNotNull null
        if (n + shift < 0 || row.source in markers || layout.layoutInput.text.text != row.text || layout.lineCount == 0)
            return@mapNotNull null
        val top = (info.viewportStartOffset - item.offset).coerceAtLeast(0)
        val bottom = minOf(info.viewportEndOffset - item.offset, layout.size.height)
        if (bottom <= top) return@mapNotNull null
        var a = layout.getLineForVerticalPosition(top.toFloat())
        var b = layout.getLineForVerticalPosition((bottom - 1).toFloat())
        if (layout.getLineTop(a) < top) a++
        if (layout.getLineBottom(b) > bottom) b--
        if (a > b) return@mapNotNull null
        // At an edge inside an expanded alias, exclude the partially visible substitution.
        val start = row.sourceOffset(layout.getLineStart(a), end = true)
        val end = row.sourceOffset(layout.getLineEnd(b, visibleEnd = true))
        if (start >= end) null else RecapSpan(n + shift, row.source.codePointCount(0, start), row.source.codePointCount(0, end))
    }
}

@Composable
internal fun RecordRecapViewport(page: RecapPage, state: LazyListState, layouts: Map<Int, TextLayoutResult>,
    display: NovelHanParagraphs, first: Int, markers: Set<String>, visible: Boolean) {
    if (LocalPrivateReading.current) return
    if (!page.chapter.downloaded || page.chapter.url.isBlank() || page.chapter.revision.isBlank()) return
    val ctx = LocalContext.current
    val store = remember(ctx, page.key) { NovelRecapStore(ctx, page.key) }
    val view = LocalView.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val stage by lifecycle.currentStateFlow.collectAsState()
    val focused = LocalWindowInfo.current.isWindowFocused
    val shown by rememberUpdatedState(display)
    val active = visible && focused && stage == Lifecycle.State.RESUMED
    var problem by remember(page) { mutableStateOf("") }
    var attempt by remember(page) { mutableIntStateOf(0) }
    LaunchedEffect(page, state, active, attempt) {
        if (!active) return@LaunchedEffect
        try {
            val (edition, address) = withContext(Dispatchers.IO) {
                store.edition() to page.chapter.recapAddress
            }
            checkNotNull(address) { "无法核对磁盘正文的段落位置。" }
            snapshotFlow { visibleRecapFrame(state, layouts, shown, first, markers, address.paragraphShift) }.collectLatest { frame ->
                if (frame.isEmpty()) return@collectLatest
                delay(350)
                if (!view.hasWindowFocus() || lifecycle.currentState != Lifecycle.State.RESUMED ||
                    frame != visibleRecapFrame(state, layouts, shown, first, markers, address.paragraphShift)) return@collectLatest
                withContext(NonCancellable + Dispatchers.IO) { store.append(edition, page.chapter.url, address.revision, frame) }
                try {
                    page.gateway?.let { store.flush(edition, it, page.port) }
                    problem = ""
                } catch (e: CancellationException) { throw e }
                  catch (e: Exception) { problem = e.message ?: "回顾记录尚未同步" }
            }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { problem = e.message ?: "无法保存回顾记录" }
    }
    if (active && problem.isNotEmpty()) TextButton(onClick = { attempt++ },
        modifier = Modifier.testTag("recap_record_retry").semantics {
            contentDescription = "回顾记录暂未保存：$problem。点按重试。"
        }, colors = ButtonDefaults.textButtonColors(contentColor = WnColors.danger)) {
        Text("重试回顾", maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

private data class RecapEntry(val index: Int, val title: String, val quote: String)
private data class RecapReport(val entries: List<RecapEntry>, val note: String)

@Composable
internal fun NovelRecapButton(open: () -> Unit) {
    TextButton(onClick = open, modifier = Modifier.heightIn(min = 48.dp).testTag("novel_recap")) { Text("前情回顾") }
}

@Composable
internal fun NovelRecapDialog(key: String, gateway: EngineGateway? = null, port: Int = 0, dismiss: () -> Unit) {
    val ctx = LocalContext.current
    var attempt by remember { mutableIntStateOf(0) }
    val state by produceState<Result<RecapReport>?>(null, key, gateway, port, attempt) {
        value = null
        value = try {
            Result.success(withContext(Dispatchers.IO) {
                val store = NovelRecapStore(ctx, key)
                val edition = store.edition()
                if (gateway == null) {
                    val n = store.count(edition)
                    RecapReport(emptyList(), "本机引擎未就绪。待核对 $n 个阅读画面，引擎恢复后可查看回顾。")
                } else {
                    store.flush(edition, gateway, port)
                    val data = recapResult(gateway.httpText(port, bookPath(key, "/recap")))
                    val rows = data.getJSONArray("entries")
                    val entries = List(rows.length()) { i ->
                        val row = rows.getJSONObject(i)
                        RecapEntry(row.getInt("index"), row.getString("title"), row.getString("quote"))
                    }
                    val note = data.getString("note").ifBlank { if (data.getInt("skipped") > 0) "部分片段已略过。" else "" }
                    RecapReport(entries, note)
                }
            })
        } catch (e: CancellationException) { throw e }
          catch (e: Exception) { Result.failure(e) }
    }
    AlertDialog(onDismissRequest = dismiss, title = { Text("无剧透前情回顾") }, text = {
        val report = state?.getOrNull()
        when {
            state == null -> Text("正在核对阅读记录…")
            report == null -> Column {
                Text(state?.exceptionOrNull()?.message ?: "暂时无法读取回顾")
                TextButton(onClick = { attempt++ }) { Text("重试") }
            }
            else -> LazyColumn(Modifier.testTag("recap_entries"), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                if (report.note.isNotBlank()) item { Text(report.note) }
                items(report.entries) { entry -> Column {
                    Text("第 ${entry.index} 章 · ${entry.title}", style = MaterialTheme.typography.titleSmall)
                    Text(entry.quote)
                } }
            }
        }
    }, confirmButton = { TextButton(onClick = dismiss) { Text("关闭") } })
}
