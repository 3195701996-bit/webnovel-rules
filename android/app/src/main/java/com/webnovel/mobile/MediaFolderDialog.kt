package com.webnovel.mobile

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

@Composable
internal fun MediaFolderEntry(context: Context, ep: EngineEndpoint, gateway: EngineGateway,
                             openBook: (Dest) -> Unit, refreshShelf: () -> Unit) {
    var open by rememberSaveable { mutableStateOf(false) }
    OutlinedButton(onClick = { open = true }, modifier = Modifier.testTag("media_folder_entry")) { Text("从文件夹导入") }
    if (open) {
        val store = remember { MediaFolders(context.applicationContext) }
        MediaFolderDialog(store, ep, gateway, openBook = { dest -> open = false; openBook(dest) }) { changed ->
            open = false
            if (changed) refreshShelf()
        }
    }
}

@Composable
private fun MediaFolderDialog(store: MediaFolders, ep: EngineEndpoint, gateway: EngineGateway,
                              openBook: (Dest) -> Unit, close: (Boolean) -> Unit) {
    val scope = rememberCoroutineScope { Dispatchers.Main.immediate }
    var folders by remember { mutableStateOf(store.all()) }
    var selected by rememberSaveable { mutableStateOf<String?>(null) }
    val folder = folders.find { it.tree.toString() == selected }
    var scan by remember { mutableStateOf<FolderScan?>(null) }
    var checking by remember { mutableStateOf<FolderDocument?>(null) }
    var removing by remember { mutableStateOf<MediaFolder?>(null) }
    var regrant by rememberSaveable { mutableStateOf<String?>(null) }
    var scanJob by remember { mutableStateOf<Job?>(null) }
    var busy by remember { mutableStateOf(false) }
    var changed by rememberSaveable { mutableStateOf(false) }
    var latest by remember { mutableStateOf<Dest?>(null) }
    var status by remember { mutableStateOf("") }
    val repeatedPaths = remember(scan) {
        scan?.files.orEmpty().groupingBy { it.path }.eachCount().filterValues { it > 1 }.keys
    }
    fun run(action: suspend () -> Unit): Job? {
        if (busy) return null
        busy = true
        status = ""
        return scope.launch {
            try { action() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { status = e.localizedMessage ?: "文件提供方暂时不可用，请重试。" }
            finally { busy = false }
        }
    }
    fun inspect(f: MediaFolder) {
        scanJob = run {
            selected = f.tree.toString()
            latest = null
            scan = null
            scan = store.scan(f.tree)
        }
    }
    fun back() {
        if (busy) return
        if (folder == null) close(changed)
        else { selected = null; scan = null; latest = null; status = "" }
    }
    val treeContract = remember { object : ActivityResultContracts.OpenDocumentTree() {
        override fun createIntent(context: Context, input: Uri?): Intent =
            super.createIntent(context, input).putExtra(Intent.EXTRA_LOCAL_ONLY, true)
    } }
    val picker = rememberLauncherForActivityResult(treeContract) { uri ->
        val expected = regrant
        regrant = null
        if (uri != null) run {
            require(expected == null || uri.toString() == expected) { "请选择原绑定目录以恢复授权。" }
            val added = store.bind(uri)
            folders = store.all()
            selected = added.tree.toString()
            latest = null
            scan = null
            status = "已授权，可扫描此目录。"
        }
    }
    Dialog(onDismissRequest = ::back, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize().padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(enabled = !busy, onClick = ::back) { Text("返回") }
                    Text(folder?.label ?: "导入文件夹", style = MaterialTheme.typography.titleLarge)
                }
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (status.isNotBlank()) Text(status, Modifier.testTag("media_folder_status"))
                LazyColumn(Modifier.fillMaxSize().testTag("media_folder_list"), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (folder == null) {
                        item { Button(enabled = !busy, onClick = { regrant = null; picker.launch(null) }) { Text("授权文件夹") } }
                        if (folders.isEmpty()) item { Text("选择包含 TXT、EPUB、CBZ、MP3 或 M4B 的目录，扫描后逐项核对入库。") }
                        items(folders, key = { it.tree.toString() }) { f ->
                            Column(Modifier.testTag("media_root:" + f.tree)) {
                                Text(f.label, style = MaterialTheme.typography.titleMedium)
                                Text("${f.tree.authority} · ${DocumentsContract.getTreeDocumentId(f.tree)}")
                                Row {
                                    TextButton(enabled = !busy, onClick = { selected = f.tree.toString(); status = "" }) { Text("查看目录") }
                                    TextButton(enabled = !busy, onClick = { removing = f }) { Text("移除绑定") }
                                }
                            }
                        }
                    } else {
                        item {
                            if (store.authorized(folder.tree)) {
                                Button(enabled = !busy, onClick = { inspect(folder) }) { Text("扫描文件夹") }
                            } else {
                                Text("目录授权已失效，请重新授权。")
                                Button(enabled = !busy, onClick = { regrant = selected; picker.launch(folder.tree) }) { Text("重新授权") }
                            }
                            if (busy && scanJob?.isActive == true) TextButton(onClick = {
                                scanJob?.cancel(); status = "扫描已取消。"
                            }) { Text("取消扫描") }
                            latest?.let { dest -> TextButton(enabled = !busy, onClick = { openBook(dest) }) { Text("打开刚入库的作品") } }
                            scan?.let { result ->
                                Text("待审核 ${result.files.size} 项 · 未变化 ${result.unchanged} 项")
                                if (result.unreadable.isNotEmpty()) Text("未能读取：" + result.unreadable.joinToString("、"))
                            }
                        }
                        items(scan?.files.orEmpty(), key = { it.id }) { doc ->
                            Column(Modifier.testTag("folder_file:" + doc.path)) {
                                Text(doc.path, style = MaterialTheme.typography.titleMedium)
                                if (doc.path in repeatedPaths) Text("文档标识 " + doc.id)
                                Text("${if (doc.changed) "已变更" else "新增"} · ${doc.size} 字节")
                                TextButton(enabled = !busy, onClick = { checking = doc }) { Text("审核入库") }
                                HorizontalDivider()
                            }
                        }
                    }
                }
            }
        }
        checking?.let { doc ->
            AlertDialog(onDismissRequest = { checking = null }, title = { Text("导入这份文件？") },
                text = { Text("${doc.path}\n${doc.size} 字节 · SHA-256 ${doc.digest.take(12)}") },
                confirmButton = { TextButton(onClick = {
                    checking = null
                    folder?.let { f -> run {
                        latest = store.accept(f.tree, doc, ep, gateway)
                        changed = true
                        scan = scan?.let { it.copy(files = it.files - doc, unchanged = it.unchanged + 1) }
                        status = "已入库：${doc.path}"
                    } }
                }) { Text("确认入库") } },
                dismissButton = { TextButton(onClick = { checking = null }) { Text("取消") } })
        }
        removing?.let { f ->
            AlertDialog(onDismissRequest = { removing = null }, title = { Text("移除目录绑定？") },
                text = { Text("原文件和已入库作品都会保留。") },
                confirmButton = { TextButton(onClick = {
                    removing = null
                    run { store.forget(f.tree); folders = store.all(); status = "已移除目录绑定。" }
                }) { Text("确认移除") } },
                dismissButton = { TextButton(onClick = { removing = null }) { Text("取消") } })
        }
    }
}
