@file:OptIn(ExperimentalLayoutApi::class)
package com.webnovel.mobile

import android.app.Application
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import java.net.ConnectException
import java.net.SocketTimeoutException

internal class DictionaryLibrary(app: Application) : AndroidViewModel(app) {
    val store = ReaderDictionaries(app)
    var busy by mutableStateOf(false)
        private set
    var message by mutableStateOf("")
    var refresh by mutableIntStateOf(0)
        private set

    private fun change(block: suspend () -> String) {
        if (busy) return
        busy = true
        message = ""
        viewModelScope.launch {
            try { message = block() }
            catch (e: CancellationException) { throw e }
            catch (e: ConnectException) { message = "无法连接本机引擎。启动引擎后可重试，已安装的词典仍可查阅。" }
            catch (e: SocketTimeoutException) { message = "本机引擎响应超时。请核对已安装词典后重试。" }
            catch (e: Exception) { message = e.message ?: "词典操作失败，请检查本机引擎与存储。" }
            finally { busy = false; refresh++ }
        }
    }
    fun install(ep: EngineEndpoint, uris: List<Uri>) = change { store.install(ep,uris) }
    fun delete(ep: EngineEndpoint, item: InstalledDictionary) = change {
        store.remove(ep,item.id)
        if (store.preferred == item.id) store.preferred = ""
        "已移除《${item.name}》。"
    }
}

private fun definitionParts(text: String): List<String> = buildList {
    var start = 0
    while (start < text.length) {
        var end = minOf(start + 1600,text.length)
        if (end < text.length && Character.isLowSurrogate(text[end])) end--
        if (end < text.length) {
            val newline = text.lastIndexOf('\n',end - 1)
            if (newline > start + 700) end = newline + 1
        }
        add(text.substring(start,end))
        start = end
    }
}

