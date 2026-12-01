package com.webnovel.mobile

import android.content.Intent
import android.provider.Settings
import android.net.Uri
import android.provider.DocumentsContract
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
internal fun MangaCacheLocationCard() {
    val c = LocalContext.current
    val scope = rememberCoroutineScope()
    var revision by remember { mutableIntStateOf(0) }
    val current = remember(revision) { MangaCacheLocation.active(c) }
    val previous = remember(revision) { MangaCacheLocation.previous(c) }
    val pending = remember(revision) { MangaCacheLocation.pending(c) }
    var candidate by rememberSaveable { mutableStateOf<String?>(null) }
    var copy by rememberSaveable { mutableStateOf(true) }
    var busy by remember { mutableStateOf(false) }
    var error by rememberSaveable { mutableStateOf("") }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) {
            candidate = uri.toString()
            copy = true
            error = ""
        }
    }
    fun change(action: () -> Unit) {
        busy = true
        scope.launch {
            val problem = withContext(Dispatchers.IO) { runCatching(action).exceptionOrNull() }
            error = problem?.localizedMessage.orEmpty()
            busy = false
            candidate = null
            revision++
        }
    }
    WnHairlineCard {
        Column(Modifier.fillMaxWidth().padding(WnSpace.md), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("漫画缓存目录", style = MaterialTheme.typography.titleMedium)
            Text("已设置 · " + current.label)
            Text("适用于漫画临时文件和旧版缓存中的离线页。正式下载、阅读进度和封面图片缓存各自保存。", style = MaterialTheme.typography.bodySmall)
            if (pending != null) Text("待切换 · " + pending.label)
            val status = remember(revision) { MangaCacheLocation.message(c) }
            if (status.isNotEmpty()) Text(status)
            if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
            OutlinedButton(onClick = { picker.launch(null) }, enabled = !busy) { Text("选择本机缓存目录") }
            if (!current.internal) {
                val rollback = if (previous != current) previous else MangaCacheTarget.Default
                TextButton(onClick = { change { MangaCacheLocation.queue(c, rollback, false) } }, enabled = !busy) {
                    Text("退回" + rollback.label)
                }
                if (!rollback.internal) TextButton(onClick = { change {
                    MangaCacheLocation.queue(c, MangaCacheTarget.Default, false)
                } }, enabled = !busy) { Text("使用应用内原目录") }
            }
            if (pending != null) {
                Text("应用进程重启后生效。要现在切换，可等下载结束，在系统应用信息中停止应用再打开。", style = MaterialTheme.typography.bodySmall)
                TextButton(onClick = { c.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                    Uri.fromParts("package", c.packageName, null))) }) { Text("打开系统应用信息") }
                if (MangaCacheLocation.failed(c)) TextButton(onClick = { change { MangaCacheLocation.retry(c) } }, enabled = !busy) {
                    Text("重试迁移")
                }
                TextButton(onClick = { change { MangaCacheLocation.cancel(c) } }, enabled = !busy) { Text("取消切换") }
            }
        }
    }
    candidate?.let { selected ->
        val tree = Uri.parse(selected)
        AlertDialog(onDismissRequest = { if (!busy) candidate = null },
            title = { Text("切换漫画缓存目录") },
            text = { Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("从 " + current.label)
                Text("到 " + runCatching { DocumentsContract.getTreeDocumentId(tree) }.getOrDefault(selected))
                Text("下次冷启动引擎时，在所选目录中使用应用专用子目录。原文件保留，可退回。能访问所选目录的其他应用也可读取其中的文件。")
                FilterChip(selected = copy, onClick = { copy = true }, enabled = !busy, label = { Text("复制并核验已有缓存") })
                FilterChip(selected = !copy, onClick = { copy = false }, enabled = !busy, label = { Text("仅将新缓存写入这里") })
            } },
            confirmButton = { TextButton(onClick = { change {
                val target = MangaCacheLocation.choose(c, tree)
                MangaCacheLocation.queue(c, target, copy)
            } }, enabled = !busy) { Text("保存目录选择") } },
            dismissButton = { TextButton(onClick = { candidate = null }, enabled = !busy) { Text("取消") } })
    }
}
