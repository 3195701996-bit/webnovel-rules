package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun MergedMangaCatalogScreen(work: MergedMangaCatalog, gateway: MangaSearchGateway, ep: EngineEndpoint,
                                     back: () -> Unit, open: (Dest.Manga) -> Unit) = key(work) {
    var local by rememberSaveable { mutableStateOf(work.local) }
    var input by rememberSaveable { mutableStateOf("") }
    var query by rememberSaveable { mutableStateOf("") }
    var offsets by rememberSaveable { mutableStateOf(intArrayOf(0)) }
    var attempt by remember { mutableIntStateOf(0) }
    var revision by rememberSaveable(local, query) { mutableStateOf<String?>(null) }
    fun restart() {
        offsets = intArrayOf(0)
        revision = null
        attempt++
    }
    val api = remember(gateway, ep.port) { MergedCatalogApi(gateway, ep.port) }
    val focus = LocalFocusManager.current
    fun search() {
        focus.clearFocus()
        query = input.trim()
        restart()
    }

    Column(Modifier.fillMaxSize().systemBarsPadding()) {
        TextButton(onClick = back) { Text("返回详情") }
        key(local, query, offsets.last(), attempt, api) {
            val offset = offsets.last()
            var page by remember { mutableStateOf<MergedPage?>(null) }
            var loadError by remember { mutableStateOf("") }
            var catalogChanged by remember { mutableStateOf(false) }
            var openError by remember { mutableStateOf("") }
            var opening by remember { mutableStateOf(false) }
            var expanded by rememberSaveable { mutableIntStateOf(-1) }
            val scope = rememberCoroutineScope()
            fun read(choice: MergedChoice) {
                if (opening) return
                opening = true
                scope.launch {
                    try { open(api.reader(choice, local)) }
                    catch (e: CancellationException) { throw e }
                    catch (e: Exception) { openError = e.message ?: "无法打开所选章节。" }
                    finally { opening = false }
                }
            }
            LaunchedEffect(Unit) {
                try {
                    val response = api.list(work, local, query, offset, revision)
                    revision = response.revision
                    page = response
                } catch (e: MergedCatalogChanged) {
                    catalogChanged = true
                    loadError = e.message.orEmpty()
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { loadError = e.message ?: "目录读取失败。" }
            }
            if (openError.isNotBlank()) AlertDialog(onDismissRequest = { openError = "" },
                title = { Text("未打开章节") }, text = { Text(openError) },
                confirmButton = { TextButton(onClick = ::restart) { Text("刷新目录") } },
                dismissButton = { TextButton(onClick = { openError = "" }) { Text("返回选择") } })

            val result = page
            Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
                LazyColumn(Modifier.widthIn(max = 840.dp).fillMaxSize().testTag("merged_list"),
                    state = rememberLazyListState(), contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    item {
                        Text("合并来源目录", style = MaterialTheme.typography.headlineSmall)
                        result?.editions?.firstOrNull { it.source == work.source && it.key == work.key }?.let { Text(it.title) }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            for (disk in listOf(true, false)) FilterChip(selected = disk == local, onClick = {
                                if (disk != local) { offsets = intArrayOf(0); local = disk }
                            }, label = { Text(if (disk) "仅本地" else "完整目录") })
                        }
                        Text(if (local) "只列出各版本在本机可读的章节。" else "包含在线章节，未下载的章节需要联网。",
                            style = MaterialTheme.typography.bodySmall)
                        OutlinedTextField(input, { input = it }, Modifier.fillMaxWidth().testTag("merged_query"),
                            singleLine = true, label = { Text("查找章节") }, keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                            keyboardActions = KeyboardActions(onSearch = { search() }))
                        TextButton(onClick = ::search) { Text("搜索") }
                    }
                    if (result == null) item {
                        if (loadError.isBlank()) Text("正在读取目录…") else {
                            Text(loadError)
                            TextButton(onClick = { if (catalogChanged) restart() else attempt++ }) {
                                Text(if (catalogChanged) "重新读取目录" else "重试")
                            }
                        }
                    } else {
                        item {
                            if (!result.linked) Text("尚未关联其他漫画版本。可在详情的「作品版本」中关联。")
                            val unavailable = result.editions.filterNot { it.available }
                            for (edition in unavailable)
                                Text("${edition.title} · ${edition.source} · " + edition.reason.ifBlank { "目录不可用" })
                            if (unavailable.isNotEmpty()) TextButton(onClick = ::restart) { Text("重新读取来源") }
                            if (result.groups.isNotEmpty()) Text("第 ${offset + 1}–${offset + result.groups.size} 项，共 ${result.total} 项",
                                style = MaterialTheme.typography.labelLarge)
                            else if (result.linked) Text(if (query.isNotBlank()) "没有匹配的章节。" else if (local) "没有本地可读章节。" else "没有可显示的章节。")
                        }
                        result.groups.forEachIndexed { i, group ->
                            val choose = group.conflict || group.choices.size > 1
                            item {
                                OutlinedCard(onClick = {
                                    if (choose) expanded = if (expanded == i) -1 else i else read(group.choices.single())
                                }, enabled = !opening, modifier = Modifier.fillMaxWidth().testTag("merged_group_${offset + i}")) {
                                    Column(Modifier.padding(12.dp)) {
                                        Text(group.label, style = MaterialTheme.typography.titleMedium)
                                        if (choose) Text("选择来源或目录项 · ${group.choices.size} 项")
                                        else Text(group.choices.single().caption(), style = MaterialTheme.typography.bodySmall)
                                    }
                                }
                            }
                            if (choose && expanded == i) items(group.choices.size) { n ->
                                val ch = group.choices[n]
                                OutlinedButton(onClick = { read(ch) }, enabled = !opening,
                                    modifier = Modifier.fillMaxWidth().testTag("merged_choice_$n")) {
                                    Column {
                                        Text("${ch.label} · 来源目录第 ${ch.index + 1} 项")
                                        Text(ch.caption(), style = MaterialTheme.typography.bodySmall)
                                        if (group.choices.count { it.source == ch.source && it.title == ch.title &&
                                                it.label == ch.label && it.index == ch.index } > 1)
                                            Text("${ch.key} · ${ch.id}", style = MaterialTheme.typography.bodySmall)
                                    }
                                }
                            }
                        }
                        if (offsets.size > 1 || result.next != null) item {
                            Row {
                                TextButton(enabled = offsets.size > 1, onClick = { offsets = offsets.copyOf(offsets.size - 1) }) { Text("上一页") }
                                TextButton(enabled = result.next != null, onClick = { result.next?.let { offsets += it } }) { Text("下一页") }
                            }
                        }
                    }
                }
            }
        }
    }
}

private fun MergedChoice.caption() =
    listOf(title, source, group, if (local) "本地目录" else "在线目录").filter(String::isNotBlank).joinToString(" · ")
