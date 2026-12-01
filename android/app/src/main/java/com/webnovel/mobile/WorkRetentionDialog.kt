package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun RetentionEntry(open: () -> Unit) {
    TextButton(onClick = open, modifier = Modifier.heightIn(min = 48.dp).testTag("retention_entry")) { Text("管理空间") }
}

@Composable
internal fun DiskRetentionEntry(reconnect: () -> Unit) {
    var open by remember { mutableStateOf(false) }
    RetentionEntry { open = true }
    if (open) AlertDialog(onDismissRequest = { open = false }, title = { Text("管理空间") },
        text = { Text("本机引擎未连接。启动后可在作品详情核对保留规则和可回收章节。") },
        confirmButton = { TextButton(onClick = { open = false; reconnect() }) { Text("启动本机引擎") } },
        dismissButton = { TextButton(onClick = { open = false }) { Text("返回详情") } })
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun WorkRetentionDialog(gateway: EngineGateway, ep: EngineEndpoint, key: String, source: String?,
                                 title: String, close: (refreshDetail: Boolean) -> Unit) {
    val api = remember(gateway, ep, key, source) { WorkRetention(gateway, ep.port, key, source) }
    var preview by remember(api) { mutableStateOf<RetentionPreview?>(null) }
    var selected by remember(api) { mutableStateOf(emptySet<String>()) }
    var enabled by remember(api) { mutableStateOf(false) }
    var keep by remember(api) { mutableStateOf("") }
    var fresh by remember(api) { mutableStateOf(false) }
    var busy by remember(api) { mutableStateOf(false) }
    var confirming by remember(api) { mutableStateOf(false) }
    var attempted by remember(api) { mutableStateOf(false) }
    var notice by remember(api) { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val chosen = remember(preview, selected) { preview?.chapters.orEmpty().filter { it.id in selected } }

    suspend fun refresh(result: String = "") {
        fresh = false
        try {
            val p = api.preview()
            selected = p.chapters.mapNotNullTo(mutableSetOf()) { it.id.takeIf(selected::contains) }
            preview = p
            enabled = p.enabled
            keep = p.keep.toString()
            fresh = true
            notice = result
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) {
            notice = listOf(result, "无法更新预览，请重试。" + e.message.orEmpty()).filter(String::isNotBlank).joinToString("\n")
        }
    }

    // Each mutation consumes its preview. Even after a lost reply, retry only fetches a new preview.
    fun operate(action: suspend () -> String) {
        if (busy) return
        busy = true
        fresh = false
        confirming = false
        notice = ""
        scope.launch {
            try {
                val result = try { action() } catch (e: CancellationException) { throw e }
                catch (e: Exception) { e.message ?: "操作失败，请核对预览。" }
                refresh(result)
            } finally { busy = false }
        }
    }
    LaunchedEffect(api) {
        busy = true
        try { refresh() } finally { busy = false }
    }

    val p = preview
    val number = keep.toIntOrNull()
    val dirty = p != null && (enabled != p.enabled || enabled && number != p.keep)
    val selectable = fresh && !busy && !dirty
    val exit = { if (!busy) { if (confirming) confirming = false else close(attempted) } }
    Dialog(onDismissRequest = exit, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(modifier = Modifier.widthIn(max = 560.dp).fillMaxWidth().fillMaxHeight()) {
            Column(Modifier.safeDrawingPadding().imePadding().padding(horizontal = 16.dp)) {
                TextButton(onClick = exit, enabled = !busy) { Text(if (confirming) "返回选择" else "返回详情") }
                val listState = key(confirming) { androidx.compose.foundation.lazy.rememberLazyListState() }
                LazyColumn(Modifier.fillMaxSize().testTag("retention_list"), state = listState,
                    verticalArrangement = Arrangement.spacedBy(8.dp), contentPadding = PaddingValues(bottom = 16.dp)) {
                    item { Text(if (confirming) "确认回收" else "管理空间", style = MaterialTheme.typography.titleLarge) }
                    item { Text(title) }
                    if (busy) item { Text("正在核对本地缓存…") }
                    if (notice.isNotBlank()) item {
                        Text(notice, Modifier.semantics { liveRegion = LiveRegionMode.Polite }.testTag("retention_notice"))
                    }
                    if (confirming && p != null) {
                        item { Text("将移除下列已下载章节，共 ${chosen.size} 章 · ${Export.human(chosen.sumOf { it.bytes })}。") }
                        items(chosen, key = { "review:" + it.id }) { Text("${it.name} · ${Export.human(it.bytes)}") }
                        item {
                            Button(onClick = {
                                operate {
                                    attempted = true
                                    val result = api.apply(p, chosen.map { it.id })
                                    selected -= result.removed
                                    result.message
                                }
                            }, enabled = selectable && chosen.isNotEmpty(), modifier = Modifier.testTag("retention_confirm")) {
                                Text("确认回收 ${chosen.size} 章")
                            }
                        }
                    } else {
                        item { TextButton(onClick = { operate { "" } }, enabled = !busy) { Text("刷新预览") } }
                        if (p != null) {
                            item {
                                Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).toggleable(enabled,
                                    enabled = fresh && !busy, role = Role.Switch, onValueChange = { enabled = it })
                                    .testTag("retention_enable"), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                                    Switch(checked = enabled, onCheckedChange = null)
                                    Text("允许回收本作已读缓存", Modifier.padding(start = 8.dp))
                                }
                            }
                            if (enabled) item {
                                OutlinedTextField(keep, { keep = it }, singleLine = true, enabled = fresh && !busy,
                                    label = { Text("保留最近的本地章数") }, supportingText = { Text("0 至 1000 章") },
                                    isError = number !in 0..1000,
                                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                                    modifier = Modifier.fillMaxWidth().testTag("retention_keep"))
                            }
                            item {
                                Button(onClick = {
                                    operate {
                                        attempted = true
                                        api.save(p, enabled, if (enabled) requireNotNull(number) else p.keep)
                                        "已保存本书规则"
                                    }
                                }, enabled = fresh && !busy && dirty && (!enabled || number in 0..1000)) { Text("保存规则") }
                            }
                            if (p.reason.isNotBlank()) item { Text(p.reason, Modifier.testTag("retention_protection")) }
                            else item {
                                Text("保留 ${p.kept} 章 · 可回收 ${p.chapters.size} 章 · ${Export.human(p.bytes)}",
                                    Modifier.testTag("retention_summary"))
                            }
                            if (p.chapters.isNotEmpty()) {
                                item {
                                    FlowRow {
                                        TextButton(onClick = { selected = p.chapters.mapTo(mutableSetOf()) { it.id } },
                                            enabled = selectable && selected.size < p.chapters.size) { Text("全选") }
                                        TextButton(onClick = { selected = emptySet() }, enabled = selectable && selected.isNotEmpty()) { Text("取消全选") }
                                        Button(onClick = { confirming = true }, enabled = selectable && chosen.isNotEmpty(),
                                            modifier = Modifier.testTag("retention_review")) { Text("核对所选 ${chosen.size} 章") }
                                    }
                                }
                                items(p.chapters, key = { "chapter:" + it.id }) { ch ->
                                    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).toggleable(ch.id in selected,
                                        enabled = selectable, role = Role.Checkbox,
                                        onValueChange = { selected = if (it) selected + ch.id else selected - ch.id })
                                        .testTag("retention_chapter:" + ch.id),
                                        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                                        Checkbox(checked = ch.id in selected, onCheckedChange = null)
                                        Text("${ch.name} · ${Export.human(ch.bytes)}", Modifier.padding(start = 8.dp))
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
