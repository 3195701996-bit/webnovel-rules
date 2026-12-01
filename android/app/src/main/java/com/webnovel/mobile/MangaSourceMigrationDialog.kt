package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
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
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

private data class MigrationQuery(val term: String = "", val offsets: List<Int> = listOf(0)) {
    val offset get() = offsets.last()
}

private fun PositionWork.caption() = "$source / $key"
private fun PositionRecord?.location() = this?.let {
    listOf(it.chapter, it.position).filter(String::isNotBlank).joinToString(" · ")
}?.ifBlank { null } ?: "暂无续读位置"

private fun MigrationChoice.summary() = buildList {
    if (read) add("迁入已读")
    if (cursor != MigrationCursor.Keep) add(cursor.label)
}.joinToString("、")

@Composable
private fun MigrationOption(label: String, selected: Boolean, enabled: Boolean = true, choose: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).selectable(selected, enabled = enabled,
        role = Role.RadioButton, onClick = choose), verticalAlignment = Alignment.CenterVertically) {
        RadioButton(selected, onClick = null, enabled = enabled)
        Text(label, Modifier.padding(start = 8.dp))
    }
}

@Composable
internal fun MangaSourceMigrationDialog(gateway: EngineGateway, ep: EngineEndpoint, work: PositionWork, title: String,
                                       close: (Boolean) -> Unit) = key(ep, work) {
    val api = remember(gateway) { MangaSourceMigrationApi(gateway, ep.port, work) }
    var previous by remember { mutableStateOf<PositionWork?>(null) }
    var historyQuery by remember { mutableStateOf(MigrationQuery()) }
    var rowQuery by remember(previous) { mutableStateOf(MigrationQuery()) }
    val old = previous
    val query = if (old == null) historyQuery else rowQuery
    fun navigate(to: MigrationQuery) { if (old == null) historyQuery = to else rowQuery = to }
    var input by remember(old, query.term) { mutableStateOf(query.term) }
    var reload by remember { mutableIntStateOf(0) }
    var revision by remember(old, reload) { mutableStateOf<String?>(null) }
    val choices = remember(old, reload) { mutableStateMapOf<String, MigrationChoice>() }
    var history by remember(old, query, reload) { mutableStateOf<PositionResults<PositionRecord>?>(null) }
    var preview by remember(old, query, reload) { mutableStateOf<MigrationPreview?>(null) }
    var error by remember(old, query, reload) { mutableStateOf("") }
    var editor by remember(old, query, reload) { mutableStateOf<MigrationRow?>(null) }
    var review by remember(old, reload) { mutableStateOf(false) }
    var saved by remember { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }
    var attempted by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(api, old, query, reload) {
        try {
            if (old == null) history = api.history(query.term, query.offset)
            else {
                val result = api.preview(old, query.term, query.offset)
                check(revision == null || revision == result.revision) { "目录或阅读记录已变化，请重新核对。" }
                revision = result.revision
                preview = result
            }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { choices.clear(); error = e.message ?: "读取失败" }
    }

    val proof = preview
    val row = editor
    val result = if (old == null) history else proof?.rows
    val existing = row?.let { choices[it.oldId] }
    var candidate by remember(row) { mutableStateOf(existing?.target) }
    var read by remember(row) { mutableStateOf(existing?.read == true) }
    var cursor by remember(row) { mutableStateOf(existing?.cursor ?: MigrationCursor.Keep) }
    val back = {
        if (!saving) when {
            saved.isNotEmpty() -> close(true)
            review -> review = false
            row != null -> editor = null
            old != null -> previous = null
            else -> close(attempted)
        }
    }
    Dialog(onDismissRequest = back, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        val focus = LocalFocusManager.current
        fun search() { focus.clearFocus(); navigate(MigrationQuery(input.trim())) }
        Surface(Modifier.widthIn(max = 640.dp).fillMaxWidth().fillMaxHeight()) {
            Column(Modifier.safeDrawingPadding().imePadding().padding(horizontal = 16.dp, vertical = 4.dp)) {
                Row {
                    TextButton({ close(attempted) }, enabled = !saving) { Text("返回详情") }
                    if (old != null && saved.isEmpty()) TextButton(back, enabled = !saving) {
                        Text(if (review || row != null) "返回选择" else "重选原作")
                    }
                }
                val list = key(old, query, reload, review, row, saved, error) { rememberLazyListState() }
                LazyColumn(Modifier.weight(1f).fillMaxWidth().testTag("migration_list"), state = list,
                    verticalArrangement = Arrangement.spacedBy(8.dp), contentPadding = PaddingValues(bottom = 12.dp)) {
                    item { Text(when {
                        saved.isNotEmpty() -> "迁入完成"
                        review -> "核对所选记录"
                        row != null -> row.name
                        else -> "从其他来源迁入阅读记录"
                    }, style = MaterialTheme.typography.titleLarge) }
                    item { Text("目标 · ${proof?.title ?: title}\n${work.caption()}") }
                    if (old != null && proof != null && saved.isEmpty()) item {
                        Text("原作 · ${proof.oldTitle}\n${old.caption()}")
                        Text("原作位置 · ${proof.old.location()}")
                        Text("目标现有位置 · ${proof.current.location()}")
                    }
                    when {
                        saved.isNotEmpty() -> item { Text(saved, Modifier.semantics { liveRegion = LiveRegionMode.Polite }) }
                        error.isNotEmpty() -> item {
                            Text(error, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                            TextButton({ reload++ }) { Text("重新读取") }
                        }
                        result == null -> item { Text("正在读取…") }
                        review -> {
                            items(choices.values.toList(), key = { it.oldId }) { choice ->
                                Text("${choice.oldName} → ${choice.target.caption}\n${choice.summary()}")
                            }
                            if (choices.values.none { it.cursor != MigrationCursor.Keep }) item { Text("保留目标现有续读位置") }
                            item { Text("已读话将并入目标。原作的进度和收藏会保留。") }
                        }
                        row != null -> {
                            item { Text("选择目标目录中的话", style = MaterialTheme.typography.titleMedium) }
                            items(row.candidates, key = { it.id }) { target ->
                                MigrationOption("${target.caption} · ${if (target.exact) "名称相同" else "同号异名，需复核"}",
                                    candidate == target) {
                                    candidate = target
                                    if (!target.canKeepPage && cursor == MigrationCursor.Previous) cursor = MigrationCursor.Keep
                                }
                            }
                            if (row.read) item {
                                Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).toggleable(read, enabled = candidate != null,
                                    role = Role.Checkbox, onValueChange = { read = it }), verticalAlignment = Alignment.CenterVertically) {
                                    Checkbox(read, onCheckedChange = null, enabled = candidate != null)
                                    Text("迁入这条已读记录", Modifier.padding(start = 8.dp))
                                }
                            }
                            if (row.cursor) item {
                                Column(Modifier.selectableGroup()) {
                                    for (mode in MigrationCursor.entries) MigrationOption(mode.label, cursor == mode,
                                        mode == MigrationCursor.Keep || candidate != null && (mode != MigrationCursor.Previous || candidate?.canKeepPage == true)) {
                                        cursor = mode
                                    }
                                    if (candidate != null) Text(if (candidate?.canKeepPage == true) "两个来源的同一页码可能显示不同画面。"
                                        else "无法核实目标页码，可选择目标话首页。")
                                }
                            }
                        }
                        else -> {
                            item {
                                OutlinedTextField(input, { input = it }, Modifier.fillMaxWidth(), singleLine = true,
                                    label = { Text(if (old == null) "查找其他来源的作品" else "查找原话") },
                                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                                    keyboardActions = KeyboardActions(onSearch = { search() }))
                                TextButton(::search) { Text("搜索") }
                                Text(if (result.rows.isEmpty()) "没有符合条件的记录"
                                    else "显示 ${query.offset + 1}–${query.offset + result.rows.size}，共 ${result.total} 项")
                            }
                            if (old == null) items(history?.rows.orEmpty(), key = { it.work.caption() }) { record ->
                                OutlinedCard({ previous = record.work }, Modifier.fillMaxWidth()) {
                                    Text("${record.title}\n${record.work.caption()}\n${record.location()}", Modifier.padding(12.dp))
                                }
                            } else items(proof?.rows?.rows.orEmpty(), key = { it.oldId }) { entry ->
                                val choice = choices[entry.oldId]
                                OutlinedCard({ editor = entry }, Modifier.fillMaxWidth().testTag("migration_row:" + entry.oldId),
                                    enabled = entry.candidates.isNotEmpty()) {
                                    Column(Modifier.padding(12.dp)) {
                                        Text(entry.name + if (entry.cursor) " · 原续读话" else "")
                                        Text(when {
                                            choice != null -> "${choice.target.caption} · ${choice.summary()}"
                                            entry.candidates.isEmpty() -> "没有可核对的目标话"
                                            else -> "${entry.candidates.size} 个候选 · 选择目标话"
                                        }, style = MaterialTheme.typography.bodySmall)
                                    }
                                }
                            }
                            if (query.offsets.size > 1 || result.next != null) item {
                                Row {
                                    TextButton({ navigate(query.copy(offsets = query.offsets.dropLast(1))) }, enabled = query.offsets.size > 1) { Text("上一页") }
                                    TextButton({ result.next?.let { navigate(query.copy(offsets = query.offsets + it)) } }, enabled = result.next != null) { Text("下一页") }
                                }
                            }
                        }
                    }
                    if (saved.isEmpty() && error.isEmpty() && proof != null && old != null) item {
                        val target = candidate
                        val used = row != null && target != null && choices.values.any { it.oldId != row.oldId && it.target.id == target.id }
                        when {
                            row != null -> {
                                if (used) Text("目标话已由另一条原话选用。")
                                Button({
                                    if (target != null && (read || cursor != MigrationCursor.Keep)) {
                                        choices[row.oldId] = MigrationChoice(row.oldId, row.name, target, read, cursor)
                                    } else choices.remove(row.oldId)
                                    editor = null
                                }, enabled = !used && (existing != null || target != null && (read || cursor != MigrationCursor.Keep))) {
                                    Text(if (!read && cursor == MigrationCursor.Keep && existing != null) "撤销本话选择" else "选好这一话")
                                }
                            }
                            review -> Button({
                                if (saving) return@Button
                                val batch = choices.values.toList()
                                saving = true
                                attempted = true
                                scope.launch {
                                    try {
                                        api.apply(old, proof.revision, batch)
                                        saved = "已迁入 ${batch.count { it.read }} 条已读记录。" +
                                            if (batch.any { it.cursor != MigrationCursor.Keep }) "续读位置已更新。" else "已保留目标续读位置。"
                                    } catch (e: CancellationException) { throw e }
                                    catch (e: Exception) {
                                        choices.clear()
                                        review = false
                                        error = e.message ?: "迁入失败，请重新核对。"
                                    } finally { saving = false }
                                }
                            }, enabled = !saving) { Text(if (saving) "正在迁入…" else "确认迁入") }
                            else -> Button({ focus.clearFocus(); review = true }, enabled = choices.isNotEmpty()) {
                                Text("核对所选记录（${choices.size}）")
                            }
                        }
                    }
                }
            }
        }
    }
}
