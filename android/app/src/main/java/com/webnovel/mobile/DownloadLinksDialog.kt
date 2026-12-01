package com.webnovel.mobile

import android.content.ClipboardManager
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties

@Composable
internal fun DownloadLinksDialog(batch: DownloadLinksBatch, gateway: MangaSearchGateway, port: Int, close: () -> Unit) {
    val ctx = LocalContext.current
    val clipboard = remember(ctx) { ctx.getSystemService(ClipboardManager::class.java) }
    val rows = batch.rows
    val showingResults = batch.outcomes.isNotEmpty() || batch.current != null
    val failed = batch.outcomes.count { !it.value.success }
    Dialog(onDismissRequest = { if (!batch.busy) close() }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        val focus = LocalFocusManager.current
        Surface(Modifier.widthIn(max = 640.dp).fillMaxWidth().fillMaxHeight()) {
            Column(Modifier.safeDrawingPadding().imePadding().padding(horizontal = 16.dp)) {
                TextButton(onClick = close, enabled = !batch.busy) { Text("返回下载页") }
                Text(if (showingResults) "逐项提交结果" else if (rows == null) "粘贴作品链接" else "选择要下载的作品",
                    style = MaterialTheme.typography.titleLarge)
                if (rows != null && !showingResults) {
                    Button({ batch.submit(gateway, port) }, enabled = !batch.busy && batch.selected.isNotEmpty()) {
                        Text("确认加入队列（${batch.selected.size}）")
                    }
                }
                key(rows, showingResults) {
                    LazyColumn(Modifier.fillMaxSize().testTag("download_links_list"), verticalArrangement = Arrangement.spacedBy(8.dp),
                        contentPadding = PaddingValues(vertical = 12.dp)) {
                        if (rows == null) {
                            item {
                                OutlinedTextField(batch.input, batch::edit, Modifier.fillMaxWidth().testTag("download_links_input"),
                                    label = { Text("作品链接，每行一个，最多 100 行") }, enabled = !batch.loading, minLines = 3, maxLines = 8)
                                TextButton(enabled = !batch.loading, onClick = {
                                    val links = try {
                                        clipboard.primaryClip?.let { clip ->
                                            (0 until clip.itemCount).mapNotNull { i ->
                                                val item = clip.getItemAt(i)
                                                item.text?.toString()?.trim()?.ifBlank { null } ?: item.uri?.toString()
                                            }.joinToString("\n")
                                        }
                                    } catch (_: SecurityException) { null }
                                    if (links.isNullOrBlank()) batch.error = "剪贴板没有可读取的链接，可在输入框中粘贴。"
                                    else batch.edit(listOf(batch.input.trimEnd(), links).filter(String::isNotBlank).joinToString("\n"))
                                }) { Text("从剪贴板粘贴") }
                            }
                            if (batch.error.isNotBlank()) item { Text(batch.error, Modifier.semantics { liveRegion = LiveRegionMode.Polite }) }
                            item {
                                Button({ focus.clearFocus(); batch.preview(gateway, port) }, enabled = batch.input.isNotBlank() && !batch.loading) {
                                    Text(if (batch.loading) "正在预览…" else "预览链接")
                                }
                            }
                        } else {
                            val available = batch.selectable()
                            if (showingResults) item {
                                Text("已确认 ${batch.outcomes.count { it.value.success }} 项，失败 $failed 项，共选择 ${batch.selected.size} 项",
                                    Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                                if (!batch.busy) TextButton(batch::backToPreview) { Text("返回预览") }
                                if (failed > 0) Button({ batch.submit(gateway, port) }, enabled = !batch.busy) { Text("重试失败项（$failed）") }
                            } else item {
                                Text("${rows.size} 项预览，可下载 ${available.size} 项")
                                val all = available.isNotEmpty() && batch.selected.size == available.size
                                Row {
                                    TextButton({ batch.edit(batch.input) }, enabled = !batch.busy) { Text("编辑链接") }
                                    TextButton({
                                        batch.selected.clear()
                                        if (!all) batch.selected.addAll(available)
                                    }, enabled = !batch.busy && available.isNotEmpty()) { Text(if (all) "取消全选" else "全选可下载") }
                                }
                            }
                            itemsIndexed(rows) { index, row ->
                                val outcome = batch.outcomes[index]
                                val selected = index in batch.selected
                                val command = batch.command(index)
                                val accepted = command?.let { batch.accepted[it.edition] }
                                val duplicate = command != null && accepted == null && index !in available
                                val active = !batch.busy && !showingResults && index in available
                                val itemModifier = if (active) Modifier.toggleable(selected, role = Role.Checkbox,
                                    onValueChange = { if (it) batch.selected.add(index) else batch.selected.remove(index) }) else Modifier
                                OutlinedCard(Modifier.fillMaxWidth().testTag("download_link_card_$index")) {
                                    Row(Modifier.fillMaxWidth().then(itemModifier).semantics(mergeDescendants = true) { }
                                        .testTag("download_link_$index").padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                                        if (command != null) Checkbox(selected, null, Modifier.padding(end = 8.dp), enabled = active)
                                        Column(Modifier.weight(1f)) {
                                            val title = command?.title?.ifBlank { null } ?: row.title
                                            Text(title.ifBlank { row.url }, style = MaterialTheme.typography.titleMedium)
                                            if (title.isNotBlank()) Text(row.url, style = MaterialTheme.typography.bodySmall)
                                            command?.let { Text(it.sourceLabel) }
                                            val message = when {
                                                accepted != null -> accepted
                                                duplicate -> "同一版本已在其他行列出"
                                                command == null -> row.error.ifBlank { "请选择来源" }
                                                index == batch.current -> "正在提交…"
                                                outcome != null -> if (outcome.success) outcome.message else "失败 · ${outcome.message}"
                                                showingResults -> if (selected) "等待提交" else "未选择"
                                                else -> ""
                                            }
                                            if (message.isNotBlank()) Text(message, color = if (outcome?.success == false)
                                                MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant)
                                        }
                                    }
                                    if (!showingResults && command == null && row.options.isEmpty()) {
                                        TextButton({ batch.retryPreview(gateway, port, index) }, enabled = !batch.busy) { Text("重新识别此项") }
                                    }
                                    if (!showingResults && accepted == null && row.options.isNotEmpty()) {
                                        for (option in row.options) {
                                            TextButton(onClick = { batch.choose(index, option) }, enabled = !batch.busy) {
                                                Text((if (command == option) "已选 · " else "选择 · ") +
                                                    "${option.sourceLabel} · ${option.title} · ${option.edition.key}")
                                            }
                                        }
                                    }
                                    if (outcome?.success == false) TextButton(
                                        onClick = { batch.submit(gateway, port, index) }, enabled = !batch.busy
                                    ) { Text("重试此项") }
                                }
                            }
                            if (showingResults) item {
                                TextButton({ batch.edit("") }, enabled = !batch.busy) { Text("输入其他链接") }
                            }
                        }
                    }
                }
            }
        }
    }
}
