package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import java.text.DateFormat
import java.util.Date
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun ReadingPositionEntry(open: () -> Unit) {
    TextButton(onClick = open, modifier = Modifier.heightIn(min = 48.dp).testTag("position_entry")) {
        Text("找回其他版本的阅读位置")
    }
}

private data class PositionQuery(val query: String = "", val offsets: List<Int> = listOf(0)) {
    val offset get() = offsets.last()
}

private fun PositionWork.caption() = listOf(source, key).filter(String::isNotBlank).joinToString(" · ")

@Composable
private fun RecordSummary(record: PositionRecord) {
    Text(record.title, style = MaterialTheme.typography.titleMedium)
    Text(listOf(record.chapter, record.position).filter(String::isNotBlank).joinToString(" · "))
    val date = remember(record.updatedSeconds) {
        record.updatedSeconds?.takeIf { it > 0 }?.let { DateFormat.getDateTimeInstance().format(Date(it * 1000)) }
    }
    Text(listOfNotNull(date, record.work.caption()).joinToString(" · "), style = MaterialTheme.typography.bodySmall)
}

@Composable
internal fun ReadingPositionDialog(gateway: MangaSearchGateway, ep: EngineEndpoint, work: PositionWork, title: String,
                                   reloadCatalog: (() -> Unit)? = null, close: (refreshDetail: Boolean) -> Unit) = key(ep, work) {
    val online = work.targetJson != null
    val api = remember(gateway) { ReadingPositionApi(gateway, ep.port, work) }
    var previous by remember { mutableStateOf<PositionWork?>(null) }
    var oldQuery by remember { mutableStateOf(PositionQuery()) }
    var chapterQuery by remember { mutableStateOf(PositionQuery()) }
    val old = previous
    val query = if (old == null) oldQuery else chapterQuery
    fun setQuery(value: PositionQuery) { if (old == null) oldQuery = value else chapterQuery = value }

    var input by remember(old, query.query) { mutableStateOf(query.query) }
    var reload by remember { mutableIntStateOf(0) }
    var history by remember(old, query, reload) { mutableStateOf<PositionResults<PositionRecord>?>(null) }
    var preview by remember(old, query, reload) { mutableStateOf<PositionPreview?>(null) }
    var error by remember(old, query, reload) { mutableStateOf("") }
    var chosen by remember(old, query, reload) { mutableStateOf<PositionChapter?>(null) }
    var keep by remember(chosen) { mutableStateOf<Boolean?>(null) }
    var saving by remember { mutableStateOf(false) }
    var attempted by remember { mutableStateOf(false) }
    var saved by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    LaunchedEffect(old, query, reload) {
        try {
            if (old == null) history = api.history(query.query, query.offset)
            else preview = api.preview(old, query.query, query.offset)
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "读取失败" }
    }

    val ref = chosen
    val proof = preview
    val result = if (old == null) history else proof?.chapters
    val closeDialog = { if (!saving) close(attempted) }
    val back = {
        if (!saving) when {
            saved.isNotEmpty() -> close(attempted)
            ref != null -> chosen = null
            old != null -> previous = null
            else -> close(attempted)
        }
    }
    Dialog(onDismissRequest = back, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        val focus = LocalFocusManager.current
        fun search() {
            focus.clearFocus()
            setQuery(PositionQuery(input.trim()))
        }
        Surface(Modifier.widthIn(max = 560.dp).fillMaxWidth().fillMaxHeight()) {
            Column(Modifier.safeDrawingPadding().imePadding().padding(horizontal = 16.dp)) {
                Row {
                    TextButton(onClick = closeDialog, enabled = !saving) { Text(if (online) "返回目录" else "返回详情") }
                    if (old != null && saved.isEmpty()) TextButton(onClick = back, enabled = !saving) {
                        Text(if (ref == null) "重选旧版本" else "重选目标章")
                    }
                }
                val list = key(old, ref, query, reload, saved) { rememberLazyListState() }
                LazyColumn(Modifier.fillMaxSize().testTag("position_list"), state = list,
                    contentPadding = PaddingValues(bottom = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    item { Text(if (online) "从其他版本迁入阅读位置" else "找回其他版本的阅读位置", style = MaterialTheme.typography.titleLarge) }
                    item { Text("本版本 · $title\n${work.caption()}", style = MaterialTheme.typography.bodyMedium) }
                    when {
                        saved.isNotEmpty() -> item {
                            Text("已更新本版本的续读位置 · $saved", Modifier.semantics { liveRegion = LiveRegionMode.Polite }.testTag("position_saved"))
                        }
                        error.isNotEmpty() -> item {
                            Text(error, Modifier.semantics { liveRegion = LiveRegionMode.Polite }.testTag("position_error"))
                            TextButton(onClick = { reload++ }) { Text("重新读取") }
                            reloadCatalog?.let { refresh -> TextButton(onClick = refresh) { Text("重新读取来源目录") } }
                        }
                        result == null -> item { Text("正在读取阅读位置…") }
                        else -> {
                            if (proof != null) {
                                item { Text("旧版本的位置"); RecordSummary(proof.old) }
                                item {
                                    Text("本版本的现有位置")
                                    proof.current?.let { RecordSummary(it) } ?: Text("尚无阅读位置")
                                }
                            }
                            if (ref != null && proof != null && old != null) {
                                item {
                                    Text("目标章 · ${ref.index} · ${ref.name}", style = MaterialTheme.typography.titleMedium)
                                    Column(Modifier.selectableGroup()) {
                                        for (option in listOf(false, true)) {
                                            val allowed = !saving && (!option || ref.canKeep)
                                            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                                .selectable(selected = keep == option, enabled = allowed, role = Role.RadioButton,
                                                    onClick = { keep = option }).testTag(if (option) "position_previous" else "position_start"),
                                                verticalAlignment = Alignment.CenterVertically) {
                                                RadioButton(selected = keep == option, onClick = null, enabled = allowed)
                                                Text(if (option) "沿用旧章内位置" else "从所选章开头继续", Modifier.padding(start = 8.dp))
                                            }
                                        }
                                    }
                                    if (!ref.canKeep) Text("此章无法沿用旧章内位置。")
                                    Text(if (online) "保存后，下载这个来源的版本即可从所选章续读。" else "确认后只更新本版本的续读位置，保留已有的已读记录。")
                                }
                                item {
                                    Button(onClick = {
                                        val choice = keep ?: return@Button
                                        if (saving) return@Button
                                        saving = true
                                        attempted = true
                                        scope.launch {
                                            try { saved = api.apply(old, proof, ref, choice) }
                                            catch (e: CancellationException) { throw e }
                                            catch (e: Exception) {
                                                chosen = null
                                                preview = null
                                                error = e.message ?: "未能核对保存结果，请重新读取。"
                                            } finally { saving = false }
                                        }
                                    }, enabled = !saving && keep != null, modifier = Modifier.testTag("position_apply")) {
                                        Text(if (saving) "正在保存…" else "确认使用此位置")
                                    }
                                }
                            } else {
                                item {
                                    Text(if (old == null) "选择旧版本的阅读记录" else "选择本版本的目标章节",
                                        style = MaterialTheme.typography.titleMedium)
                                    OutlinedTextField(input, { input = it }, Modifier.fillMaxWidth().testTag("position_query"),
                                        label = { Text(if (old == null) "查找旧版本" else "查找章节") }, singleLine = true,
                                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                                        keyboardActions = KeyboardActions(onSearch = { search() }))
                                    TextButton(onClick = ::search) { Text("搜索") }
                                }
                                if (result.rows.isEmpty()) item { Text(if (old == null) "没有符合条件的旧阅读记录。" else "没有符合条件的章节。") }
                                else item { Text("显示 ${query.offset + 1}–${query.offset + result.rows.size}，共 ${result.total} 项") }
                                if (old == null) items(history?.rows.orEmpty(), key = { it.work.json().toString() }) { row ->
                                    OutlinedCard(onClick = { chapterQuery = PositionQuery(); previous = row.work },
                                        modifier = Modifier.fillMaxWidth().testTag("position_record:" + row.work.key)) {
                                        Column(Modifier.padding(12.dp)) { RecordSummary(row) }
                                    }
                                } else if (proof != null) {
                                    val suggested = proof.suggestion
                                    val rows = proof.chapters.rows
                                    val showExtra = suggested != null && query.offset == 0 && query.query.isEmpty() && rows.none { it.id == suggested.id }
                                    val options = if (showExtra) listOfNotNull(suggested) + rows else rows
                                    items(options, key = { it.id }) { ch ->
                                        TextButton(onClick = { chosen = ch }, modifier = Modifier.fillMaxWidth().testTag("position_chapter:" + ch.id)) {
                                            Text((if (ch.id == suggested?.id) "建议章节 · " else "") + "${ch.index} · ${ch.name}")
                                        }
                                    }
                                }
                                if (query.offsets.size > 1 || result.next != null) item {
                                    Row {
                                        TextButton(enabled = query.offsets.size > 1, onClick = { setQuery(query.copy(offsets = query.offsets.dropLast(1))) }) { Text("上一页") }
                                        TextButton(enabled = result.next != null, onClick = {
                                            result.next?.let { setQuery(query.copy(offsets = query.offsets + it)) }
                                        }) { Text("下一页") }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
