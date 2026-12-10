package com.webnovel.mobile

import android.graphics.Rect
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

private data class ScanPage(val key: String, val id: String, val label: String, val thumb: Boolean,
                            val full: Boolean, val saved: Boolean, val streaming: Boolean) {
    fun name(index: Int) = if (streaming) label else "画布 ${index + 1} · ${label.ifBlank { "未标页码" }}"
}
private fun JSONObject.rows(key: String) = getJSONArray(key).let { rows ->
    List(rows.length()) { rows.getJSONObject(it) }
}
private fun savedRanges(pages: List<ScanPage>): String {
    val spans = mutableListOf<String>()
    var i = 0
    while (i < pages.size) {
        val start = i++
        if (!pages[start].saved) continue
        while (i < pages.size && pages[i].saved) i++
        spans += if (start + 1 == i) "$i" else "${start + 1}–$i"
    }
    return spans.joinToString("、").ifBlank { "无" }
}

@Composable
internal fun IiifCatalog(gateway: EngineGateway, ep: EngineEndpoint, initial: String, initialKey: String = "", close: () -> Unit) {
    var key by rememberSaveable(initialKey) { mutableStateOf(initialKey) }
    var address by rememberSaveable { mutableStateOf(initial) }
    var books by remember { mutableStateOf(emptyList<JSONObject>()) }
    var message by remember(key) { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    fun leave() { if (!busy) { if (key.isEmpty() || initialKey.isNotEmpty()) close() else key = "" } }
    LaunchedEffect(key) {
        if (key.isEmpty()) try { books = gateway.httpText(ep.port, "/api/iiif/books").catalogData().rows("books") }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.message.orEmpty() }
    }
    val frame = Rect().also { LocalView.current.getWindowVisibleDisplayFrame(it) }
    val windowHeight = with(LocalDensity.current) { frame.height().coerceAtLeast(1).toDp() }
    Dialog(onDismissRequest = ::leave, properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        val window = (LocalView.current.parent as DialogWindowProvider).window
        SideEffect { window.setLayout(MATCH_PARENT, MATCH_PARENT) }
        Surface(Modifier.fillMaxWidth().heightIn(max = windowHeight).fillMaxHeight()) {
            Column(Modifier.fillMaxSize().safeDrawingPadding().padding(start = 12.dp, end = 12.dp, bottom = 16.dp)) {
                TextButton(onClick = ::leave, enabled = !busy) { Text(if (key.isEmpty() || initialKey.isNotEmpty()) "返回在线书目" else "返回我的扫描册") }
                if (key.isNotEmpty()) ScanReader(gateway, ep, key)
                else LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    item {
                        Text("数字图书馆扫描册", style = MaterialTheme.typography.headlineSmall)
                        OutlinedTextField(address, { address = it }, label = { Text("IIIF 清单地址") },
                            modifier = Modifier.fillMaxWidth(), singleLine = true)
                        Button(enabled = address.isNotBlank() && !busy, onClick = {
                            busy = true; message = "正在读取清单…"
                            scope.launch {
                                try {
                                    val result = gateway.httpPost(ep.port, "/api/iiif/open",
                                        JSONObject().put("url", address.trim()).toString()).catalogData()
                                    key = result.getString("key")
                                } catch (e: CancellationException) { throw e }
                                catch (e: Exception) { message = e.message.orEmpty() }
                                finally { busy = false }
                            }
                        }) { Text("打开扫描册") }
                        if (message.isNotBlank()) Text(message)
                        Text("已打开的扫描册", style = MaterialTheme.typography.titleMedium)
                    }
                    items(books.size) { i ->
                        TextButton(onClick = { key = books[i].getString("key") }, enabled = !busy) {
                            Text(books[i].getString("title"))
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ScanReader(gateway: EngineGateway, ep: EngineEndpoint, key: String) {
    val context = LocalContext.current
    val loader = remember(ep) { engineImageLoader(context, ep) }
    DisposableEffect(loader) { onDispose { releaseEngineImageLoader(loader) } }
    var title by remember(key) { mutableStateOf("") }
    var pages by remember(key) { mutableStateOf(emptyList<ScanPage>()) }
    var selected by remember(key) { mutableStateOf(-1) }
    var picker by rememberSaveable(key) { mutableStateOf("") }
    val checks = remember(key) { mutableStateListOf<String>() }
    var message by remember(key) { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var reload by remember { mutableIntStateOf(0) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(key, reload) {
        try {
            val book = gateway.httpText(ep.port, "/api/iiif/books/$key").catalogData()
            title = book.getString("title")
            pages = book.rows("pages").map {
                ScanPage(it.getString("key"), it.getString("id"), it.getString("label"),
                    it.getBoolean("thumbnail"), it.getBoolean("image"), it.getBoolean("saved"), book.optString("format") == "pse")
            }
            val pos = book.getString("position")
            selected = pages.indexOfFirst { it.id == pos }
            if (pos.isEmpty() && pages.isNotEmpty()) {
                gateway.httpPut(ep.port, "/api/iiif/books/$key/position",
                    JSONObject().put("canvas", pages.first().id).toString()).catalogData()
                selected = 0
            }
            message = if (selected < 0) "上次的画布不在当前清单，请选择原页。" else ""
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.message.orEmpty() }
    }
    fun move(i: Int) {
        if (busy || i !in pages.indices) return
        busy = true
        scope.launch {
            try {
                gateway.httpPut(ep.port, "/api/iiif/books/$key/position",
                    JSONObject().put("canvas", pages[i].id).toString()).catalogData()
                selected = i; picker = ""; message = ""
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.message.orEmpty(); picker = "" }
            finally { busy = false }
        }
    }
    Column(Modifier.fillMaxSize()) {
        Text(title, style = MaterialTheme.typography.titleLarge)
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = { move(selected - 1) }, enabled = !busy && selected > 0) { Text("上一页") }
            OutlinedButton(onClick = { picker = "goto" }, enabled = !busy && pages.isNotEmpty(),
                modifier = Modifier.weight(1f)) { Text(pages.getOrNull(selected)?.name(selected) ?: "选择原页") }
            TextButton(onClick = { move(selected + 1) }, enabled = !busy && selected in 0 until pages.lastIndex) { Text("下一页") }
        }
        val page = pages.getOrNull(selected)
        if (page != null) key(key, page.key) { ScanImage(ep, key, page, loader, Modifier.weight(1f)) }
        if (message.isNotBlank()) Text(message)
        if (pages.isEmpty()) TextButton(onClick = { reload++ }) { Text("重新读取本机目录") }
        if (pages.isNotEmpty()) {
            Text((if (pages.first().streaming) "已保存页：" else "已保存大图的画布：") + remember(pages) { savedRanges(pages) })
            OutlinedButton(onClick = { picker = "save" }, enabled = !busy) { Text("选择要离线保存的原页") }
        }
    }
    if (picker.isNotEmpty()) {
        val saving = picker == "save"
        val listState = rememberLazyListState(initialFirstVisibleItemIndex = selected.coerceAtLeast(0))
        var number by rememberSaveable(key, picker) { mutableStateOf("") }
        AlertDialog(onDismissRequest = { if (!busy) picker = "" },
            title = { Text(if (saving) "保存选页大图" else "按原页标定位") },
            text = { Column {
                if (saving && checks.isNotEmpty()) Text("已选 ${checks.size} 页")
                if (pages.size > 50) {
                    val pageNumber = number.toIntOrNull()
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(number, { number = it }, label = { Text("跳到页码") },
                            supportingText = { Text("共 ${pages.size} 页") }, singleLine = true,
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                            modifier = Modifier.weight(1f))
                        TextButton(enabled = !busy && pageNumber != null && pageNumber in 1..pages.size, onClick = {
                            val i = (pageNumber ?: return@TextButton) - 1
                            if (saving) scope.launch { listState.scrollToItem(i) } else move(i)
                        }) { Text("跳转") }
                    }
                }
                LazyColumn(state = listState, modifier = Modifier.weight(1f, fill = false)) {
                    itemsIndexed(pages, key = { _, p -> p.key }) { i, p ->
                        TextButton(enabled = !busy && (!saving || !p.saved), onClick = {
                            if (!saving) move(i)
                            else if (!checks.remove(p.key)) checks.add(p.key)
                        }) {
                            if (saving) Checkbox(p.saved || p.key in checks, onCheckedChange = null)
                            Text(p.name(i) + if (saving && p.saved) " · 已保存" else "")
                        }
                    }
                }
            } },
            dismissButton = { TextButton(enabled = !busy, onClick = { picker = "" }) { Text("关闭") } },
            confirmButton = { if (saving) TextButton(enabled = !busy && checks.isNotEmpty(), onClick = {
                busy = true
                val queue = checks.toList()
                scope.launch {
                    val failed = mutableListOf<String>()
                    try {
                        for (id in queue) {
                            try {
                                gateway.httpPost(ep.port, "/api/iiif/books/$key/pages/$id/save").catalogData()
                                pages = pages.map { if (it.key == id) it.copy(saved = true) else it }
                                checks.remove(id)
                            } catch (e: CancellationException) { throw e }
                            catch (e: Exception) {
                                val i = pages.indexOfFirst { it.key == id }
                                failed.add(pages[i].name(i))
                            }
                        }
                        message = if (failed.isEmpty()) "所选大图已保存到本机" else "未取得大图：" + failed.joinToString("、")
                        picker = ""
                    } finally { busy = false }
                }
            }) { Text(if (busy) "正在保存…" else "保存选中页的大图") } })
    }
}

@Composable
private fun ScanImage(ep: EngineEndpoint, book: String, page: ScanPage, loader: coil.ImageLoader, modifier: Modifier) {
    val context = LocalContext.current
    var zoom by remember { mutableIntStateOf(1) }
    var retry by remember { mutableIntStateOf(0) }
    key(page.saved, retry) {
        var kind by remember { mutableStateOf(if (page.saved) "local" else if (page.full || !page.thumb) "full" else "thumbnail") }
        var status by remember { mutableStateOf("正在读取扫描页…") }
        var ratio by remember { mutableFloatStateOf(1f) }
        val request = remember(kind) {
            ImageRequest.Builder(context).data("${ep.imageOrigin}/api/iiif/books/$book/pages/${page.key}/$kind")
                .memoryCachePolicy(CachePolicy.DISABLED).diskCachePolicy(CachePolicy.DISABLED).build()
        }
        Column(modifier.fillMaxWidth()) {
            BoxWithConstraints(Modifier.fillMaxWidth().weight(1f)) {
                val width = maxWidth * zoom
                Box(Modifier.fillMaxSize().horizontalScroll(rememberScrollState()).verticalScroll(rememberScrollState())) {
                    AsyncImage(model = request, imageLoader = loader, contentDescription = page.label.ifBlank { "未标页码" },
                        contentScale = ContentScale.Fit, modifier = Modifier.width(width).aspectRatio(ratio),
                        onSuccess = { state ->
                            val d = state.result.drawable
                            if (d.intrinsicWidth > 0 && d.intrinsicHeight > 0) ratio = d.intrinsicWidth.toFloat() / d.intrinsicHeight
                            status = when (kind) {
                                "local" -> "正在阅读本机大图"
                                "full" -> "在线大图 · 尚未离线保存"
                                else -> "仅缩略图可读 · 大图不可用"
                            }
                        }, onError = {
                            if (kind != "thumbnail" && page.thumb) kind = "thumbnail"
                            else status = if (page.streaming && !page.saved) "本页尚未保存，暂时无法从书目取图。" else "本页大图不可用，也没有可读的缩略图"
                        })
                }
            }
            Text(status)
            Row {
                TextButton(onClick = { zoom = if (zoom == 3) 1 else zoom + 1 }) { Text("缩放 ${zoom * 100}%") }
                if (kind == "thumbnail" || status.startsWith("本页大图不可用"))
                    TextButton(onClick = { retry++ }) { Text("重试大图") }
            }
        }
    }
}
