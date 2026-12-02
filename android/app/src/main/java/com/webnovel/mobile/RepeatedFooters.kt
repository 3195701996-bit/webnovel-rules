package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private const val REPEATED_FOOTERS_SUFFIX = "/reclean/repeated"

private fun HttpText.footerReply(): JSONObject {
    return parsed().also { check(it.getBoolean("ok")) { "引擎未确认操作" } }
}

// Keep the reviewed hit IDs and the one in-flight write together across rotation.
// A new process always starts with a fresh scan and requires a new confirmation.
internal class FooterReview : ViewModel() {
    var group by mutableStateOf("")
    var revision by mutableStateOf("")
    var listPage by mutableIntStateOf(1)
    var hitPage by mutableIntStateOf(1)
    val excluded = mutableStateMapOf<String, Boolean>()
    var confirm by mutableStateOf(false)
    var writing by mutableStateOf(false)
        private set
    var result by mutableStateOf<JSONObject?>(null)
        private set
    var problem by mutableStateOf("")
    var stale by mutableStateOf(false)

    fun select(id: String) {
        group = id
        hitPage = 1
        excluded.clear()
        confirm = false
        result = null
        stale = false
        problem = ""
    }

    fun reset() {
        select("")
        revision = ""
        listPage = 1
    }

    fun apply(gateway: MangaSearchGateway, port: Int, book: String) {
        if (!confirm || writing || stale) return
        val body = JSONObject().put("revision", revision).put("group", group)
            .put("exclude", JSONArray(excluded.keys.toList()))
        confirm = false
        writing = true
        viewModelScope.launch {
            try {
                result = gateway.httpPost(port, bookPath(book, REPEATED_FOOTERS_SUFFIX), body.toString()).footerReply()
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) {
                problem = (e.message ?: "未收到处理结果") + "。请核对历次清洗，再重新查找。"
                stale = true
            } finally { writing = false }
        }
    }
}

