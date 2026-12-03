package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withContext

private data class BackgroundOperation(
    val label: String, val state: String, val step: String,
    val done: Int = 0, val total: Int? = null, val unit: String = "个文件",
    val failed: Int = 0, val current: List<String> = emptyList(),
)

// The Android restore stops the Python service. Its progress belongs to the app process.
private val restoreGate = Mutex()
private val nativeRestore = MutableStateFlow<BackgroundOperation?>(null)

private fun restoreStep(step: String, done: Int = 0, total: Int? = null) {
    nativeRestore.value = BackgroundOperation("备份恢复", "running", step, done, total)
}

private suspend fun observeRestore(block: suspend () -> String): String = withContext(NonCancellable) {
    check(restoreGate.tryLock()) { "另一个恢复任务正在运行" }
    try {
        restoreStep("正在读取恢复点")
        block()
    } catch (e: Exception) {
        nativeRestore.value = BackgroundOperation("备份恢复", "failed", e.localizedMessage ?: "恢复失败")
        throw e
    } finally {
        restoreGate.unlock()
    }
}

private suspend fun restoreArchive(ctx: Context, gateway: EngineGateway, uri: Uri, revision: String?): String {
    restoreStep("正在停止本机引擎")
    check(gateway.stopEngine()) { "无法确认本机引擎已停止，请重试" }
    restoreStep("正在校验备份内容")
    suspend fun reconnect(): String {
        val state = try {
            gateway.connect()
        } catch (e: Exception) {
            EngineState.Failed("restore", e.localizedMessage ?: "重连失败")
        }
        gateway.restoreReconnects.emit(state)
        if (state !is EngineState.Ready) return "请回到书架重新连接本机引擎"
        FavoriteScheduleWake.foreground(ctx)
        return "本机引擎已重启"
    }

    val result = try {
        if (revision == null) Backup.restore(ctx, uri, ::restoreStep)
        else Backup.restoreReviewed(ctx, uri, revision, ::restoreStep)
    } catch (e: Exception) {
        restoreStep("恢复失败，正在重新连接本机引擎")
        throw IllegalStateException("${e.localizedMessage ?: "无法读取备份"}。${reconnect()}", e)
    }
    restoreStep("正在重启本机引擎", result.restored, result.restored)
    val connection = reconnect()
    nativeRestore.value = BackgroundOperation("备份恢复", "completed", "恢复已提交，$connection",
        result.restored, result.restored)
    return "恢复完成：写入 ${result.restored} 个文件，跳过 ${result.skipped} 个（备份时间 ${result.createdAt}）。$connection。"
}

internal suspend fun restoreFromVerifiedArchive(ctx: Context, gateway: EngineGateway, uri: Uri, revision: String? = null) =
    observeRestore { restoreArchive(ctx, gateway, uri, revision) }

internal suspend fun restoreFromPoint(ctx: Context, gateway: EngineGateway, id: String, revision: String) =
    observeRestore { AutoBackups.withPoint(ctx, id) { restoreArchive(ctx, gateway, it, revision) } }

@Composable
internal fun BackgroundOperationsButton(gateway: EngineGateway, ep: EngineEndpoint?) {
    var open by rememberSaveable { mutableStateOf(false) }
    TextButton(onClick = { open = true }, modifier = Modifier.testTag("background_operations")) { Text("后台任务") }
    if (!open) return
    val local by nativeRestore.collectAsState()
    var rows by remember(ep) { mutableStateOf(emptyList<BackgroundOperation>()) }
    var notice by remember(ep) { mutableStateOf("正在读取后台进度…") }
    LaunchedEffect(ep) {
        if (ep == null) {
            notice = "本机引擎离线，书库进度暂不可用"
            return@LaunchedEffect
        }
        while (true) {
            try {
                val list = gateway.httpText(ep.port, "/api/background-operations").parsed().getJSONArray("operations")
                rows = List(list.length()) { i ->
                    val row = list.getJSONObject(i)
                    val current = row.getJSONArray("current")
                    BackgroundOperation(row.getString("label"), row.getString("state"), row.getString("step"),
                        row.getInt("done"), if (row.isNull("total")) null else row.getInt("total"),
                        row.getString("unit"), row.getInt("failed"), List(current.length()) { current.getString(it) })
                }
                notice = ""
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { notice = "暂时无法读取书库进度，稍后自动重试" }
            delay(if (rows.any { it.state == "running" } || notice.isNotEmpty()) 1000 else 3000)
        }
    }
    AlertDialog(onDismissRequest = { open = false }, title = { Text("后台任务") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            val jobs = listOfNotNull(local) + rows
            if (notice.isNotEmpty()) Text(notice)
            if (jobs.isEmpty() && notice.isEmpty()) Text("暂无后台任务")
            if (jobs.isNotEmpty()) Text("进行中 ${jobs.count { it.state == "running" }} 项")
            for (job in jobs) {
                val status = when (job.state) { "running" -> "进行中"; "completed" -> "已完成"; else -> "有失败" }
                Text("${job.label} · $status", style = MaterialTheme.typography.titleSmall)
                Text((listOf(job.step) + job.current).joinToString(" · "))
                job.total?.let {
                    Text("已处理 ${job.done} / $it ${job.unit}" + if (job.failed > 0) " · ${job.failed} 部失败" else "")
                }
            }
        }
    }, confirmButton = { TextButton(onClick = { open = false }) { Text("关闭") } })
}
