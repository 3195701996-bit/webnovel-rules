package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import kotlinx.coroutines.CancellationException
import org.json.JSONObject

@Composable
private fun DiffText(change: JSONObject, side: String) {
    val text = change.getString(side)
    val range = change.getJSONArray(side + "_range")
    val start = text.offsetByCodePoints(0, range.getInt(0))
    val end = text.offsetByCodePoints(start, range.getInt(1) - range.getInt(0))
    val colors = MaterialTheme.colorScheme
    Text(buildAnnotatedString {
        append(text.ifEmpty { "（空）" })
        if (start < end) addStyle(SpanStyle(color = colors.onTertiaryContainer, background = colors.tertiaryContainer), start, end)
    })
}

@Composable
internal fun NovelCleaningDialog(
    preview: JSONObject, bookKey: String, port: Int, gateway: EngineGateway,
    onDismiss: () -> Unit, onApply: (List<String>) -> Unit,
) {
    val rows = remember(preview) {
        val data = preview.getJSONArray("candidates")
        (0 until data.length()).map(data::getJSONObject)
    }
    val original = remember(rows) { rows.filter { it.optBoolean("kept") }.map { it.getString("id") }.toSet() }
    var keep by remember(preview) { mutableStateOf(original) }
    var inspecting by rememberSaveable { mutableStateOf("") }
    val row = rows.firstOrNull { it.optString("id") == inspecting }
    var page by rememberSaveable { mutableIntStateOf(0) }
    var diff by remember(inspecting, page) { mutableStateOf<JSONObject?>(null) }
    var problem by remember(inspecting, page) { mutableStateOf("") }
    val focus = LocalFocusManager.current
    var query by rememberSaveable { mutableStateOf("") }
    val filtered = remember(rows, query) {
        val q = query.trim()
        if (q.isEmpty()) rows else rows.filter {
            it.getString("name").contains(q, ignoreCase = true) || it.getInt("index").toString() == q
        }
    }
    val listState = rememberLazyListState()
    LaunchedEffect(query) { if (query.isNotEmpty()) listState.scrollToItem(0) }
    val count = rows.count { it.getBoolean("changed") && it.getString("id") !in keep }
    val failures = preview.getJSONArray("failed")
    LaunchedEffect(inspecting, page) {
        if (row == null) return@LaunchedEffect
        try {
            val path = bookPath(bookKey, "/reclean/diff/$inspecting?version=${row.getString("version")}&page=$page")
            val response = gateway.httpText(port, path)
            val json = JSONObject(response.body)
            if (response.ok) diff = json else problem = json.optString("error", "无法读取章节差异")
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (error: Exception) { problem = error.message ?: "无法读取章节差异" }
    }
    Dialog(onDismissRequest = { if (row == null) onDismiss() else inspecting = "" }) {
        Surface(shape = MaterialTheme.shapes.large) {
            Column(Modifier.fillMaxWidth().fillMaxHeight(.85f).padding(16.dp)) {
                Text(if (row == null) "净化已下载正文？" else row.getString("name"), style = MaterialTheme.typography.titleMedium)
                if (row == null) {
                    if (rows.size > 25) OutlinedTextField(value = query, onValueChange = { query = it },
                        label = { Text("按章名或目录序号查找") }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                        keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                        keyboardActions = KeyboardActions(onDone = { focus.clearFocus() }))
                    LazyColumn(Modifier.weight(1f).testTag("reclean_preview_content"), state = listState,
                        verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        item {
                            Text("全书将重新净化 $count 章，保留原文 ${keep.size} 章。保留选择也适用于以后的清洗和阅读版导出。")
                        }
                        if (preview.optInt("auto_retained_count") > 0) item {
                            Text("有 ${preview.optInt("auto_retained_count")} 章清洗后会变空，已自动保留原文。")
                        }
                        if (preview.optInt("review_count") > 0) item {
                            Text("发现 ${preview.optInt("review_count")} 个疑似推广章节，仅供审查，不会自动删除。")
                        }
                        if (failures.length() > 0) item {
                            Text("有 ${failures.length()} 项无法核对。"+failures.getJSONObject(0).optString("reason"))
                        }
                        preview.optJSONArray("rule_feedback")?.let { feedback ->
                            items(feedback.length()) { i ->
                                val rule = feedback.getJSONObject(i)
                                val hits = rule.getInt("hits")
                                val result = if (hits == 0) "未命中" else "${rule.getInt("chapters")} 章共命中 $hits 处"
                                Text("规则 ${rule.getInt("index")} · $result", style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        if (filtered.isEmpty() && query.isNotBlank()) item { Text("没有匹配的章节") }
                        items(filtered, key = { it.getString("id") }) { candidate ->
                            val id = candidate.getString("id")
                            Text("目录第 ${candidate.getInt("index")} 项 · ${candidate.getString("name")}")
                            if (candidate.optString("review_reason").isNotEmpty()) Text(candidate.getString("review_reason"),
                                style = MaterialTheme.typography.bodySmall)
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Row(Modifier.weight(1f).toggleable(id in keep, role=Role.Checkbox) {
                                    keep = if (it) keep + id else keep - id
                                }.testTag("clean_keep_${candidate.getInt("index")}"),
                                    verticalAlignment = Alignment.CenterVertically) {
                                    Checkbox(checked = id in keep, onCheckedChange = null)
                                    Text("保留原文", modifier=Modifier.padding(6.dp))
                                }
                                TextButton(onClick = { focus.clearFocus(); page = 0; inspecting = id },
                                    modifier = Modifier.testTag("clean_diff_${candidate.getInt("index")}")) { Text("查看差异") }
                            }
                            HorizontalDivider()
                        }
                    }
                } else {
                    key(row, page) {
                        LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            item {
                                val result = diff
                                val change = result?.optJSONObject("change")
                                when {
                                    problem.isNotEmpty() -> Text(problem)
                                    result == null -> Text("正在核对本章原文…")
                                    change == null -> Text("此章当前没有清洗差异。")
                                    else -> {
                                        val rules = result.getJSONArray("rules")
                                        Text("本章生效规则 · " + (0 until rules.length()).joinToString("、") { rules.getString(it) })
                                        Text("原文第 ${change.getInt("line")} 行起 · 差异 ${page+1} / ${result.getInt("total")}")
                                        Text("清洗前", style=MaterialTheme.typography.titleSmall)
                                        DiffText(change, "before")
                                        Text("清洗后", style=MaterialTheme.typography.titleSmall)
                                        DiffText(change, "after")
                                    }
                                }
                            }
                            item {
                                Row {
                                    if (page > 0) TextButton(onClick = { page-- }) { Text("上一处差异") }
                                    if (page+1 < (diff?.optInt("total") ?: 0)) TextButton(onClick = { page++ }) { Text("下一处差异") }
                                }
                            }
                        }
                    }
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                    if (row != null) {
                        TextButton(onClick = { inspecting = "" }) { Text("返回章节列表") }
                    } else {
                        TextButton(onClick = onDismiss) { Text("取消") }
                        TextButton(enabled = failures.length() == 0 && (count > 0 || keep != original),
                            onClick = { onApply(keep.toList()) }, modifier=Modifier.testTag("reclean_confirm")) {
                            Text(if (count > 0) "净化 $count 章" else "保存保留设置")
                        }
                    }
                }
            }
        }
    }
}
