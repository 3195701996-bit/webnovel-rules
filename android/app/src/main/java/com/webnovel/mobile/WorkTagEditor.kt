@file:OptIn(ExperimentalLayoutApi::class)
package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun WorkTagButton(gateway: MangaSearchGateway, ep: EngineEndpoint, work: ActivityBook) {
    var opened by rememberSaveable(work) { mutableStateOf(false) }
    TextButton(onClick = { opened = true }, modifier = Modifier.testTag("work_tags_entry")) { Text("作品标签") }
    if (opened) WorkTagEditor(remember(gateway, ep) { ImportTagApi(gateway, ep.port) }, work) { opened = false }
}

@Composable
private fun WorkTagEditor(api: ImportTagApi, work: ActivityBook, close: () -> Unit) {
    val scope = rememberCoroutineScope()
    var tags by remember(work) { mutableStateOf<WorkTags?>(null) }
    var field by rememberSaveable(work) { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var conflict by remember { mutableStateOf(false) }
    fun run(block: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch {
            try { block(); error = ""; conflict = false }
            catch (e: CancellationException) { throw e }
            catch (e: TagConflict) { conflict = true; error = "标签已被修改，请读取最新标签后再操作。" }
            catch (e: Exception) { error = e.message ?: "操作失败，请重试。" }
            finally { busy = false }
        }
    }
    fun load() = run { tags = api.tags(work) }
    LaunchedEffect(api, work) { load() }
    fun update(op: String, text: String, clear: Boolean = false) {
        val revision = tags?.revision ?: return
        run {
            tags = api.update(work, revision, op, text)
            if (clear) field = ""
        }
    }
    val current = tags
    val enabled = !busy && !conflict
    AlertDialog(onDismissRequest = { if (!busy) close() }, title = { Text("作品标签") },
        text = {
            LazyColumn(Modifier.fillMaxWidth().testTag("work_tags_list"), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                item {
                    OutlinedTextField(field, { field = it }, modifier = Modifier.fillMaxWidth().testTag("work_tag_input"),
                        singleLine = true, enabled = !busy, label = { Text("手工标签") })
                    TextButton(onClick = { update("add", field.trim(), true) },
                        enabled = current != null && enabled && field.isNotBlank()) { Text("添加标签") }
                    if (error.isNotBlank()) Text(error)
                    if (conflict || (current == null && error.isNotBlank())) TextButton(onClick = ::load, enabled = !busy) { Text("读取最新标签") }
                    if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                    if (current != null && current.effective.isEmpty()) Text("本版作品还没有标签。")
                }
                items(current?.effective.orEmpty(), key = { "active:$it" }) { tag ->
                    Column(Modifier.fillMaxWidth().testTag("work_tag_$tag")) {
                        Text(tag, style = MaterialTheme.typography.titleMedium)
                        val manual = tag in current!!.manual
                        Text(if (manual && tag in current.automatic) "手工保留 · 规则赋予"
                            else if (manual) "手工保留" else "规则赋予")
                        FlowRow {
                            if (!manual) TextButton(enabled = enabled, onClick = { update("add",tag) }) { Text("手工保留") }
                            TextButton(enabled = enabled, onClick = { update("remove",tag) }) { Text("移除标签") }
                        }
                        HorizontalDivider()
                    }
                }
                if (current?.suppressed?.isNotEmpty() == true) item { Text("已手工移除", style = MaterialTheme.typography.titleMedium) }
                items(current?.suppressed.orEmpty(), key = { "removed:$it" }) { tag ->
                    Column(Modifier.fillMaxWidth().testTag("work_tag_removed_$tag")) {
                        Text(tag)
                        TextButton(enabled = enabled, onClick = { update("add", tag) }) { Text("恢复并手工保留") }
                    }
                }
            }
        }, confirmButton = { TextButton(onClick = close, enabled = !busy) { Text("完成") } })
}
