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
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

private val repositoryStates = mapOf("" to "全部状态", "new" to "可安装", "update" to "有更新",
    "installed" to "已安装", "unsupported" to "暂不支持")
private const val repositories = "/api/sources/repositories"

private fun JSONObject.rows(key: String): List<JSONObject> {
    val rows = optJSONArray(key) ?: return emptyList()
    return (0 until rows.length()).mapNotNull { rows.optJSONObject(it) }
}

private fun HttpText.repositoryData(): JSONObject {
    val data = runCatching { JSONObject(body) }.getOrNull()
    if (!ok || data == null) error(data?.optString("error")?.ifBlank { null } ?: "仓库请求失败（HTTP $code）")
    return data
}

private fun sampleText(report: JSONObject): String {
    val stages = report.optJSONObject("stages")
    val content = stages?.optJSONObject("content")
    val status = when (report.optString("status")) {
        "verified" -> "读到样章"
        "partial" -> "部分通过"
        "unsupported" -> "缺少运行环境"
        else -> "取样失败"
    }
    return (listOf(status, report.optString("tested_at"), stages?.optJSONObject("search")?.optJSONObject("sample")?.optString("name"))
        + listOf("search", "toc", "content").map { stages?.optJSONObject(it)?.optString("detail") }
        + listOf(content?.optJSONObject("sample")?.optString("name"), content?.optString("excerpt"), report.optString("reason")))
        .filterNotNull().filter { it.isNotBlank() }.joinToString("\n")
}

