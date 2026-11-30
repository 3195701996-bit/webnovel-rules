package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import java.io.IOException

/** Retain the single SAF write across activity recreation. Never replay a write from saved state. */
internal class EinkExportJob : ViewModel() {
    var writing by mutableStateOf(false)
        private set
    var completed by mutableStateOf<String?>(null)
        private set
    var error by mutableStateOf<String?>(null)
        private set

    fun save(context: Context, ep: EngineEndpoint, path: String, uri: Uri, format: EinkFormat) {
        if (writing) return
        writing = true
        error = null
        viewModelScope.launch {
            try {
                val result = Export.streamToUri(context, ep.port, ep.token, path, uri, readTimeoutMs = 600_000)
                if (result.bytes == 0L) throw IOException("引擎返回了空文件")
                completed = "${format.name} · ${Export.human(result.bytes)}"
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                error = failure.localizedMessage ?: "写入失败，请重新选择保存位置"
            } finally {
                writing = false
            }
        }
    }

    fun reset() {
        if (!writing) {
            completed = null
            error = null
        }
    }
}

@Composable
internal fun MangaEinkExportDialog(
    gateway: EngineGateway, ep: EngineEndpoint, source: String, comicId: String, title: String,
    onDismiss: () -> Unit,
) {
    val context = LocalContext.current.applicationContext
    val path = mangaPath(source, comicId)
    val job: EinkExportJob = viewModel(key = "eink:$path")
    var custom by rememberSaveable { mutableStateOf(false) }
    var width by rememberSaveable { mutableStateOf(einkDefault.width.toString()) }
    var height by rememberSaveable { mutableStateOf(einkDefault.height.toString()) }
    var palette by rememberSaveable { mutableStateOf("gray16") }
    var format by rememberSaveable { mutableStateOf(EinkFormat.CBZ) }
    var direction by rememberSaveable { mutableStateOf("auto") }
    var chapterId by rememberSaveable { mutableStateOf<String?>(null) }
    var pendingPath by rememberSaveable { mutableStateOf<String?>(null) }
    var pickerMessage by rememberSaveable { mutableStateOf<String?>(null) }
    val create = rememberLauncherForActivityResult(
        remember(format) { ActivityResultContracts.CreateDocument(format.mimeType) },
    ) { uri ->
        val request = pendingPath
        pendingPath = null
        if (uri == null) pickerMessage = "已取消保存"
        else if (request != null) job.save(context, ep, request, uri, format)
    }

    fun close() {
        if (!job.writing) {
            job.reset()
            onDismiss()
        }
    }

    if (job.writing || job.completed != null || job.error != null) {
        AlertDialog(onDismissRequest = ::close,
            title = { Text(when {
                job.writing -> "正在导出墨水屏漫画"
                job.error != null -> "墨水屏导出失败"
                else -> "墨水屏导出完成"
            }) },
            text = {
                if (job.writing) LinearProgressIndicator(Modifier.fillMaxWidth())
                else Text(job.error ?: "已保存到所选位置 · ${job.completed}")
            }, confirmButton = {
                if (job.error != null) TextButton(onClick = { job.reset() }) { Text("重新设置") }
                else if (!job.writing) TextButton(onClick = ::close) { Text("完成") }
            }, dismissButton = {
                if (job.error != null) TextButton(onClick = ::close) { Text("关闭") }
            })
        return
    }

    var attempt by remember { mutableIntStateOf(0) }
    var inventory by remember(attempt) { mutableStateOf<LocalMediaInventory?>(null) }
    var inventoryError by remember(attempt) { mutableStateOf<String?>(null) }
    LaunchedEffect(gateway, ep, path, attempt) {
        val reply = gateway.httpText(ep.port, "$path/local-media")
        val local = if (reply.ok) EngineData.mangaLocalMedia(reply.body) else null
        if (local != null && local.source == source && local.comicId == comicId) {
            inventory = local
        } else {
            inventoryError = if (reply.ok) "本地章节清单无效" else
                EngineData.httpErrorMessage(reply.body, fallback = "HTTP ${reply.code}")
        }
    }
    val complete = remember(inventory) { inventory?.media.orEmpty().filterNot { it.partial } }
    val nameCounts = remember(complete) { complete.groupingBy { it.name }.eachCount() }
    val selected = complete.firstOrNull { it.id == chapterId }
    val imported = source == "local_cbz"
    val canExport = if (chapterId == null) imported || complete.isNotEmpty() else selected != null
    val w = width.toIntOrNull()
    val h = height.toIntOrNull()
    AlertDialog(onDismissRequest = ::close,
        title = { Text("墨水屏导出") },
        text = {
            LazyColumn(Modifier.testTag("eink_options"), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                item {
                    val preset = if (custom) null else einkPresets.firstOrNull { it.width == w && it.height == h }
                    EinkChoices("设备分辨率（像素）", einkPresets + listOf(null), preset,
                        label = { it?.label ?: "自定义" }) { choice ->
                        custom = choice == null
                        if (choice != null) {
                            width = choice.width.toString()
                            height = choice.height.toString()
                        }
                    }
                }
                if (custom) item {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        EinkDimension("宽", width, { width = it }, Modifier.weight(1f))
                        EinkDimension("高", height, { height = it }, Modifier.weight(1f))
                    }
                    if (w !in einkPixels || h !in einkPixels) {
                        Text("宽和高均须为 320 至 4096 的整数", color = MaterialTheme.colorScheme.error)
                    }
                }
                item { EinkChoices("色阶", einkPalettes.keys, palette, einkPalettes::getValue) { palette = it } }
                item { EinkChoices("文件格式", EinkFormat.entries, format, { it.name }) { format = it } }
                item { EinkChoices("阅读方向", einkDirections.keys, direction, einkDirections::getValue) { direction = it } }
                item {
                    Text("导出范围", style = MaterialTheme.typography.titleSmall)
                    MangaExportScopeOption(if (imported) "整册（已导入的原书）" else "整册（所有完整下载的章节）",
                        chapterId == null) { chapterId = null }
                }
                items(complete, key = { it.id }) { row ->
                    val label = if (nameCounts[row.name] == 1) row.name else "${row.name}（${row.id}）"
                    MangaExportScopeOption(label, chapterId == row.id) { chapterId = row.id }
                }
                item {
                    when {
                        inventoryError != null -> {
                            Text("读取本地章节失败 · $inventoryError")
                            TextButton(onClick = { attempt++ }) { Text("重新读取") }
                        }
                        inventory == null -> Text("正在读取本地章节…")
                        complete.isEmpty() -> Text("暂无完整下载的章节")
                    }
                }
            }
        }, confirmButton = {
            Column(horizontalAlignment = Alignment.End) {
                pickerMessage?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                TextButton(enabled = w in einkPixels && h in einkPixels && canExport && pendingPath == null,
                    onClick = {
                        val options = EinkExportOptions(w!!, h!!, palette, format, direction)
                        val base = listOfNotNull(title.ifBlank { comicId }, selected?.name).joinToString("-")
                        val name = Export.safeFileName(base, "漫画") + "-墨水屏.${format.extension}"
                        pendingPath = path + options.suffix(chapterId)
                        pickerMessage = null
                        try {
                            create.launch(name)
                        } catch (failure: RuntimeException) {
                            pendingPath = null
                            pickerMessage = "无法打开保存位置 · ${failure.localizedMessage.orEmpty()}"
                        }
                    }) { Text("选择保存位置") }
            }
        }, dismissButton = { TextButton(onClick = ::close) { Text("取消") } })
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun <T> EinkChoices(title: String, choices: Collection<T>, selected: T, label: (T) -> String,
                            choose: (T) -> Unit) {
    Text(title, style = MaterialTheme.typography.titleSmall)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        choices.forEach { value ->
            FilterChip(selected = selected == value, onClick = { choose(value) }, label = { Text(label(value)) })
        }
    }
}

@Composable
private fun EinkDimension(label: String, value: String, change: (String) -> Unit, modifier: Modifier) {
    OutlinedTextField(value, change, modifier.testTag("eink_$label"), label = { Text(label) },
        singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        isError = value.toIntOrNull() !in einkPixels)
}
