package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

internal class AnthologySave : ViewModel() {
    var writing by mutableStateOf(false)
        private set
    var notice by mutableStateOf("")

    fun write(ctx: Context, ep: EngineEndpoint, path: String, uri: Uri) {
        writing = true
        viewModelScope.launch {
            try {
                val result = Export.streamToUri(ctx, ep.port, ep.token, path, uri)
                notice = "合订本已保存（" + Export.human(result.bytes) + "）"
            } catch (ex: CancellationException) {
                throw ex
            } catch (ex: Exception) {
                notice = ex.message ?: "写入失败，请重试"
            } finally {
                writing = false
            }
        }
    }
}

@Composable
internal fun NovelAnthologyDialog(ep: EngineEndpoint, novels: List<NovelItem>, dismiss: () -> Unit) {
    val ctx = LocalContext.current.applicationContext
    val model: AnthologySave = viewModel()
    var title by rememberSaveable { mutableStateOf("小说合订本") }
    var selected by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var pending by rememberSaveable { mutableStateOf<String?>(null) }
    val editable = !model.writing && pending == null
    val byKey = remember(novels) { novels.associateBy { it.key } }
    val duplicateNames = remember(novels) { novels.groupingBy { it.name }.eachCount().filterValues { it > 1 }.keys }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/epub+zip")) { uri ->
        val path = pending
        pending = null
        if (uri != null && path != null) model.write(ctx, ep, path, uri)
        else model.notice = "已取消保存"
    }
    fun close() { if (editable) { model.notice = ""; dismiss() } }
    AlertDialog(onDismissRequest = ::close, title = { Text("合订 EPUB") }, text = {
        LazyColumn(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            item {
                Text("选择至少两本本地小说。导入的 EPUB 保留原书目录和脚注，其他小说收录已下载的章节。")
                OutlinedTextField(value = title, onValueChange = { title = it }, enabled = editable,
                    label = { Text("合订本名称") }, singleLine = true)
            }
            item { Text("合订顺序", style = MaterialTheme.typography.titleSmall) }
            items(selected, key = { "order:" + it }) { key ->
                val i = selected.indexOf(key)
                val name = byKey[key]?.name ?: "已移除的作品"
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    val label = if (name in duplicateNames) "$name · 版本 ${key.takeLast(8)}" else name
                    Text("${i + 1}. $label", Modifier.weight(1f))
                    for ((delta, caption) in listOf(-1 to "上移", 1 to "下移")) {
                        TextButton(onClick = {
                            selected = ArrayList(selected).apply { removeAt(i); add(i + delta, key) }
                        }, enabled = editable && i + delta in selected.indices,
                            modifier = Modifier.semantics { contentDescription = caption + label }) { Text(caption) }
                    }
                }
            }
            item { Text("选择小说", style = MaterialTheme.typography.titleSmall) }
            items(novels, key = { "book:" + it.key }) { book ->
                Row(Modifier.fillMaxWidth().toggleable(value = book.key in selected, role = Role.Checkbox,
                    enabled = editable, onValueChange = { checked ->
                        selected = ArrayList(selected).apply { if (checked) add(book.key) else remove(book.key) }
                    }).heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = book.key in selected, onCheckedChange = null)
                    Column(Modifier.padding(start = 8.dp)) {
                        Text(book.name)
                        val version = if (book.name in duplicateNames) "版本 ${book.key.takeLast(8)}" else ""
                        Text(listOf(book.author, version, "${book.done}/${book.total} 章").filter { it.isNotBlank() }.joinToString(" · "),
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
            if (novels.size < 2) item { Text("书架至少需要两本已有本地章节的小说。") }
        }
    }, confirmButton = {
        Column {
            if (model.notice.isNotBlank()) Text(model.notice)
            TextButton(enabled = editable && selected.size >= 2 && selected.all { it in byKey } && title.trim().length in 1..100,
                onClick = {
                    val query = Uri.Builder().appendQueryParameter("title", title.trim()).apply {
                        selected.forEach { appendQueryParameter("book", it) }
                    }.build().encodedQuery
                    pending = "/api/novel-anthology.epub?$query"
                    model.notice = ""
                    try { picker.launch(Export.safeFileName(title.trim(), "小说合订本") + ".epub") }
                    catch (_: android.content.ActivityNotFoundException) { pending = null; model.notice = "无法打开文件选择器" }
                }) { Text(if (model.writing) "正在保存…" else "保存 EPUB") }
        }
    }, dismissButton = { TextButton(enabled = editable, onClick = ::close) { Text("关闭") } })
}
