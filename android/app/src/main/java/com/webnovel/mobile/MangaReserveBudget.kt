package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun MangaReserveBudget(gateway: MangaSearchGateway, port: Int, source: String, book: String, close: () -> Unit) {
    val path = mangaPath(source, book, "/offline-reserve/budget")
    val scope = rememberCoroutineScope()
    var first by rememberSaveable(path) { mutableStateOf("") }
    var last by rememberSaveable(path) { mutableStateOf("") }
    var cap by rememberSaveable(path) { mutableStateOf("") }
    var floor by rememberSaveable(path) { mutableStateOf("") }
    var report by remember(path) { mutableStateOf<JSONObject?>(null) }
    var error by remember(path) { mutableStateOf("") }
    var busy by remember(path) { mutableStateOf(true) }
    val valid = listOf(first, last, cap, floor).all { it.toLongOrNull() != null } &&
        first.toLong() > 0 && last.toLong() >= first.toLong() && cap.toLong() > 0 && floor.toLong() >= 0

    suspend fun load(initial: Boolean = false, submit: Boolean = false) {
        busy = true
        error = ""
        try {
            val previous = report
            var result = when {
                submit -> {
                    val body = JSONObject().put("first", first.toLong()).put("last", last.toLong())
                        .put("limit_bytes", cap.toLong()).put("reserve_bytes", floor.toLong())
                        .put("revision", requireNotNull(previous).getString("revision"))
                    gateway.httpPost(port, path, body.toString()).parsed()
                }
                initial -> gateway.httpText(port, path).parsed()
                else -> gateway.httpText(port, "$path?first=$first&last=$last").parsed()
            }
            if (initial && first.isEmpty()) {
                first = result.getInt("first").toString()
                last = result.getInt("last").toString()
                cap = result.getLong("limit_bytes").toString()
                floor = result.getLong("reserve_bytes").toString()
            } else if (initial && valid) {
                result = gateway.httpText(port, "$path?first=$first&last=$last").parsed()
            }
            report = result
            while (result.optString("state") in listOf("running", "queued")) {
                delay(700)
                result = gateway.httpText(port, "$path?first=$first&last=$last").parsed()
                report = result
            }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { report = null; error = e.message ?: "无法核对备读范围" }
        finally { busy = false }
    }
    LaunchedEffect(path) { load(initial = true) }
    AlertDialog(onDismissRequest = close, title = { Text("按字节预算备读") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            Text("按目录顺序补取缺页，所选范围已有页图计入上限。")
            BudgetInput("起始目录序号", "first", first, !busy) { first = it; report = null }
            BudgetInput("结束目录序号", "last", last, !busy) { last = it; report = null }
            BudgetInput("备读上限（字节）", "cap", cap, !busy) { cap = it; report = null }
            BudgetInput("磁盘保留量（字节）", "floor", floor, !busy) { floor = it; report = null }
            report?.let { r ->
                Text(buildString {
                    appendLine("${r.getString("first_name")} 至 ${r.getString("last_name")}")
                    appendLine("已占 ${r.getLong("occupied_bytes")} 字节，已知待取约 ${r.getLong("known_missing_bytes")} 字节")
                    appendLine("体积未知 ${r.getInt("unknown_pages")} 页，另有 ${r.getInt("unknown_chapters")} 话页数待查")
                    val free = r.getLong("free_bytes")
                    val available = minOf((cap.toLongOrNull() ?: 0) - r.getLong("occupied_bytes"),
                        free - (floor.toLongOrNull() ?: 0)).coerceAtLeast(0)
                    appendLine("磁盘可用 ${free} 字节，可再存 ${available} 字节")
                    appendLine("连续可读 ${r.getInt("continuous")} 话 " + r.getString("through").let { if (it.isEmpty()) "" else "至 $it" })
                    append("本次已接收 ${r.getLong("transferred_bytes")} 字节")
                    val reason = r.optString("reason")
                    val state = when (r.optString("state")) {
                        "done" -> "备读完成"
                        "running" -> "正在备读"
                        "queued" -> "已排队"
                        else -> ""
                    }
                    if (reason.isNotBlank() || state.isNotBlank()) append("\n" + reason.ifBlank { state })
                }, modifier = Modifier.testTag("budget_report"))
            }
            if (busy) Text("正在核对或备读…")
            if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
            TextButton(onClick = { scope.launch { load(initial = first.isEmpty()) } },
                enabled = !busy && (valid || first.isEmpty())) { Text("核对范围与空间") }
        }
    }, confirmButton = {
        TextButton(onClick = { scope.launch { load(submit = true) } }, enabled = !busy && valid && report != null) {
            Text("按此预算开始")
        }
    }, dismissButton = { TextButton(close) { Text("返回") } })
}

@Composable
private fun BudgetInput(label: String, field: String, value: String, enabled: Boolean, change: (String) -> Unit) {
    OutlinedTextField(value, onValueChange = { if (it.length <= 16 && it.all { c -> c in '0'..'9' }) change(it) },
        label = { Text(label) }, enabled = enabled, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        modifier = Modifier.fillMaxWidth().testTag("budget_$field"))
}
