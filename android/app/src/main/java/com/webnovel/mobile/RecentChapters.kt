package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONObject

@Composable
internal fun RecentChaptersEntry(gateway: EngineGateway, ep: EngineEndpoint, key: String) {
    var open by rememberSaveable(key) { mutableStateOf(false) }
    TextButton(onClick = { open = true }) { Text("复查最近章节") }
    if (!open) return
    var limit by rememberSaveable(key) { mutableIntStateOf(3) }
    var checking by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("") }
    var report by remember { mutableStateOf<JSONObject?>(null) }
    LaunchedEffect(checking) {
        if (!checking) return@LaunchedEffect
        report = null
        status = "正在与书源核对…"
        try {
            val begin = gateway.httpPost(ep.port, bookPath(key, "/check-update?mode=recent&limit=$limit"))
            require(begin.ok) { JSONObject(begin.body).optString("error", "无法开始复查") }
            val result = withTimeoutOrNull(240_000L) {
                var data: JSONObject
                do {
                    val response = gateway.httpText(ep.port, bookPath(key, "/check-status?mode=recent"))
                    data = JSONObject(response.body)
                    require(response.ok) { data.optString("error", "无法读取复查结果") }
                    if (data.optString("status") == "checking") delay(700)
                } while (data.optString("status") == "checking")
                data
            } ?: error("请稍后重新复查")
            require(result.optString("status") == "done" && result.has("items")) { result.optString("message", "暂时无法核对书源") }
            status = "本次新发现修订 ${result.getInt("revised")} 章，新增 ${result.getInt("added")} 章。暂时无法核对 ${result.getInt("unavailable")} 章。"
            report = result
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (error: Exception) { status = error.message ?: "复查失败，请稍后重试" }
        finally { checking = false }
    }
    AlertDialog(onDismissRequest = { open = false }, title = { Text("复查最近章节") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("联网核对本地目录末尾的章节，并查看书源末尾同样范围内的新增章。保留已下载版本。")
                Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                    for (n in listOf(3, 5, 10)) FilterChip(selected = limit == n, enabled = !checking,
                        onClick = { limit = n }, label = { Text("${n}章") })
                }
                if (status.isNotEmpty()) Text(status)
                report?.getJSONArray("items")?.let { rows ->
                    for (i in 0 until rows.length()) {
                        val row = rows.getJSONObject(i)
                        HorizontalDivider()
                        val kind = when (row.getString("kind")) {
                            "revised" -> "修订"
                            "added" -> "新增"
                            "same" -> "与本地一致"
                            else -> "暂时无法核对"
                        }
                        val seen = if (row.has("first_seen") && !row.getBoolean("first_seen")) "已见" else ""
                        Text(row.getString("name") + " · " + seen + kind)
                        if (row.has("before")) {
                            Text("本地：" + row.getString("before"))
                            Text("书源：" + row.getString("after"))
                        }
                        if (row.has("reason")) Text(row.getString("reason"))
                    }
                }
            }
        }, confirmButton = { TextButton(enabled = !checking, onClick = { checking = true }) { Text("开始复查") } },
        dismissButton = { TextButton(onClick = { open = false }) { Text("关闭") } })
}