@Composable
internal fun RepeatedFootersDialog(gateway: MangaSearchGateway, port: Int, book: String,
                                   onClose: () -> Unit, onBatches: (String) -> Unit, onExport: () -> Unit) {
    val model: FooterReview = viewModel(key = "repeated-footers:$book")
    val base = bookPath(book, REPEATED_FOOTERS_SUFFIX)
    val group = model.group
    val page = if (group.isEmpty()) model.listPage else model.hitPage
    var retry by remember { mutableIntStateOf(0) }
    var data by remember(group, page, retry) { mutableStateOf<JSONObject?>(null) }
    val result = model.result

    LaunchedEffect(base, port, group, page, retry) {
        if (model.writing || result != null || model.stale) return@LaunchedEffect
        try {
            val path = if (group.isEmpty()) "$base?page=$page"
                else "$base/${Uri.encode(group)}?revision=${Uri.encode(model.revision)}&page=$page"
            val response = gateway.httpText(port, path)
            if (response.code == 409) model.stale = true
            val fetched = response.footerReply()
            val revision = fetched.getString("revision")
            if (model.revision.isNotEmpty() && model.revision != revision) {
                model.stale = true
                error("章节已变化，请重新查找")
            }
            require(revision.isNotEmpty() && fetched.getInt("page") == page &&
                (group.isEmpty() || fetched.getJSONObject("group").getString("id") == group))
            model.revision = revision
            data = fetched
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { model.confirm = false; model.problem = e.message ?: "查找失败" }
    }
    fun close(next: () -> Unit) { model.reset(); next() }
    fun back() {
        if (model.writing) return
        when {
            result != null -> close(onClose)
            model.confirm -> model.confirm = false
            group.isNotEmpty() -> { if (model.stale) model.reset() else model.select(""); retry++ }
            else -> close(onClose)
        }
    }
    val rows = remember(data) { data?.getJSONArray("items")?.let { a -> List(a.length(), a::getJSONObject) }.orEmpty() }
    val summary = data?.optJSONObject("group")
    val selected = (summary?.getInt("hits") ?: 0) - model.excluded.size
    val pages = data?.getInt("pages") ?: 1
    fun pageTo(target: Int) {
        model.problem = ""
        if (group.isEmpty()) model.listPage = target else model.hitPage = target
    }

    Dialog(onDismissRequest = ::back, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.widthIn(max = 680.dp).fillMaxWidth().fillMaxHeight(.92f), shape = MaterialTheme.shapes.large) {
            Column(Modifier.fillMaxSize().padding(12.dp)) {
                Text(when {
                    result != null -> "页脚处理结果"
                    model.confirm -> "核对移除范围"
                    group.isNotEmpty() -> "核对重复行"
                    else -> "查找重复页脚"
                }, style = MaterialTheme.typography.titleLarge)
                key(group, page, model.confirm, result) {
                    LazyColumn(Modifier.weight(1f).testTag("footer_rows"), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (result != null) {
                            item {
                                Text("已处理 ${result.getInt("changed")} 章，移除 ${result.getInt("removed")} 行。")
                                Text(if (result.optBoolean("txt_rebuilt")) "全文 TXT 已重建" else "全文 TXT 尚未重建")
                                result.optString("export_error").takeIf(String::isNotBlank)?.let { Text(it) }
                            }
                            val failures = result.getJSONArray("failed")
                            items(failures.length()) { i ->
                                val failure = failures.getJSONObject(i)
                                val index = failure.getInt("index")
                                Text(if (index > 0) "第 $index 章 · ${failure.getString("reason")}"
                                    else failure.getString("reason"))
                            }
                        } else if (model.problem.isNotEmpty()) item {
                            Text(model.problem, color = MaterialTheme.colorScheme.error)
                            TextButton({
                                if (model.stale) model.reset()
                                model.problem = ""
                                retry++
                            }) { Text(if (model.stale) "重新查找" else "重试") }
                        } else if (model.writing || data == null) item { Text(if (model.writing) "正在移除所选重复行…" else "正在查找…") }
                        else if (group.isEmpty()) {
                            item { Text("已扫描 ${data?.getInt("scanned")} 章，找到 ${data?.getInt("total")} 组章首或章末重复行。") }
                            items(rows, key = { it.getString("id") }) { row ->
                                TextButton({ model.select(row.getString("id")) }, modifier = Modifier.fillMaxWidth()) {
                                    Column(Modifier.fillMaxWidth()) {
                                        Text(row.getString("text"))
                                        Text("${row.getInt("chapters")} 章 · ${row.getInt("hits")} 处")
                                    }
                                }
                            }
                        } else if (summary != null) {
                            item {
                                Text(summary.getString("text"), style = MaterialTheme.typography.titleMedium)
                                Text("本组共 ${summary.getInt("hits")} 处，逐条保留 ${model.excluded.size} 处，将移除 $selected 处。")
                            }
                            if (model.confirm) item { Text("确认后将从全书所选章节中移除上述原文行。可在历次清洗中回退本批次。") }
                            else items(rows, key = { it.getString("id") }) { row ->
                                val id = row.getString("id")
                                Column {
                                    Text("${row.getInt("index")} · ${row.getString("name")} · ${row.getString("position")}")
                                    row.getString("before").takeIf(String::isNotEmpty)?.let { Text("上文　$it") }
                                    Text(row.getString("text"), color = MaterialTheme.colorScheme.primary)
                                    row.getString("after").takeIf(String::isNotEmpty)?.let { Text("下文　$it") }
                                    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).toggleable(id in model.excluded, role = Role.Checkbox) { keep ->
                                        if (keep) model.excluded[id] = true else model.excluded.remove(id)
                                    }.testTag("footer_keep_$id"), verticalAlignment = Alignment.CenterVertically) {
                                        Checkbox(id in model.excluded, null)
                                        Text("保留此处")
                                    }
                                }
                                HorizontalDivider()
                            }
                        }
                    }
                }
                if (result == null && data != null && !model.confirm && !model.writing && model.problem.isEmpty() && pages > 1) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        TextButton({ pageTo(page - 1) }, enabled = page > 1) { Text("上一页") }
                        Text("$page / $pages")
                        TextButton({ pageTo(page + 1) }, enabled = page < pages) { Text("下一页") }
                        if (page + 1 < pages) TextButton({ pageTo(pages) }) { Text("末页") }
                    }
                }
                if (result != null) {
                    TextButton({ close(onExport) }) { Text("导出阅读版 TXT / EPUB") }
                } else if (summary != null && !model.stale && !model.writing && model.problem.isEmpty()) {
                    Button({ if (model.confirm) model.apply(gateway, port, book) else model.confirm = true },
                        enabled = selected > 0, modifier = Modifier.fillMaxWidth()) {
                        Text(if (model.confirm) "确认移除 $selected 处" else "预览移除 $selected 处")
                    }
                }
                Row {
                    TextButton(::back, enabled = !model.writing) { Text(if (group.isEmpty() || result != null) "关闭" else "返回") }
                    if (!model.writing && (result != null || model.stale || group.isEmpty())) {
                        TextButton({ val batch = result?.optString("batch_id").orEmpty(); close { onBatches(batch) } }) {
                            Text(if (result?.optString("batch_id").orEmpty().isNotBlank()) "查看本次清洗" else "历次清洗")
                        }
                    }
                }
            }
        }
    }
}
