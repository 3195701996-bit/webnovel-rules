package com.webnovel.mobile

import android.content.Context
import android.content.Intent
import androidx.activity.compose.BackHandler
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
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import java.util.UUID

// Picker payloads survive rotation in memory. They are never written to saved-instance state.
internal class BuddyFileSession : ViewModel() {
    var visit = ""
    var incoming: Pair<BuddyAttachment, BuddyCounts>? by mutableStateOf(null)
    var outgoing: String? = null
    fun reset(id: String) { visit = id; incoming = null; outgoing = null }
}

@Composable
internal fun BuddyNotesDialog(gateway: EngineGateway, ep: EngineEndpoint, book: String,
                              initialUrl: String?, catalog: List<ChapterItem>, close: () -> Unit) {
    val ctx = LocalContext.current
    val api = remember(gateway, ep, book) { BuddyNotesApi(gateway, ep.port, book) }
    val files: BuddyFileSession = viewModel()
    val visit = rememberSaveable(book) { UUID.randomUUID().toString() }
    var filter by rememberSaveable(book) { mutableStateOf(initialUrl) }
    var number by rememberSaveable(book) { mutableIntStateOf(1) }
    var mode by rememberSaveable(book) { mutableStateOf("notes") }
    var query by remember { mutableStateOf("") }
    var page by remember(book) { mutableStateOf<BuddyPage?>(null) }
    var selected by remember(book) { mutableStateOf(emptySet<String>()) }
    var position by remember { mutableStateOf<BuddyPosition?>(null) }
    var draft by remember { mutableStateOf("") }
    var deleting by remember { mutableStateOf<BuddyMessage?>(null) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope { Dispatchers.Main.immediate }
    val operations = remember { Mutex() }
    suspend fun refresh() {
        page = null
        // Only actual reader viewports already captured on this device are sent.
        val syncFailed = withContext(Dispatchers.IO) {
            try {
                val store = NovelRecapStore(ctx, book)
                val edition = store.edition()
                if (store.count(edition) > 0) store.flush(edition, gateway, ep.port)
                false
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { true }
        }
        val fresh = api.list(filter, number)
        if (syncFailed) message = "部分已读位置尚未同步，可刷新重试。"
        selected = selected.intersect(fresh.notes.filter { it.own }.map { it.id }.toSet())
        if (position !in fresh.positions) position = null
        page = fresh
    }
    suspend fun perform(action: suspend () -> Unit) {
        operations.withLock {
            busy = true
            message = ""
            try { action() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.localizedMessage ?: "操作失败，请重试。" }
            finally { busy = false }
        }
    }
    fun run(action: suspend () -> Unit) { scope.launch { perform(action) } }
    LaunchedEffect(api, visit) {
        if (files.visit != visit) files.reset(visit)
        withContext(Dispatchers.Main.immediate) { perform { refresh() } }
    }
    fun leave() { files.reset(""); close() }
    fun goBack() {
        when (mode) {
            "notes" -> leave()
            "chapters", "compose" -> mode = "write"
            else -> mode = "notes"
        }
    }
    fun chooseChapter(url: String?) {
        run { filter = url; number = 1; position = null; mode = "write"; refresh() }
    }
    val openLocal = remember { object : ActivityResultContracts.OpenDocument() {
        override fun createIntent(context: Context, input: Array<String>): Intent =
            super.createIntent(context, input).putExtra(Intent.EXTRA_LOCAL_ONLY, true)
    } }
    val createLocal = remember { object : ActivityResultContracts.CreateDocument("application/json") {
        override fun createIntent(context: Context, input: String): Intent =
            super.createIntent(context, input).putExtra(Intent.EXTRA_LOCAL_ONLY, true)
    } }
    val open = rememberLauncherForActivityResult(openLocal) { uri ->
        if (uri != null && files.visit == visit) run {
            files.incoming = null
            val file = BuddyAttachment(readBuddyFile(ctx.contentResolver, uri))
            val counts = api.receive(file, false)
            files.incoming = file to counts
        }
    }
    val save = rememberLauncherForActivityResult(createLocal) { uri ->
        if (files.visit == visit) {
            val raw = files.outgoing
            files.outgoing = null
            if (uri != null && raw != null) run {
                saveBuddyFile(ctx.contentResolver, uri, raw)
                message = "已保存共读文件。"
            } else if (uri != null) message = "请重新选择留言并导出。"
        }
    }
    val preview = files.incoming?.takeIf { files.visit == visit }
    Dialog(onDismissRequest = { if (!busy) goBack() }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(modifier = Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize().padding(horizontal = 16.dp, vertical = 8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { goBack() }, enabled = !busy) { Text("返回") }
                    Text("离线共读", style = MaterialTheme.typography.titleLarge)
                }
                page?.let { Text(it.title, style = MaterialTheme.typography.bodyMedium) }
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (message.isNotBlank()) Text(message, Modifier.testTag("buddy_status"))
                val data = page
                LazyColumn(modifier = Modifier.fillMaxSize().testTag("buddy_list"),
                    verticalArrangement = Arrangement.spacedBy(6.dp), contentPadding = PaddingValues(bottom = 24.dp)) {
                    if (data == null) {
                        item { TextButton(enabled = !busy, onClick = { run { refresh() } }) { Text("重新载入") } }
                    } else if (mode == "notes") {
                        item { Text("待解锁留言 ${data.locked} 条", Modifier.testTag("buddy_locked")) }
                        item {
                            Row {
                                Button(onClick = { mode = "write" }, enabled = !busy) { Text("写留言") }
                                TextButton(onClick = { open.launch(arrayOf("application/json", "text/plain", "application/octet-stream")) },
                                    enabled = !busy) { Text("接收共读文件") }
                                TextButton(onClick = { run { refresh() } }, enabled = !busy) { Text("刷新") }
                            }
                        }
                        item {
                            OutlinedButton(enabled = !busy && selected.isNotEmpty(), onClick = { run {
                                files.outgoing = api.export(data.edition, selected)
                                save.launch("离线共读.json")
                            } }) { Text("保存所选留言（${selected.size}）") }
                        }
                        if (data.notes.isEmpty()) item { Text("暂无可显示的留言。") }
                        items(data.notes, key = { it.id }) { note ->
                            Column(Modifier.fillMaxWidth()) {
                                Text("${if (note.own) "我" else "收到"} · ${note.chapter} · 第 ${note.paragraph + 1} 段")
                                Text(note.text)
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    if (note.own) {
                                        Row(Modifier.toggleable(note.id in selected, enabled = !busy, role = Role.Checkbox) {
                                            if (it && selected.size >= 128) message = "一次最多保存 128 条本人留言。"
                                            else selected = if (it) selected + note.id else selected - note.id
                                        }.padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
                                            Checkbox(checked = note.id in selected, onCheckedChange = null); Text("选入文件")
                                        }
                                    }
                                    TextButton(onClick = { message = ""; deleting = note }, enabled = !busy) { Text("删除") }
                                }
                                HorizontalDivider()
                            }
                        }
                    } else if (mode == "chapters") {
                        item {
                            TextButton(onClick = { chooseChapter(null) }, enabled = !busy) { Text("近期已读位置") }
                            initialUrl?.let { TextButton(onClick = { chooseChapter(it) }, enabled = !busy) { Text("阅读器当前章节") } }
                            if (catalog.isNotEmpty()) OutlinedTextField(query, { query = it }, label = { Text("查找本书章节") })
                        }
                        items(catalog.filter { it.url.isNotBlank() && it.label.contains(query, ignoreCase = true) }) { ch ->
                            TextButton(onClick = { chooseChapter(ch.url) }, enabled = !busy) { Text("${ch.index} · ${ch.label}") }
                        }
                    } else {
                        item {
                            TextButton(onClick = { query = ""; mode = "chapters" }, enabled = !busy) { Text("选择章节或近期位置") }
                            if (number > 1 || data.more) Row(verticalAlignment = Alignment.CenterVertically) {
                                TextButton(enabled = !busy && number > 1, onClick = { run { number--; refresh() } }) { Text("上一页位置") }
                                Text("第 ${number} 页")
                                TextButton(enabled = !busy && data.more, onClick = { run { number++; refresh() } }) { Text("下一页位置") }
                            }
                            if (data.positions.isEmpty()) Text("当前没有已核对的阅读位置。读过正文后再来留言。")
                            else Text("选择留言对应的已读原文")
                        }
                        items(data.positions) { p ->
                            TextButton(modifier = Modifier.fillMaxWidth(), enabled = !busy, onClick = {
                                position = p; mode = "compose"
                            }) { Text("${p.chapter} · 第 ${p.paragraph + 1} 段　${p.label}") }
                        }
                    }
                }
            }
        }
        BackHandler(enabled = mode != "notes" && !busy) { goBack() }
        if (mode == "compose" && position != null && page != null) {
            AlertDialog(onDismissRequest = { if (!busy) mode = "write" }, title = { Text("在此处留言") },
                text = { Column {
                    Text(position!!.label, maxLines = 3)
                    OutlinedTextField(draft, { draft = it }, label = { Text("留言内容") }, enabled = !busy)
                    if (message.isNotBlank()) Text(message)
                } }, confirmButton = {
                    TextButton(enabled = !busy && draft.isNotBlank(), onClick = { run {
                        api.add(requireNotNull(page).edition, requireNotNull(position), draft.trim())
                        draft = ""; mode = "notes"; refresh(); message = "留言已保存。"
                    } }) { Text("保存留言") }
                }, dismissButton = { TextButton(enabled = !busy, onClick = { mode = "write" }) { Text("返回选择位置") } })
        }
        if (preview != null) AlertDialog(onDismissRequest = { if (!busy) files.incoming = null },
            title = { Text("确认接收共读文件") }, text = { Column {
                val n = preview.second
                Text("新增 ${n.added} 条，已有 ${n.existing} 条")
                Text("可见 ${n.visible} 条，待解锁 ${n.locked} 条")
                if (message.isNotBlank()) Text(message)
            } }, confirmButton = { TextButton(enabled = !busy, onClick = { run {
                api.receive(preview.first, true)
                files.incoming = null; refresh(); message = "已接收共读文件。"
            } }) { Text("确认接收") } }, dismissButton = {
                TextButton(enabled = !busy, onClick = { files.incoming = null }) { Text("取消") }
            })
        deleting?.let { note -> AlertDialog(onDismissRequest = { if (!busy) deleting = null }, title = { Text("删除这条留言？") },
            text = { if (message.isNotBlank()) Text(message) },
            confirmButton = { TextButton(enabled = !busy, onClick = { run {
                api.delete(requireNotNull(page).edition, note.id); deleting = null; refresh(); message = "留言已删除。"
            } }) { Text("确认删除") } }, dismissButton = { TextButton(enabled = !busy, onClick = { deleting = null }) { Text("取消") } }) }
    }
}