@Composable
internal fun SourceRepositoryDialog(gateway: EngineGateway, ep: EngineEndpoint, onClose: () -> Unit) {
    var key by rememberSaveable { mutableStateOf("") }
    var address by rememberSaveable { mutableStateOf("") }
    var filter by rememberSaveable(key) { mutableStateOf("") }
    var stateFilter by rememberSaveable(key) { mutableStateOf("") }
    var showStates by remember(key) { mutableStateOf(false) }
    var update by remember { mutableIntStateOf(0) }
    var data by remember(key) { mutableStateOf<JSONObject?>(null) }
    var message by remember { mutableStateOf("") }
    var sample by remember(key) { mutableStateOf<Pair<Int, String>?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    fun run(task: suspend () -> Unit) {
        if (busy) return
        busy = true
        message = ""
        scope.launch {
            try { task() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (e: Exception) { message = e.message ?: "操作失败" }
            finally { busy = false }
        }
    }
    fun refresh(url: String) = run {
        val result = gateway.httpPost(ep.port, "/api/sources/repositories", JSONObject().put("url", url).toString()).repositoryData()
        if (key == result.getString("id")) data = result else key = result.getString("id")
        sample = null
    }
    fun back() {
        if (busy) return
        if (key.isEmpty()) onClose() else { key = ""; message = "" }
    }
    LaunchedEffect(key, update) {
        try {
            data = gateway.httpText(ep.port, if (key.isEmpty()) repositories else "$repositories/$key").repositoryData()
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (e: Exception) { message = e.message ?: "读取清单失败" }
    }
    val catalog = data
    val displayedKey = catalog?.optString("id").orEmpty()
    Dialog(onDismissRequest = ::back, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 16.dp)) {
                TextButton(onClick = ::back, enabled = !busy, modifier = Modifier.testTag("repository_back")) { Text("← 返回") }
                Text("书源仓库", style = MaterialTheme.typography.headlineSmall)
                if (busy || data == null && message.isBlank()) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (message.isNotEmpty()) Text(message)
                if (data == null && message.isNotEmpty()) TextButton(onClick = { update++ }) { Text("重试") }
                if (catalog != null) key(displayedKey) {
                    LazyColumn(Modifier.fillMaxSize().testTag("repository_list"),
                        verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (displayedKey.isEmpty()) {
                            item {
                                OutlinedTextField(address, { address = it }, Modifier.fillMaxWidth(),
                                    label = { Text("仓库地址") }, singleLine = true)
                                Button(enabled = !busy && address.isNotBlank(), onClick = { refresh(address.trim()) }) {
                                    Text("添加仓库")
                                }
                                Text("已订阅", style = MaterialTheme.typography.titleMedium)
                                if (catalog.rows("saved").isEmpty()) Text("还没有订阅仓库")
                            }
                            items(catalog.rows("saved")) { repo ->
                                TextButton(enabled = !busy, onClick = { message = ""; key = repo.getString("id") }) {
                                    Text(repo.getString("url") + " · " + repo.getInt("count") + " 项")
                                }
                            }
                            item { Text("公共仓库", style = MaterialTheme.typography.titleMedium) }
                            items(catalog.rows("presets")) { repo ->
                                OutlinedButton(enabled = !busy, onClick = { refresh(repo.getString("url")) }) {
                                    Text(repo.getString("name"))
                                }
                            }
                        } else {
                            val entries = catalog.rows("items").filter { row ->
                                (stateFilter.isEmpty() || row.optString("state") == stateFilter) &&
                                    listOf("name", "url", "language", "format").any { row.optString(it).contains(filter.trim(), true) }
                            }
                            item {
                                Text(catalog.getString("url"), style = MaterialTheme.typography.bodySmall)
                                Text("${catalog.getJSONArray("items").length()} 项 · ${catalog.getString("checked")}")
                                Row {
                                    TextButton(enabled = !busy, onClick = { refresh(catalog.getString("url")) }) { Text("检查更新") }
                                    TextButton(enabled = !busy, onClick = { run {
                                        gateway.httpDelete(ep.port, "$repositories/$displayedKey").repositoryData()
                                        key = ""; message = "已取消订阅，已安装的书源仍可使用"
                                    } }) { Text("取消订阅") }
                                }
                                OutlinedTextField(filter, { filter = it }, label = { Text("筛选书源") }, singleLine = true)
                                Box {
                                    TextButton(onClick = { showStates = true }) { Text(repositoryStates.getValue(stateFilter)) }
                                    DropdownMenu(expanded = showStates, onDismissRequest = { showStates = false }) {
                                        for ((value, label) in repositoryStates) {
                                            DropdownMenuItem(text = { Text(label) }, onClick = { stateFilter = value; showStates = false })
                                        }
                                    }
                                }
                                if (entries.isEmpty()) Text("没有匹配的书源")
                            }
                            items(entries, key = { it.getInt("index") }) { row ->
                                val index = row.getInt("index")
                                fun action(name: String) = run {
                                    val body = JSONObject().put("generation", catalog.getString("generation"))
                                        .put("expected", row.getString("expected")).put("index", index).put("action", name)
                                    val result = gateway.httpPost(ep.port, "/api/sources/repositories/${displayedKey}/action", body.toString()).repositoryData()
                                    val report = result.optJSONObject("sample")
                                    val impact = result.optJSONObject("impact")
                                    if (impact != null) {
                                        val names = impact.getJSONArray("names")
                                        sample = index to ("本地 ${impact.getInt("books")} 部作品，已缓存 ${impact.getInt("chapters")} 章" +
                                            (0 until names.length()).joinToString("") { "\n" + names.getString(it) })
                                    } else if (report == null) {
                                        data = gateway.httpText(ep.port, "$repositories/$displayedKey").repositoryData()
                                        sample = null
                                        message = result.optString("message")
                                    } else {
                                        sample = index to sampleText(report)
                                        data = gateway.httpText(ep.port, "$repositories/$displayedKey").repositoryData()
                                    }
                                }
                                Text(row.getString("name"), style = MaterialTheme.typography.titleMedium)
                                Text(listOf("language","format","note").joinToString(" · ") { row.getString(it) })
                                if (row.has("url")) Text(row.getString("url"), style = MaterialTheme.typography.bodySmall)
                                row.optJSONArray("fields")?.let { fields ->
                                    if (fields.length() > 0) Text("变更字段 · " + (0 until fields.length()).joinToString("、") { fields.getString(it) })
                                }
                                Row {
                                    if (row.getString("state") != "unsupported")
                                        TextButton(enabled = !busy, onClick = { action("sample") }) { Text("试读样章") }
                                    when (row.getString("state")) {
                                        "new" -> TextButton(enabled = !busy, onClick = { action("install") }) { Text("安装此源") }
                                        "update" -> TextButton(enabled = !busy, onClick = { action("install") }) { Text("更新此源") }
                                    }
                                }
                                if (row.getString("state") == "update")
                                    TextButton(enabled = !busy, onClick = { action("impact") }) { Text("查看更新影响") }
                                if (row.optBoolean("rollback"))
                                    TextButton(enabled = !busy, onClick = { action("rollback") }) { Text("撤回规则更新") }
                                val evidence = sample?.takeIf { it.first == index }?.second
                                    ?: row.optJSONObject("last_sample")?.let(::sampleText)
                                evidence?.let { Text(it) }
                                HorizontalDivider()
                            }
                        }
                    }
                }
            }
        }
    }
}
