package com.webnovel.mobile

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp

@Composable
@OptIn(ExperimentalLayoutApi::class)
internal fun MangaMetadataCbzDialog(
    gateway: EngineGateway, ep: EngineEndpoint, source: String, comicId: String, title: String,
    onDismiss: () -> Unit, onSave: (Uri?, String) -> Unit,
) {
    var chapterId by rememberSaveable { mutableStateOf<String?>(null) }
    var direction by rememberSaveable { mutableStateOf("auto") }
    var pendingSuffix by rememberSaveable { mutableStateOf<String?>(null) }
    val create = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument("application/vnd.comicbook+zip"),
    ) { uri ->
        pendingSuffix?.let { onSave(uri, it) }
        onDismiss()
    }

    var attempt by remember { mutableIntStateOf(0) }
    var inventory by remember(gateway, ep, source, comicId, attempt) { mutableStateOf<LocalMediaInventory?>(null) }
    var failed by remember(gateway, ep, source, comicId, attempt) { mutableStateOf(false) }
    LaunchedEffect(gateway, ep, source, comicId, attempt) {
        val reply = gateway.httpText(ep.port, mangaPath(source, comicId, "/local-media"))
        val local = if (reply.ok) EngineData.mangaLocalMedia(reply.body) else null
        if (local != null && local.source == source && local.comicId == comicId) inventory = local
        else failed = true
    }
    val complete = remember(inventory) { inventory?.media.orEmpty().filterNot { it.partial } }
    val names = remember(complete) { complete.groupingBy { it.name }.eachCount() }
    val selected = complete.firstOrNull { it.id == chapterId }
    val imported = source == "local_cbz"
    val canSave = if (chapterId == null) imported || complete.isNotEmpty() else selected != null
    var mail by rememberSaveable(source, comicId) { mutableStateOf(false) }
    if (mail) {
        val path = Uri.Builder().appendPath("reader-mail").appendPath("comic").appendPath(source).appendPath(comicId)
            .appendQueryParameter("direction", direction).apply { selected?.let { appendQueryParameter("chapter_id", it.id) } }
        ReaderMailDialog("/" + path.toString().trimStart('/')) { mail = false }
        return
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("导出带书目信息的 CBZ") },
        text = {
            LazyColumn(Modifier.testTag("metadata_cbz_options")) {
                item {
                    TextButton(onClick = { mail = true }, enabled = canSave) { Text("发送到阅读器") }
                    Text("阅读方向", style = MaterialTheme.typography.titleSmall)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        for ((value, label) in listOf("auto" to "原书", "ltr" to "左至右", "rtl" to "右至左")) {
                            FilterChip(selected = direction == value, onClick = { direction = value },
                                label = { Text(label) })
                        }
                    }
                    Text("导出范围", style = MaterialTheme.typography.titleSmall)
                    MangaExportScopeOption(if (imported) "整册（已导入的原书）" else "整册（所有完整下载的章节）",
                        chapterId == null) { chapterId = null }
                }
                items(complete, key = { it.id }) { row ->
                    val label = if (names.getValue(row.name) > 1) "${row.name}（${row.id}）" else row.name
                    MangaExportScopeOption(label, chapterId == row.id) { chapterId = row.id }
                }
                item {
                    when {
                        failed -> {
                            Text("读取本地章节失败")
                            TextButton(onClick = { attempt++ }) { Text("重新读取") }
                        }
                        inventory == null -> Text("正在读取本地章节…")
                        complete.isEmpty() -> Text("暂无完整下载的章节")
                        else -> Unit
                    }
                }
            }
        },
        confirmButton = {
            TextButton(enabled = canSave && pendingSuffix == null, onClick = {
                val query = Uri.Builder().appendQueryParameter("direction", direction)
                selected?.let { query.appendQueryParameter("chapter_id", it.id) }
                pendingSuffix = "/metadata-cbz?" + query.build().encodedQuery
                val name = listOfNotNull(title.ifBlank { comicId }, selected?.name).joinToString("-")
                create.launch(Export.safeFileName(name, comicId) + "-书目版.cbz")
            }) { Text("选择保存位置") }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("取消") } },
    )
}

@Composable
internal fun MangaExportScopeOption(label: String, selected: Boolean, choose: () -> Unit) {
    Row(Modifier.fillMaxWidth().selectable(selected, role = Role.RadioButton, onClick = choose)
        .heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
        RadioButton(selected = selected, onClick = null)
        Text(label, Modifier.padding(start = 8.dp))
    }
}
