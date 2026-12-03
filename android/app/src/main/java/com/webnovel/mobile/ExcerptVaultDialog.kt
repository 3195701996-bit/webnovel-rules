package com.webnovel.mobile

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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/** Persisted subscriptions remain reachable even when a source book has been removed. */
@Composable
internal fun VaultHistoryDialog(gateway: EngineGateway, ep: EngineEndpoint, close: () -> Unit) {
    val context = LocalContext.current
    var selected by rememberSaveable { mutableStateOf<String?>(null) }
    var keys by remember { mutableStateOf<List<String>?>(null) }
    var names by remember { mutableStateOf(emptyMap<String, String>()) }
    var problem by remember { mutableStateOf("") }
    var attempt by remember { mutableIntStateOf(0) }
    LaunchedEffect(selected, attempt) {
        if (selected == null) {
            problem = ""
            try {
                keys = ExcerptVault.books(context)
                val books = gateway.httpText(ep.port, "/api/books").parsed().getJSONArray("books")
                names = (0 until books.length()).associate { books.getJSONObject(it).run { getString("key") to getString("name") } }
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { problem = e.localizedMessage ?: "投递记录读取失败。" }
        }
    }
    selected?.let { key ->
        ExcerptVaultDialog(remember(key, gateway, ep) { AnnotationApi(gateway, ep.port, key) }) { selected = null }
        return
    }
    AlertDialog(onDismissRequest = close, title = { Text("当前 vault 的投递记录") }, text = {
        LazyColumn {
            if (problem.isNotEmpty()) item { Text(problem); TextButton(onClick = { attempt++ }) { Text("重试") } }
            if (keys?.isEmpty() == true) item { Text("尚无投递记录。可从小说的本书笔记选择摘录。") }
            items(keys.orEmpty(), key = { it }) { key ->
                TextButton(onClick = { selected = key }, modifier = Modifier.testTag("vault_history_" + key)) {
                    Column { Text(names[key] ?: "已记录的版本"); Text(key, style = MaterialTheme.typography.labelSmall) }
                }
            }
        }
    }, confirmButton = { TextButton(onClick = close) { Text("返回") } })
}

@Composable
internal fun ExcerptVaultDialog(api: AnnotationApi, close: () -> Unit) {
    val c = LocalContext.current
    val scope = rememberCoroutineScope()
    var tree by remember { mutableStateOf(ExcerptVault.tree(c)) }
    var sources by remember { mutableStateOf(emptyList<BookAnnotation>()) }
    var records by remember { mutableStateOf(emptyMap<String, VaultStatus>()) }
    var busy by remember { mutableStateOf(true) }
    var message by remember { mutableStateOf("") }
    var review by remember { mutableStateOf<VaultReview?>(null) }
    var confirm by rememberSaveable { mutableStateOf<String?>(null) }
    suspend fun refresh() {
        tree = ExcerptVault.tree(c)
        records = ExcerptVault.statuses(c, api.key).associateBy { it.id }
        sources = api.list()
    }
    fun run(work: suspend () -> Unit) {
        if (busy) return
        busy = true
        message = ""
        scope.launch {
            try { work(); refresh() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.localizedMessage ?: "投递失败，请重试。" }
            finally { busy = false }
        }
    }
    LaunchedEffect(api) {
        try { refresh() } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.localizedMessage ?: "无法读取投递状态。" }
        finally { busy = false }
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) run { ExcerptVault.select(c, uri); api.syncVault(c) }
    }
    val notes = sources.associateBy { it.id }
    val ids = (notes.keys + records.keys).toList()
    Dialog(onDismissRequest = {
        if (review == null) close() else if (!busy) review = null
    }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        val snapshot = review
        if (snapshot != null) {
            VaultMergeReview(snapshot, busy, message, close = { review = null }) { fields -> run {
                ExcerptVault.accept(c, api, snapshot, fields)
                api.syncVault(c)
                review = null
            } }
            return@Dialog
        }
        Surface(Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Obsidian 投递", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
                    TextButton(onClick = close) { Text("返回笔记") }
                }
                LazyColumn(Modifier.fillMaxSize().testTag("vault_list")) {
                    item {
                        Text(if (tree.isEmpty()) "选择个人 vault，再启用要持续投递的本书摘录。"
                            else "当前目录 · " + DocumentsContract.getTreeDocumentId(Uri.parse(tree)))
                        Row {
                            TextButton(enabled = !busy, modifier = Modifier.testTag("vault_choose"),
                                onClick = { picker.launch(tree.takeIf(String::isNotEmpty)?.let(Uri::parse)) }) {
                                Text(if (tree.isEmpty()) "选择目录" else "重新选择目录")
                            }
                            TextButton(enabled = !busy, onClick = { run { api.syncVault(c) } }, modifier = Modifier.testTag("vault_retry")) {
                                Text("重新检查")
                            }
                        }
                        if (message.isNotEmpty()) Text(message, color = MaterialTheme.colorScheme.error)
                        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                        else if (ids.isEmpty()) Text("本书还没有摘录。")
                    }
                    items(ids, key = { it }) { id ->
                        val mark = notes[id]
                        val status = records[id]
                        val label = mark?.let { it.title + " · " + it.range.quote.take(90) } ?: status?.label.orEmpty()
                        var include by rememberSaveable(tree, id, status?.notes) { mutableStateOf(status?.notes == true) }
                        Column(Modifier.fillMaxWidth().padding(vertical = 6.dp)) {
                            Text(label)
                            if (status != null) Text(status.message, style = MaterialTheme.typography.bodySmall)
                            if (status != null && status.filename.isNotEmpty()) Text("另存文件 · " + status.filename)
                            if (mark != null) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Checkbox(include, { include = it }, enabled = !busy, modifier = Modifier.testTag("vault_notes_$id"))
                                    Text("包含个人想法")
                                }
                                if (status?.enabled != true || status.notes != include) {
                                    TextButton(enabled = tree.isNotEmpty() && !busy, modifier = Modifier.testTag("vault_start_$id"),
                                        onClick = { run {
                                            ExcerptVault.configure(c, api.key, id, label, true, include)
                                            api.syncVault(c)
                                        } }) { Text(if (status?.enabled == true) "保存投递选项" else "开始持续投递") }
                                }
                            }
                            if (status?.enabled == true && mark != null) TextButton(enabled = !busy && status.notes == include, onClick = {
                                run { review = ExcerptVault.review(c, api, id) }
                            }, modifier = Modifier.testTag("vault_review_$id")) { Text("三方对照") }
                            if (status?.enabled == true) TextButton(enabled = !busy, onClick = { run {
                                ExcerptVault.configure(c, api.key, id, label, false, status.notes)
                            } }, modifier = Modifier.testTag("vault_stop_$id")) { Text("停止投递并保留文件") }
                            if (status?.delivered == true) TextButton(enabled = !busy, onClick = { confirm = id },
                                modifier = Modifier.testTag("vault_remove_$id")) { Text("移除已投递内容") }
                        }
                        HorizontalDivider()
                    }
                }
            }
        }
    }
    confirm?.let { id ->
        AlertDialog(onDismissRequest = { confirm = null }, title = { Text("移除这条摘录的投递块？") },
            text = { Text("结束持续投递。Markdown 文件、块外手写内容及原书笔记均保留。") },
            confirmButton = { TextButton(onClick = { confirm = null; run { ExcerptVault.remove(c, api, id) } }) { Text("确认移除投递块") } },
            dismissButton = { TextButton(onClick = { confirm = null }) { Text("取消") } })
    }
}
