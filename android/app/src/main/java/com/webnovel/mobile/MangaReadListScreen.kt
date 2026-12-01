package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/** Keep large in-progress lists through rotation without placing their catalog data in a Bundle. */
internal class MangaListDraft : ViewModel() {
    var value by mutableStateOf<MangaReadList?>(null)
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun MangaReadListScreen(gateway: EngineGateway, ep: EngineEndpoint, id: String,
                                open: (Dest) -> Unit, back: () -> Unit) {
    val api = remember(gateway, ep) { ReadListApi(gateway, ep.port) }
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var index by remember { mutableStateOf(emptyList<Pair<String, String>>()) }
    var list by remember { mutableStateOf<MangaReadList?>(null) }
    val editor: MangaListDraft = viewModel(key = "read-list:${ep.instanceId}:$id")
    var draft by editor::value
    var refresh by remember { mutableIntStateOf(0) }
    var loading by remember { mutableStateOf(true) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var creating by rememberSaveable { mutableStateOf(false) }
    var discard by remember { mutableStateOf(false) }
    var choosing by remember { mutableStateOf<Int?>(null) }
    fun act(block: suspend () -> Unit) {
        if (busy) return
        busy = true
        error = ""
        scope.launch {
            try { block() }
            catch (c: CancellationException) { throw c }
            catch (e: Exception) { error = e.message ?: "清单操作失败" }
            finally { busy = false }
        }
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) act {
            val doc = uploadDocument(context, ep, uri, "/api/read-lists/import").getJSONObject("list")
            open(ReadListPage(doc.getString("id")))
        }
    }
    LaunchedEffect(api, id, refresh) {
        loading = true
        error = ""
        try {
            if (id.isEmpty()) index = api.index() else list = api.load(id)
        } catch (c: CancellationException) { throw c }
        catch (e: Exception) { error = e.message ?: "清单读取失败" }
        finally { loading = false }
    }
    val shown = draft ?: list
    fun leave() { if (draft != null) discard = true else back() }
    BackHandler(enabled = busy || draft != null) { if (!busy) leave() }
    Column(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 12.dp)) {
        Row {
            TextButton(enabled = !busy, onClick = ::leave) { Text("← 返回") }
            Text(shown?.name ?: "阅读清单", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
        }
        if (loading || busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (error.isNotBlank()) {
            Text(error, color = MaterialTheme.colorScheme.error)
            if (draft == null) TextButton(enabled = !busy, onClick = { refresh++ }) { Text("重新加载") }
        }
        if (id.isEmpty()) {
            FlowRow {
                TextButton(enabled = !busy, onClick = { picker.launch(arrayOf("*/*")) }) { Text("导入 ComicRack 清单") }
                TextButton(enabled = !busy, onClick = { creating = true }) { Text("新建清单") }
            }
            if (!loading && error.isEmpty() && index.isEmpty()) Text("还没有阅读清单")
            LazyColumn {
                items(index, key = { it.first }) { (key, name) ->
                    TextButton(enabled = !busy, onClick = { open(ReadListPage(key)) }) { Text(name) }
                }
            }
        } else if (shown != null) {
            val editing = draft != null
            fun rows(new: List<ListEntry>) { draft = shown.copy(entries = new) }
            fun read(row: ListEntry) { row.readable?.let { open(ReadListVolume(id, row.id!!, it.target)) } }
            if (editing) {
                OutlinedTextField(shown.name, { draft = shown.copy(name = it) }, enabled = !busy,
                    label = { Text("清单名称") }, singleLine = true)
                FlowRow {
                    TextButton(enabled = !busy, onClick = { choosing = shown.entries.size }) { Text("添加卷册") }
                    TextButton(enabled = !busy && shown.name.isNotBlank(), onClick = {
                        act { list = api.save(shown); draft = null }
                    }) { Text("保存顺序与版本") }
                    TextButton(enabled = !busy, onClick = { discard = true }) { Text("放弃草稿") }
                }
            } else {
                FlowRow {
                    TextButton(onClick = { draft = shown }) { Text("编辑清单") }
                    shown.entries.firstOrNull { it.id == shown.position && it.readable != null }?.let {
                        TextButton(onClick = { read(it) }) { Text("继续上次卷册") }
                    }
                }
            }
            LazyColumn(Modifier.testTag("read_list_entries")) {
                itemsIndexed(shown.entries) { i, row ->
                    Column(Modifier.fillMaxWidth().padding(vertical = 6.dp).testTag("read_list_row_$i")) {
                        Text("${i + 1}. ${row.title}", style = MaterialTheme.typography.titleMedium)
                        Text(listOf(row.stateLabel, "上次读到".takeIf { row.id != null && row.id == shown.position })
                            .filterNotNull().joinToString(" · "))
                        row.readable?.let { Text(listOf(it.caption, it.edition).filter(String::isNotBlank).joinToString(" · ")) }
                        FlowRow {
                            if (editing) {
                                fun move(to: Int) { rows(shown.entries.toMutableList().apply { add(to, removeAt(i)) }) }
                                TextButton(enabled = !busy && i > 0, onClick = { move(i - 1) }) { Text("上移") }
                                TextButton(enabled = !busy && i < shown.entries.lastIndex, onClick = { move(i + 1) }) { Text("下移") }
                                TextButton(enabled = !busy, onClick = { choosing = i }) { Text("选择卷册") }
                                TextButton(enabled = !busy, onClick = { rows(shown.entries.filterIndexed { n, _ -> n != i }) }) { Text("移出清单") }
                            } else if (row.readable != null) {
                                TextButton(onClick = { read(row) }) { Text("阅读本册") }
                            } else {
                                TextButton(onClick = { draft = shown; choosing = i }) { Text("核对版本") }
                            }
                        }
                        HorizontalDivider()
                    }
                }
            }
        }
    }
    if (creating) {
        var name by rememberSaveable { mutableStateOf("") }
        AlertDialog(onDismissRequest = { creating = false }, title = { Text("新建清单") },
            text = { OutlinedTextField(name, { name = it }, singleLine = true, label = { Text("清单名称") }) },
            dismissButton = { TextButton(onClick = { creating = false }) { Text("取消") } },
            confirmButton = { TextButton(enabled = name.isNotBlank(), onClick = {
                creating = false
                act { open(ReadListPage(api.create(name.trim()))) }
            }) { Text("创建") } })
    }
    if (discard) AlertDialog(onDismissRequest = { discard = false }, title = { Text("放弃本次编辑？") },
        confirmButton = { TextButton(onClick = { discard = false; draft = null; refresh++ }) { Text("放弃并重新加载") } },
        dismissButton = { TextButton(onClick = { discard = false }) { Text("继续编辑") } })
    choosing?.let { i ->
        val original = draft ?: return@let
        val row = original.entries.getOrNull(i)
        ListBookPicker(api, row?.candidates.orEmpty(), close = { choosing = null }) { selected ->
            val entries = original.entries.toMutableList()
            if (row == null) entries.add(ListEntry(null, selected.caption, "ready", null, emptyList(), selected))
            else entries[i] = row.copy(selected = selected)
            draft = original.copy(entries = entries)
            choosing = null
        }
    }
}

@Composable
private fun ListBookPicker(api: ReadListApi, candidates: List<ListBook>, close: () -> Unit, select: (ListBook) -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    var offset by rememberSaveable { mutableIntStateOf(0) }
    var library by rememberSaveable { mutableStateOf(candidates.isEmpty()) }
    var refresh by remember { mutableIntStateOf(0) }
    var books by remember { mutableStateOf(emptyList<ListBook>()) }
    var total by remember { mutableIntStateOf(0) }
    var error by remember { mutableStateOf("") }
    var loading by remember { mutableStateOf(false) }
    LaunchedEffect(api, library, query, offset, refresh) {
        error = ""
        books = emptyList()
        total = 0
        if (library) {
            loading = true
            try { val page = api.books(query, offset); books = page.first; total = page.second }
            catch (c: CancellationException) { throw c }
            catch (e: Exception) { error = e.message ?: "卷册读取失败" }
            finally { loading = false }
        } else books = candidates
    }
    AlertDialog(onDismissRequest = close, title = { Text("选择实际卷册") }, text = {
        Column {
            if (library) OutlinedTextField(query, { query = it; offset = 0 }, label = { Text("搜索本机卷册") }, singleLine = true)
            else TextButton(onClick = { library = true }) { Text("搜索全部本机卷册") }
            if (loading) LinearProgressIndicator()
            if (error.isNotEmpty()) {
                Text(error)
                TextButton(onClick = { refresh++ }) { Text("重试") }
            } else if (!loading && books.isEmpty()) Text("没有匹配的本机卷册")
            LazyColumn(Modifier.weight(1f, fill = false)) {
                items(books) { book ->
                    TextButton(onClick = { select(book) }) {
                        Column {
                            Text(book.caption)
                            if (book.edition.isNotEmpty()) Text(book.edition)
                            Text("${book.target.source} · ${book.target.comic} · ${book.target.chapter}", style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
            Row {
                if (offset > 0) TextButton(onClick = { offset -= 50 }) { Text("上一页") }
                if (offset + 50 < total) TextButton(onClick = { offset += 50 }) { Text("下一页") }
            }
        }
    }, confirmButton = { TextButton(onClick = close) { Text("关闭") } })
}