@Composable
internal fun ReaderDictionaryDialog(seed: DictionarySelection, ep: EngineEndpoint?, close: () -> Unit) {
    val library: DictionaryLibrary = viewModel()
    var reviewing by rememberSaveable(seed) { mutableStateOf(false) }
    val store = library.store
    var page by rememberSaveable(seed) { mutableStateOf("lookup") }
    var word by rememberSaveable(seed) { mutableStateOf(seed.word) }
    var anchor by rememberSaveable(seed) { mutableIntStateOf(seed.start) }
    var focus by rememberSaveable(seed) { mutableIntStateOf(seed.end) }
    var selected by remember { mutableStateOf(store.preferred) }
    var installed by remember { mutableStateOf(emptyList<InstalledDictionary>()) }
    var offset by rememberSaveable { mutableIntStateOf(0) }
    var result by remember { mutableStateOf<MeaningPage?>(null) }
    var problem by remember { mutableStateOf("") }
    var loading by remember { mutableStateOf(true) }
    var retry by remember { mutableIntStateOf(0) }
    var deleting by remember { mutableStateOf<InstalledDictionary?>(null) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { files ->
        when {
            files.isEmpty() -> library.message = "已取消选择。"
            ep == null -> library.message = "安装需要本机引擎运行。"
            else -> library.install(ep,files)
        }
    }
    val list = rememberLazyListState()
    LaunchedEffect(word,selected,offset,library.refresh,retry) {
        loading = true
        problem = ""
        result = null
        try {
            installed = store.list()
            if (selected.isNotEmpty() && installed.none { it.id == selected }) {
                selected = ""; store.preferred = ""; offset = 0
            } else if (installed.isNotEmpty()) {
                result = store.lookup(word,selected,offset)
            }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { problem = e.message ?: "无法读取本机词典。" }
        finally { loading = false }
    }
    LaunchedEffect(page,offset,word) { list.scrollToItem(0) }
    fun back() {
        if (!library.busy) {
            if (page == "lookup") close() else page = "lookup"
        }
    }
    fun choose(id: String) { selected = id; store.preferred = id; offset = 0; page = "lookup" }
    val rangeText = seed.text.substring(minOf(anchor,focus),maxOf(anchor,focus)).trim()
    val meanings = remember(result) { result?.entries.orEmpty().map { it to definitionParts(it.definition) } }
    if (reviewing) {
        VocabularyReview(seed.source?.book.orEmpty()) { reviewing = false }
        return
    }
    Dialog(onDismissRequest = ::back) {
        Surface(shape = MaterialTheme.shapes.large) {
            Column(Modifier.widthIn(max = 720.dp).fillMaxWidth().fillMaxHeight(.86f).padding(14.dp)) {
                Text(when (page) { "manage" -> "本机词典"; "select" -> "调整选词"; else -> "查词" },
                    style = MaterialTheme.typography.titleLarge)
                LazyColumn(Modifier.weight(1f).fillMaxWidth().testTag("dictionary_body"), state = list,
                    verticalArrangement = Arrangement.spacedBy(7.dp), contentPadding = PaddingValues(vertical = 8.dp)) {
                    when (page) {
                        "select" -> item {
                            Text("拖动选区手柄选择正文中的词语。")
                            SourceSelector(seed.text,anchor,focus,"选择查词原文") { a,b ->
                                if (a in 0..seed.text.length && b in 0..seed.text.length) { anchor = a; focus = b }
                            }
                            Text(rangeText, modifier = Modifier.testTag("dictionary_range"))
                        }
                        "manage" -> {
                            item {
                                Text("一次选择同基名的 .ifo、.idx 和 .dict，可附 .syn。也支持 .idx.gz 与 .dict.dz。")
                                Text(if (ep == null) "本机引擎已离线。已安装的词典仍可查阅，安装与移除需要引擎运行。" else "安装后可离线查词。")
                                if (library.message.isNotBlank()) Text(library.message, Modifier.testTag("dictionary_status"))
                                if (library.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                                if (installed.isNotEmpty()) TextButton(onClick = { choose("") }, enabled = !library.busy) { Text("查全部词典") }
                            }
                            items(installed,key = { it.id }) { entry ->
                                Column(Modifier.fillMaxWidth().testTag("dictionary_id_${entry.id}")) {
                                    Text(entry.name,style = MaterialTheme.typography.titleMedium)
                                    Text("${entry.words} 个词条 · ${entry.aliases} 个别名 · ${entry.id.take(10)}")
                                    FlowRow {
                                        TextButton(onClick = { choose(entry.id) },enabled = !library.busy) { Text("只查这本") }
                                        TextButton(onClick = { deleting = entry },enabled = ep != null && !library.busy) { Text("移除") }
                                    }
                                    HorizontalDivider()
                                }
                            }
                        }
                        else -> {
                            item {
                                Text(word,Modifier.testTag("dictionary_word"),style = MaterialTheme.typography.headlineSmall)
                                Text(installed.find { it.id == selected }?.let { "${it.name} · ${it.id.take(10)}" } ?: "全部本机词典")
                                TextButton(onClick = { page = "select" }) { Text("调整选词") }
                                VocabularyActions(seed, anchor, focus, word) { reviewing = true }
                                when {
                                    loading -> LinearProgressIndicator(Modifier.fillMaxWidth())
                                    problem.isNotEmpty() -> Unit
                                    installed.isEmpty() -> Text("还没有安装词典。")
                                    result?.entries?.isEmpty() == true -> Text("没有找到这个词。")
                                }
                            }
                            for ((entry,parts) in meanings) {
                                item {
                                    Text(entry.word,style = MaterialTheme.typography.titleMedium)
                                    Text("${entry.name} · 第 ${entry.ordinal + 1} 条", style = MaterialTheme.typography.labelMedium)
                                }
                                items(parts) { part -> Text(part) }
                            }
                            if (offset > 0 || result?.nextOffset != null) item {
                                FlowRow {
                                    if (offset > 0) TextButton(onClick = { offset -= 20 }) { Text("上一页") }
                                    result?.nextOffset?.let { next -> TextButton(onClick = { offset = next }) { Text("下一页") } }
                                }
                            }
                        }
                    }
                    if (problem.isNotBlank() && page != "select") item {
                        Text(problem)
                        TextButton(onClick = { retry++ }) { Text("重新读取") }
                    }
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    when (page) {
                        "select" -> Button(enabled = rangeText.codePointCount(0,rangeText.length) in 1..255, onClick = {
                            word = rangeText; offset = 0; page = "lookup"
                        }) { Text("查所选文字") }
                        "manage" -> Button(onClick = { picker.launch(arrayOf("*/*")) }, enabled = ep != null && !library.busy,
                            modifier = Modifier.testTag("dictionary_install")) { Text("选择词典文件") }
                        else -> OutlinedButton(onClick = { library.message = ""; page = "manage" },
                            modifier = Modifier.testTag("dictionary_manage")) { Text("管理词典") }
                    }
                    TextButton(onClick = ::back, enabled = !library.busy) { Text(if (page == "lookup") "返回阅读" else "返回查词") }
                }
            }
        }
    }
    deleting?.let { dict ->
        AlertDialog(onDismissRequest = { deleting = null }, title = { Text("移除《${dict.name}》？") },
            text = { Text("版本 ${dict.id.take(10)}。之后可用原文件重新安装。") },
            confirmButton = { TextButton(onClick = { deleting = null; if (ep != null) library.delete(ep,dict) }) { Text("确认移除") } },
            dismissButton = { TextButton(onClick = { deleting = null }) { Text("取消") } })
    }
}
