package com.webnovel.mobile

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private fun JSONArray.rows() = List(length()) { getJSONObject(it) }

@Composable
internal fun RestoreReviewScreen(
    gateway: EngineGateway, point: String? = null, uri: Uri? = null, close: (String) -> Unit,
) {
    val ctx = LocalContext.current.applicationContext
    val scope = rememberCoroutineScope()
    var report by remember(point, uri) { mutableStateOf<JSONObject?>(null) }
    var attempt by remember { mutableIntStateOf(0) }
    var readback by remember { mutableStateOf<List<String>?>(null) }
    var notice by remember { mutableStateOf("") }
    var working by remember { mutableStateOf(false) }
    var committing by remember { mutableStateOf(false) }
    var expanded by remember { mutableStateOf(setOf("保留本地编辑", "替换", "随文件替换移除")) }
    suspend fun <T> withArchive(run: suspend (Uri) -> T): T =
        if (point != null) AutoBackups.withPoint(ctx, point, run) else run(requireNotNull(uri))

    LaunchedEffect(point, uri, attempt) {
        report = null
        readback = null
        notice = "正在对照本机记录…"
        try {
            report = withArchive { Backup.review(ctx, it) }
            notice = ""
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { notice = e.localizedMessage ?: "读取失败，请重新选择备份" }
    }
    fun cancel() { if (!committing) close("已取消恢复") }
    BackHandler(onBack = ::cancel)
    val groups = remember(report) { report?.getJSONArray("rows")?.rows()?.groupBy { it.getString("action") }.orEmpty() }
    Column(Modifier.fillMaxSize().padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row {
            TextButton(::cancel, enabled = !committing) { Text("取消") }
            Text("恢复前预览", style = MaterialTheme.typography.headlineSmall)
        }
        report?.let { Text("${it.getString("created")} · ${it.getInt("files")} 个文件 · ${Export.human(it.getLong("bytes"))}") }
        if (notice.isNotEmpty()) Text(notice)
        LazyColumn(Modifier.weight(1f).fillMaxWidth().testTag("restore_review_list")) {
            if (readback != null) {
                item { Text("隔离库已读回", style = MaterialTheme.typography.titleMedium) }
                items(readback.orEmpty()) { Text(it) }
            }
            for ((action, rows) in groups) {
                item {
                    TextButton({ expanded = if (action in expanded) expanded - action else expanded + action }) {
                        Text("$action · ${rows.size}")
                    }
                }
                if (action in expanded) items(rows) { row ->
                    val before = row.getString("before").takeIf(String::isNotBlank)?.let { "本机：$it" }.orEmpty()
                    val after = row.getString("after").takeIf(String::isNotBlank)?.let { "备份：$it" }.orEmpty()
                    Text(listOf(row.getString("category"), row.getString("path"), row.getString("record"), before, after)
                        .filter(String::isNotBlank).joinToString(" · "), Modifier.padding(bottom = 6.dp))
                }
            }
            report?.let { item { Text(it.getString("excluded")) } }
        }
        val version = report?.getString("revision")
        if (working) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (version == null) {
            OutlinedButton({ attempt++ }, enabled = !working) { Text("重新预览") }
        } else {
            OutlinedButton({
                working = true
                scope.launch {
                    try {
                        val rows = withArchive { Backup.trial(ctx, it, version) }
                        readback = List(rows.length()) { rows.getString(it) }
                        notice = "试恢复完成"
                    } catch (e: CancellationException) { throw e }
                    catch (e: Exception) { report = null; readback = null; notice = e.localizedMessage ?: "试恢复失败" }
                    finally { working = false }
                }
            }, enabled = !working) { Text("隔离试恢复") }
            Button({
                notice = "正在核对并恢复…"
                committing = true
                working = true
                scope.launch {
                    try {
                        val result = if (point == null) restoreFromVerifiedArchive(ctx, gateway, requireNotNull(uri), version)
                            else restoreFromPoint(ctx, gateway, point, version)
                        close(result)
                    } catch (e: CancellationException) { throw e }
                    catch (e: Exception) { report = null; readback = null; notice = e.localizedMessage ?: "恢复失败" }
                    finally { committing = false; working = false }
                }
            }, enabled = !working, modifier = Modifier.testTag("backup_point_confirm")) { Text("确认恢复这些数据") }
        }
    }
}
