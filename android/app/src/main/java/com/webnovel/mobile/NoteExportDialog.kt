package com.webnovel.mobile

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.view.ViewTreeObserver
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID

/** Keep the selection and validated snapshot in memory while the system picker owns the screen. */
private class NoteExportSession : ViewModel() {
    private var visit: String? = null
    private var job: Job? = null
    var rows by mutableStateOf<List<BookAnnotation>>(emptyList())
    var selected by mutableStateOf<Map<String, String>>(emptyMap())
    var includeNotes by mutableStateOf(false)
    var preview by mutableStateOf<NoteArtifact?>(null)
    var busy by mutableStateOf(false)
    var needsRefresh by mutableStateOf(false)
    var message by mutableStateOf("")
    private var pendingSave: NoteArtifact? = null
    var chooseFile by mutableStateOf(false)
    var share by mutableStateOf<Intent?>(null)

    fun open(id: String, api: AnnotationApi, chapterUrl: String?) {
        if (visit == id) return
        close()
        visit = id
        refresh(api, chapterUrl)
    }

    fun close() {
        visit = null
        job?.cancel()
        busy = false
        rows = emptyList()
        selected = emptyMap()
        includeNotes = false
        preview = null
        pendingSave = null
        share = null
        chooseFile = false
        needsRefresh = false
        message = ""
    }

    private fun run(block: suspend () -> Unit) {
        if (busy) return
        val owner = visit
        busy = true
        message = ""
        job = viewModelScope.launch {
            try { block() }
            catch (e: CancellationException) { throw e }
            catch (e: NoteExportConflict) {
                preview = null
                needsRefresh = true
                message = e.message.orEmpty()
            }
            catch (e: Exception) { message = e.localizedMessage ?: "导出失败，请重试。" }
            finally { if (owner == visit) busy = false }
        }
    }

    fun refresh(api: AnnotationApi, chapterUrl: String?) = run {
        needsRefresh = true
        rows = api.list(chapterUrl)
        needsRefresh = false
    }

    fun prepare(api: AnnotationApi, format: NoteFormat) = run {
        preview = NoteArtifact(api.export(selected, includeNotes), format)
    }

    private suspend fun verify(api: AnnotationApi, file: NoteArtifact) {
        if (api.export(selected, includeNotes) != file.payload) throw NoteExportConflict()
    }

    fun output(context: Context, api: AnnotationApi, file: NoteArtifact, sharing: Boolean) = run {
        verify(api, file)
        if (sharing) share = withContext(Dispatchers.IO) { file.chooser(context) }
        else {
            // CreateDocument may create the file as soon as the user confirms. Finish revision
            // checks first, then give the picker this exact, complete export snapshot.
            pendingSave = file
            chooseFile = true
        }
    }

    fun picked(context: Context, uri: Uri?) {
        val file = pendingSave
        pendingSave = null
        if (uri == null) { message = "已取消保存"; return }
        if (file == null) { message = "请重新预览后保存。"; return }
        run {
            withContext(Dispatchers.IO) { file.save(context, uri) }
            message = if (file.count == 1) "已保存文件" else "已保存 ${file.count} 张 PNG"
        }
    }
}

