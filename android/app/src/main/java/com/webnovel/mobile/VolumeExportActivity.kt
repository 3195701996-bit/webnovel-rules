package com.webnovel.mobile

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.os.Bundle
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.unit.dp

class VolumeExportActivity : ReaderLockActivity() {
    companion object {
        fun novel(ctx: Context, key: String, title: String): Intent =
            Intent(ctx, VolumeExportActivity::class.java).putExtra("key", key).putExtra("title", title)

        fun manga(ctx: Context, source: String, id: String, title: String): Intent =
            Intent(ctx, VolumeExportActivity::class.java).putExtra("source", source)
                .putExtra("id", id).putExtra("title", title)
    }

    private val session by viewModels<VolumeExportSession>()
    override fun onReaderReady(savedInstanceState: Bundle?) {
        val key = intent.getStringExtra("key")
        val source = intent.getStringExtra("source")
        val id = intent.getStringExtra("id")
        val path = when {
            !key.isNullOrBlank() -> bookPath(key, "/volume-export")
            !source.isNullOrBlank() && !id.isNullOrBlank() -> mangaPath(source, id, "/volume-export")
            else -> { finish(); return }
        }
        val title = intent.getStringExtra("title").orEmpty()
        session.initialize(path, key)
        readerContent {
            MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                Surface { VolumeExportScreen(title, session, ::finish) }
            }
        }
    }
}

@Composable
private fun VolumeChoice(label: String, selected: Boolean, enabled: Boolean, change: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp)
        .toggleable(selected, enabled = enabled, role = Role.Checkbox, onValueChange = { change() }),
        verticalAlignment = Alignment.CenterVertically) {
        Checkbox(checked = selected, onCheckedChange = null, enabled = enabled)
        Text(label, Modifier.padding(start = 12.dp))
    }
}

@Composable
private fun VolumeExportScreen(title: String, state: VolumeExportSession, close: () -> Unit) {
    val review = state.review
    val active = !state.busy && !state.picking
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/zip"), state::save)
    val back: () -> Unit = { if (active) { if (review == null) close() else state.edit() } }
    BackHandler(onBack = back)
    var expanded by rememberSaveable { mutableStateOf<String?>(null) }
    key(review != null) {
        LazyColumn(Modifier.fillMaxSize().safeDrawingPadding().testTag("volume_export_list"),
            contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            item {
                TextButton(onClick = back, enabled = active) { Text(if (review == null) "返回详情" else "更改选择") }
                Text(if (review == null) "按卷与格式导出" else "核对分卷成品",
                    Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineSmall)
                Text(title)
                if (state.message.isNotEmpty()) Text(state.message,
                    Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            }
            if (review == null) {
                if (state.volumes.isEmpty()) item {
                    TextButton(onClick = state::reload, enabled = active) { Text("重新读取目录") }
                }
                if (state.volumes.isNotEmpty()) item {
                    Text("选择卷册", Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
                }
                state.volumes.forEachIndexed { index, v ->
                    item(key = v.id) {
                        VolumeChoice("${index + 1}. ${v.label}", v.id in state.selected, active && v.missing == 0) {
                            state.toggleVolume(v.id)
                        }
                        Text("${v.chapters.size} 章" + (if (state.novel) "" else " · ${v.pages} 页") +
                            (if (v.missing == 0) "" else " · 缺 ${v.missing} 章，需补齐"))
                        TextButton(onClick = { expanded = if (expanded == v.id) null else v.id }) {
                            Text(if (expanded == v.id) "收起章节" else "查看章节")
                        }
                    }
                    if (expanded == v.id) items(v.chapters) { Text(it) }
                }
            } else {
                item {
                    Text("组合包内共 ${review.fileCount} 个文件")
                    if (state.novel) Text(listOfNotNull(
                        if (state.clean) "净化正文" else "原正文",
                        if (state.omit) "略过推广章" else "保留推广章",
                        if (state.keepMissing) "保留缺章占位" else "跳过缺章",
                        if ("epub" !in state.outputs) null else if (state.vertical) "EPUB 竖排" else "EPUB 横排"
                    ).joinToString(" · "))
                }
                items(review.rows) { Text(it) }
            }
            if (review == null && state.volumes.isNotEmpty()) {
                item { Text("选择格式", Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium) }
                for ((id, label) in state.formats) item {
                    VolumeChoice(label, id in state.outputs, active) { state.toggleFormat(id) }
                }
                if (state.novel) {
                    item { VolumeChoice("净化正文", state.clean, active) { state.clean = !state.clean } }
                    item { VolumeChoice("略过已判定的推广章", state.omit, active) { state.omit = !state.omit } }
                    item { VolumeChoice("保留缺章占位", state.keepMissing, active) { state.keepMissing = !state.keepMissing } }
                    if ("epub" in state.outputs) item {
                        VolumeChoice("EPUB 竖排", state.vertical, active) { state.vertical = !state.vertical }
                    }
                }
                item {
                    Button(onClick = { state.preview(title) },
                        enabled = active && state.selected.isNotEmpty() && state.outputs.isNotEmpty()) {
                        Text("核对分卷预览")
                    }
                }
            } else if (review != null) item {
                Button(enabled = review.ready && active, onClick = {
                    state.startPicker()
                    try { picker.launch(review.filename) }
                    catch (_: ActivityNotFoundException) { state.cancelPicker("系统文件选择器不可用。") }
                }) { Text("选择保存位置") }
            }
        }
    }
}
