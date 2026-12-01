package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import android.provider.DocumentsContract
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.withContext
import kotlinx.coroutines.launch

internal suspend fun restoreFromVerifiedArchive(ctx: Context, gateway: EngineGateway, uri: Uri): String =
    withContext(NonCancellable) {
        if (!gateway.stopEngine()) error("无法确认本机引擎已停止，请重试")
        val restarted: Boolean
        val result = try {
            Backup.restore(ctx, uri)
        } finally {
            restarted = gateway.connect() is EngineState.Ready
            if (restarted) FavoriteScheduleWake.foreground(ctx)
        }
        "恢复完成：写入 ${result.restored} 个文件，跳过 ${result.skipped} 个。" +
            if (restarted) "本机引擎已重启。" else "请回到书架重新连接引擎。"
    }

@Composable
internal fun AutoBackupScreen(gateway: EngineGateway, close: () -> Unit) {
    val ctx = LocalContext.current.applicationContext
    var state by remember { mutableStateOf<AutoBackupState?>(null) }
    var initialized by rememberSaveable { mutableStateOf(false) }
    var tree by rememberSaveable { mutableStateOf("") }
    var days by rememberSaveable { mutableIntStateOf(1) }
    var keep by rememberSaveable { mutableIntStateOf(3) }
    var enabled by rememberSaveable { mutableStateOf(false) }
    var selected by rememberSaveable { mutableStateOf("") }
    var preview by remember(selected) { mutableStateOf<BackupPreview?>(null) }
    var busy by remember { mutableStateOf(false) }
    var message by rememberSaveable { mutableStateOf("") }
    val change by AutoBackups.changes.collectAsState()
    val scope = rememberCoroutineScope()
    LaunchedEffect(change) {
        try {
            val current = AutoBackups.state(ctx)
            state = current
            if (!initialized) {
                tree = current.tree; days = current.days; keep = current.keep; enabled = current.enabled
                initialized = true
            }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.localizedMessage ?: "无法读取备份计划" }
    }
    fun act(block: suspend () -> String) {
        if (busy) return
        busy = true
        scope.launch {
            try { message = block() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.localizedMessage ?: "操作失败" }
            finally { busy = false }
        }
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) {
            try { AutoBackups.take(ctx, uri); tree = uri.toString(); message = "已选择目录，请保存计划" }
            catch (e: Exception) { message = "目录未授予持久读写权限，请重新选择" }
        }
    }
    LaunchedEffect(selected) {
        if (selected.isNotEmpty()) {
            try { preview = AutoBackups.withPoint(ctx, selected) { Backup.preview(ctx, it) } }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { selected = ""; message = e.localizedMessage ?: "恢复点无法读取" }
        }
    }
    var discard by rememberSaveable { mutableStateOf(false) }
    fun back() {
        if (busy) return
        if (selected.isNotEmpty()) { selected = ""; return }
        val saved = state
        if (saved != null && (tree != saved.tree || days != saved.days || keep != saved.keep || enabled != saved.enabled))
            discard = true
        else close()
    }
    BackHandler(onBack = ::back)
    if (discard) AlertDialog(onDismissRequest = { discard = false }, title = { Text("放弃未保存的备份计划？") },
        confirmButton = { TextButton({ discard = false; close() }) { Text("放弃更改") } },
        dismissButton = { TextButton({ discard = false }) { Text("继续编辑") } })
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        TextButton(::back, enabled = !busy) {
            Text(if (selected.isEmpty()) "← 返回备份与恢复" else "← 返回自动备份")
        }
        if (selected.isNotEmpty()) {
            Text("恢复预览", style = MaterialTheme.typography.headlineSmall)
            val p = preview
            if (p == null) Text("正在校验恢复点…") else {
                Text("${p.createdAt} · ${p.entries.size} 个文件 · ${Export.human(p.bytes)}")
                Text("将覆盖对应的配置与进度，批注按作品版本合并。")
                p.samples.forEach { Text(it) }
                Text("书源配置 · ${p.entries.count { it.startsWith("sources/") }} 个文件")
                p.entries.filterNot { it.startsWith("sources/") }.take(25).forEach { Text(it) }
                if (p.skipped > 0) Text("缺失 ${p.skipped} 个文件，将跳过。")
                Button({ val id = selected; act {
                    val result = AutoBackups.withPoint(ctx, id) { restoreFromVerifiedArchive(ctx, gateway, it) }
                    selected = ""
                    result
                } }, enabled = !busy, modifier = Modifier.testTag("backup_point_confirm")) { Text("确认恢复这些数据") }
            }
        } else {
            Text("自动备份", style = MaterialTheme.typography.headlineSmall)
            val current = state
            if (current != null) {
                Text(if (current.enabled) "已启用 · 每 ${current.days} 天 · 每个目录保留 ${current.keep} 份" else "计划已关闭")
                OutlinedButton({ picker.launch(tree.takeIf { it.isNotBlank() }?.let(Uri::parse)) }, enabled = !busy) {
                    Text(if (tree.isEmpty()) "选择备份目录" else "重新选择备份目录")
                }
                if (tree.isNotEmpty()) {
                    Text("目录 · " + DocumentsContract.getTreeDocumentId(Uri.parse(tree)))
                    if (!AutoBackups.granted(ctx, tree)) Text("目录授权已失效，可重新授权或使用最近成功的本机恢复点。")
                }
                Row { listOf(1 to "每天", 7 to "每周").forEach { (n, label) ->
                    FilterChip(days == n, { days = n }, { Text(label) }, enabled = !busy)
                    Spacer(Modifier.width(8.dp))
                } }
                Row {
                    TextButton({ keep-- }, enabled = !busy && keep > 2) { Text("减少") }
                    Text("保留 $keep 份", Modifier.padding(top = 12.dp))
                    TextButton({ keep++ }, enabled = !busy && keep < 7) { Text("增加") }
                }
                FilterChip(enabled, { enabled = !enabled }, { Text("启用定时备份") }, enabled = !busy)
                Button({ act { AutoBackups.configure(ctx, tree, days, keep, enabled); "备份计划已保存" } },
                    enabled = !busy && (!enabled || tree.isNotEmpty())) { Text("保存备份计划") }
                Text("配置、分组、书签和阅读进度随备份保存。小说正文和漫画页需另行导出。")
                Text("系统按周期安排，读回校验后才轮转。最近成功的本机副本随应用卸载清除。")
                OutlinedButton({ act { AutoBackups.run(ctx, scheduled = false); "已生成并核验恢复点" } },
                    enabled = !busy && current.tree.isNotEmpty()) { Text("立即备份到已保存目录") }
                if (current.message.isNotEmpty()) Text(current.message)
                Text("恢复点", style = MaterialTheme.typography.titleMedium)
                if (current.points.isEmpty()) Text("尚无成功备份")
                current.points.forEachIndexed { i, point ->
                    TextButton({ message = ""; selected = point.id }, enabled = !busy,
                        modifier = Modifier.testTag("backup_point_$i")) {
                        Text("${point.time} · " + if (i == 0) "最近成功 · 可在本机恢复" else "目录中的备份")
                    }
                }
            }
        }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (message.isNotEmpty()) Text(message)
    }
}