/** Floating dialogs can start below the status bar even when measured to the full display height. */
@Composable
private fun exportWindowHeight(): androidx.compose.ui.unit.Dp {
    val decor = LocalView.current.rootView
    var height by remember(decor) { mutableIntStateOf(0) }
    DisposableEffect(decor) {
        val update = ViewTreeObserver.OnGlobalLayoutListener {
            val bars = ViewCompat.getRootWindowInsets(decor)?.getInsetsIgnoringVisibility(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            height = decor.height - (bars?.top ?: 0) - (bars?.bottom ?: 0)
        }
        decor.viewTreeObserver.addOnGlobalLayoutListener(update)
        update.onGlobalLayout()
        onDispose { decor.viewTreeObserver.removeOnGlobalLayoutListener(update) }
    }
    return if (height > 0) with(LocalDensity.current) { height.toDp() } else LocalConfiguration.current.screenHeightDp.dp
}

@Composable
internal fun NoteExportDialog(api: AnnotationApi, chapterUrl: String? = null, onClose: () -> Unit) {
    val context = LocalContext.current
    val app = context.applicationContext
    val model = viewModel { NoteExportSession() }
    val visit = rememberSaveable { UUID.randomUUID().toString() }
    LaunchedEffect(visit) { model.open(visit, api, chapterUrl) }
    var exchange by rememberSaveable { mutableStateOf(false) }
    if (exchange) {
        ReadestExchangeDialog(api) { exchange = false; model.refresh(api, chapterUrl) }
        return
    }
    val preview = model.preview
    val listState = rememberLazyListState()
    var page by rememberSaveable { mutableIntStateOf(0) }
    val pick = { uri: Uri? -> model.picked(app, uri) }
    val markdown = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/markdown"), pick)
    val image = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("image/png"), pick)
    val directory = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree(), pick)
    LaunchedEffect(model.chooseFile) {
        if (!model.chooseFile || preview == null) return@LaunchedEffect
        model.chooseFile = false
        try {
            when {
                preview.count > 1 -> directory.launch(null)
                preview.format == NoteFormat.PNG -> image.launch(preview.name(0))
                else -> markdown.launch(preview.name(0))
            }
        } catch (e: Exception) { model.message = "无法打开系统文件选择器。" }
    }
    LaunchedEffect(model.share) {
        val intent = model.share ?: return@LaunchedEffect
        model.share = null
        try { context.startActivity(intent) } catch (e: Exception) { model.message = "无法打开系统分享面板。" }
    }

    fun back() {
        if (model.busy) return
        if (preview != null) { model.preview = null; model.message = ""; page = 0 }
        else { model.close(); onClose() }
    }
    val current = remember(model.rows) { model.rows.associateBy { it.id } }
    val missing = model.selected.keys - current.keys
    val stale = model.selected.any { (id, revision) -> current[id]?.revision != revision }
    val enabled = !model.busy && !model.needsRefresh && !stale && model.selected.isNotEmpty()
    val height = exportWindowHeight()
    Dialog(onDismissRequest = ::back, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxWidth().height(height)) {
            Column(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal)).padding(horizontal = 16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = ::back, enabled = !model.busy) { Text("返回") }
                    Text(if (preview == null) "导出阅读笔记" else "${preview.format.name} 预览",
                        style = MaterialTheme.typography.titleLarge)
                }
                if (model.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (model.message.isNotBlank()) Text(model.message,
                    Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                if (preview == null) {
                    if (model.needsRefresh && !model.busy) TextButton(onClick = { model.refresh(api, chapterUrl) }) { Text("刷新笔记列表") }
                    LazyColumn(Modifier.weight(1f).testTag("note_export_choices"), state = listState) {
                        if (api.epubExchange) item {
                            TextButton(onClick = { exchange = true }) { Text("Readest 批注交换") }
                        }
                        item {
                            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                .toggleable(model.includeNotes, enabled = !model.busy, role = Role.Checkbox,
                                    onValueChange = { model.includeNotes = it }),
                                verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(model.includeNotes, onCheckedChange = null)
                                Text("包含个人想法", Modifier.padding(start = 8.dp))
                            }
                        }
                        if (model.rows.isEmpty() && !model.busy && !model.needsRefresh) item { Text("本书还没有笔记") }
                        items(missing.toList(), key = { "missing:$it" }) { id ->
                            Text("所选笔记已移除")
                            TextButton(onClick = { model.selected -= id }) { Text("从选择中移除") }
                        }
                        items(model.rows, key = { it.id }) { row ->
                            val checked = row.id in model.selected
                            val changed = checked && model.selected[row.id] != row.revision
                            HorizontalDivider()
                            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("note_export_${row.id}")
                                .toggleable(checked, enabled = !model.busy, role = Role.Checkbox) {
                                    model.selected = if (it) model.selected + (row.id to row.revision) else model.selected - row.id
                                }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(checked, onCheckedChange = null)
                                Column(Modifier.padding(start = 8.dp)) {
                                    Text("${row.title} · ${row.color.label}", style = MaterialTheme.typography.labelLarge)
                                    Text(row.range.quote, maxLines = if (changed) Int.MAX_VALUE else 3, overflow = TextOverflow.Ellipsis)
                                    if (model.includeNotes && row.note.isNotEmpty()) Text(row.note)
                                }
                            }
                            if (changed) TextButton(onClick = { model.selected += row.id to row.revision }) { Text("采用此修订") }
                        }
                    }
                    Text("已选 ${model.selected.size} 条 · 单条可生成 PNG", style = MaterialTheme.typography.bodySmall)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(enabled = enabled, onClick = { page = 0; model.prepare(api, NoteFormat.Markdown) }) { Text("预览 Markdown") }
                        OutlinedButton(enabled = enabled && model.selected.size == 1, onClick = {
                            page = 0; model.prepare(api, NoteFormat.PNG)
                        }) { Text("预览 PNG") }
                    }
                } else {
                    val card = preview.card
                    LazyColumn(Modifier.weight(1f).testTag("note_export_preview")) {
                        if (card == null) {
                            val lines = preview.payload.markdown.lines()
                            items(lines.size) { Text(lines[it]) }
                        } else {
                            val index = page.coerceIn(0, card.pages - 1)
                            item {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    TextButton(enabled = index > 0, onClick = { page-- }) { Text("上一张") }
                                    Text("第 ${index + 1}/${card.pages} 张")
                                    TextButton(enabled = index < card.pages - 1, onClick = { page++ }) { Text("下一张") }
                                }
                                val bitmap = remember(card, index) { card.render(index, .5f).asImageBitmap() }
                                Image(bitmap, "摘录图卡，第 ${index + 1} 张。${card.pageText(index)}", Modifier.fillMaxWidth()
                                    .aspectRatio(NoteCard.WIDTH.toFloat() / NoteCard.HEIGHT))
                            }
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(enabled = !model.busy, onClick = { model.output(app, api, preview, false) }) {
                            Text(if (preview.count > 1) "保存全部 ${preview.count} 张" else "保存文件")
                        }
                        OutlinedButton(enabled = !model.busy, onClick = { model.output(app, api, preview, true) }) { Text("系统分享") }
                    }
                }
            }
        }
    }
}
