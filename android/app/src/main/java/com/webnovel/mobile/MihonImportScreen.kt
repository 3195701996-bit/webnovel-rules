package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel

@Composable
private fun MihonCheck(checked: Boolean, enabled: Boolean, toggle: (Boolean) -> Unit,
                       label: @Composable ColumnScope.() -> Unit) {
    Row(Modifier.fillMaxWidth().toggleable(checked, enabled = enabled, role = Role.Checkbox,
        onValueChange = toggle).heightIn(min = 48.dp).padding(vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Checkbox(checked = checked, onCheckedChange = null, enabled = enabled)
        Column(Modifier.padding(start = 8.dp), content = label)
    }
}

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
internal fun MihonImportScreen(ep: EngineEndpoint, close: () -> Unit) {
    val state: MihonImportSession = viewModel(key = "mihon-import:${ep.instanceId}")
    val resolver = LocalContext.current.applicationContext.contentResolver
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) state.choose(resolver, ep, uri)
    }
    fun leave() { if (!state.busy) { state.reset(); close() } }
    BackHandler { leave() }
    val list = rememberLazyListState()
    LaunchedEffect(state.file, state.showingResult) { list.scrollToItem(0) }
    val ready = remember(state.review) { state.review.orEmpty().filter { it.ready }.mapTo(mutableSetOf()) { it.id } }
    Scaffold(topBar = {
        TopAppBar(title = { Text("从其他阅读器导入") }, navigationIcon = {
            TextButton(onClick = ::leave, enabled = !state.busy) { Text("← 返回") }
        })
    }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().padding(horizontal = WnSpace.md)) {
            if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            LazyColumn(Modifier.weight(1f).testTag("mihon_list"), state = list,
                contentPadding = PaddingValues(vertical = WnSpace.sm),
                verticalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                item {
                    Text("支持 Mihon 与 Suwayomi 的 gzip 书库备份（.tachibk 或 .proto.gz），最大 32 MiB。")
                    OutlinedButton(enabled = !state.busy, onClick = { picker.launch(arrayOf("*/*")) }) { Text("选择阅读器备份") }
                    if (state.name.isNotBlank()) Text(state.name)
                    if (state.error.isNotBlank()) Text(state.error, color = MaterialTheme.colorScheme.error)
                }
                if (!state.showingResult && state.unmatchedSources.isNotEmpty()) {
                    item {
                        Text("确认备份来源", style = MaterialTheme.typography.titleMedium)
                        Text("来源名称缺失或无法识别时，请手动指定。选择后会重新预览，不会联网或写入书库。")
                    }
                    items(state.unmatchedSources.keys.toList(), key = { "source:$it" }) { id ->
                        var expanded by remember { mutableStateOf(false) }
                        Column(Modifier.testTag("mihon_source_$id")) {
                            Text("来源 " + state.unmatchedSources.getValue(id).ifBlank { id })
                            Box {
                                OutlinedButton(enabled = !state.busy, onClick = { expanded = true }) {
                                    Text(state.sourceOptions[state.sourceMap[id]] ?: "暂不指定")
                                }
                                DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
                                    for ((source, name) in mapOf("" to "暂不指定") + state.sourceOptions) {
                                        DropdownMenuItem(text = { Text(name) }, onClick = {
                                            expanded = false
                                            state.bindSource(id, source, resolver, ep)
                                        })
                                    }
                                }
                            }
                        }
                    }
                }
                if (state.showingResult) {
                    item {
                        val counts = state.outcomes.values.groupingBy { it.status }.eachCount()
                        Text("导入结果", style = MaterialTheme.typography.titleMedium)
                        Text("已导入 ${counts["imported"] ?: 0} 部 · 无需变更 ${counts["unchanged"] ?: 0} 部 · 待重试 ${counts["failed"] ?: 0} 部")
                    }
                    items(state.outcomes.values.toList(), key = { "result:" + it.id }) { row ->
                        Column(Modifier.fillMaxWidth().testTag("mihon_result_" + row.id)) {
                            Text(row.title, style = MaterialTheme.typography.titleSmall)
                            val status = when (row.status) {
                                "imported" -> "已导入"
                                "unchanged" -> "无需变更"
                                else -> "待重试"
                            }
                            Text(listOf(status, row.message).filter(String::isNotBlank).joinToString(" · "))
                        }
                        HorizontalDivider()
                    }
                } else {
                    state.review?.let { rows ->
                        item {
                            Text("导入内容", style = MaterialTheme.typography.titleMedium)
                            for (option in MihonOption.entries) {
                                MihonCheck(option in state.options, !state.busy, {
                                    state.options = if (it) state.options + option else state.options - option
                                }) { Text(option.label) }
                            }
                            Text("可选择 ${ready.size} 部，共 ${rows.size} 部", style = MaterialTheme.typography.titleMedium)
                            FlowRow {
                                TextButton(enabled = !state.busy && ready != state.selected,
                                    onClick = { state.selected = ready }) { Text("全选可导入作品") }
                                TextButton(enabled = !state.busy && state.selected.isNotEmpty(),
                                    onClick = { state.selected = emptySet() }) { Text("取消全选") }
                            }
                        }
                        itemsIndexed(rows, key = { i, row -> if (row.ready) "work:" + row.id else "unmatched:$i" }) { _, row ->
                            Column(Modifier.testTag("mihon_work_" + row.id)) {
                                MihonCheck(row.id in state.selected, row.ready && !state.busy, {
                                    state.selected = if (it) state.selected + row.id else state.selected - row.id
                                }) {
                                    Text(row.title, style = MaterialTheme.typography.titleSmall)
                                    Text(listOf(row.sourceName, row.source, row.key).filter { it.isNotBlank() }.distinct().joinToString(" · "))
                                    if (!row.ready) Text("未匹配")
                                    if (row.reason.isNotBlank()) Text(row.reason)
                                    state.outcomes[row.id]?.let { last -> Text("上次导入 · " + last.message) }
                                    if (row.favorite) Text("已收藏")
                                    if (row.groups.isNotEmpty()) Text("分组 · " + row.groups.joinToString("、"))
                                    Text("已读可匹配 ${row.read} 话 · 未匹配 ${row.unmatchedRead} 话")
                                    if (row.resume) Text("可迁入续读位置")
                                }
                                HorizontalDivider()
                            }
                        }
                    }
                }
            }
            if (state.showingResult) {
                if (state.outcomes.values.any { it.status == "failed" }) OutlinedButton(
                    modifier = Modifier.fillMaxWidth(), enabled = !state.busy,
                    onClick = { state.preview(resolver, ep) }) { Text("重新预览失败项") }
            } else if (state.file != null) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    TextButton(enabled = !state.busy, onClick = { state.preview(resolver, ep) }) { Text("重新预览") }
                    Button(modifier = Modifier.weight(1f), enabled = state.canApply,
                        onClick = { state.apply(resolver, ep) }) { Text("确认导入（${state.selected.size}）") }
                }
            }
        }
    }
}
