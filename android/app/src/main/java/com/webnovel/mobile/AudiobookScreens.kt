package com.webnovel.mobile

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

internal class AudioShelf(val books: List<Audiobook>, val error: String, val refresh: () -> Unit, val choose: () -> Unit)

@Composable
internal fun rememberAudioShelf(gateway: EngineGateway, ep: EngineEndpoint): AudioShelf {
    var books by remember(ep) { mutableStateOf(emptyList<Audiobook>()) }
    var error by remember(ep) { mutableStateOf("") }
    var refresh by remember { mutableIntStateOf(0) }
    LaunchedEffect(ep, refresh) {
        try { books = loadAudiobooks(gateway, ep); error = "" }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "有声书列表读取失败。" }
    }
    val choose = audiobookImportAction(gateway, ep) { book ->
        books = listOf(book) + books.filterNot { it.id == book.id }
        refresh++
    }
    return AudioShelf(books, error, { refresh++ }, choose)
}

@Composable
internal fun AudioShelfError(shelf: AudioShelf) {
    if (shelf.error.isNotEmpty()) {
        Text("有声书列表读取失败：${shelf.error}")
        TextButton(onClick = shelf.refresh) { Text("重试读取有声书") }
    }
}

internal fun LazyListScope.audiobookRows(shelf: AudioShelf, open: (Dest) -> Unit) {
    if (shelf.error.isNotEmpty()) item { AudioShelfError(shelf) }
    if (shelf.books.isEmpty()) return
    item(key = "audio-header") { WnSectionHeader("有声书", count = shelf.books.size) }
    val counts = shelf.books.groupingBy { it.title }.eachCount()
    items(shelf.books, key = { "audio:${it.id}" }) { book ->
        AudiobookRow(book, counts[book.title] != 1) { open(Dest.Audio(book.id)) }
    }
}

@Composable
internal fun audiobookImportAction(gateway: EngineGateway, ep: EngineEndpoint, imported: (Audiobook) -> Unit): () -> Unit {
    val scope = rememberCoroutineScope()
    val resolver = LocalContext.current.contentResolver
    var token by rememberSaveable(ep.instanceId) { mutableStateOf("") }
    var title by rememberSaveable { mutableStateOf("") }
    var summary by rememberSaveable { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val contract = remember { object : ActivityResultContracts.OpenDocument() {
        override fun createIntent(context: Context, input: Array<String>): Intent =
            super.createIntent(context, input).putExtra(Intent.EXTRA_LOCAL_ONLY, true)
    } }
    val picker = rememberLauncherForActivityResult(contract) { uri ->
        if (uri != null) scope.launch {
            busy = true
            try {
                val data = previewAudio(resolver, ep, uri)
                val book = Audiobook.parse(data.getJSONObject("book"))
                token = data.getString("token")
                title = book.title
                val existing = if (data.getBoolean("existing")) " · 已在书架" else ""
                summary = "${book.filename}\n${audioTime(book.duration)} · ${book.chapters.size} 个章标$existing"
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "文件预览失败。" }
            finally { busy = false }
        }
    }
    fun finish(confirm: Boolean) {
        if (busy || token.isEmpty()) return
        scope.launch {
            busy = true
            try {
                if (confirm) {
                    imported(confirmAudioImport(gateway, ep, token))
                } else {
                    val result = gateway.httpDelete(ep.port, "/api/audiobooks/preview/${Uri.encode(token)}")
                    if (!result.ok && result.code != 404 && result.code != 410) result.parsed()
                }
                token = ""
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "导入请求失败，请重试。" }
            finally { busy = false }
        }
    }
    if (token.isNotEmpty()) AlertDialog(onDismissRequest = { finish(false) }, title = { Text("导入有声书") },
        text = { Column { Text(title, style = MaterialTheme.typography.titleMedium); Text(summary) } },
        dismissButton = { TextButton(enabled = !busy, onClick = { finish(false) }) { Text("取消") } },
        confirmButton = { Button(enabled = !busy, onClick = { finish(true) }) { Text("确认入架") } })
    else if (busy) AlertDialog(onDismissRequest = {}, text = { Text("正在读取有声书…") }, confirmButton = {})
    if (error.isNotEmpty()) AlertDialog(onDismissRequest = { error = "" }, title = { Text("有声书导入") },
        text = { Text(error) }, confirmButton = { TextButton(onClick = { error = "" }) { Text("知道了") } })
    return { if (!busy && token.isEmpty()) picker.launch(arrayOf("audio/*", "video/mp4", "application/mp4", "application/zip", "application/x-zip-compressed", "application/octet-stream")) }
}

@Composable
internal fun AudioImportButton(choose: () -> Unit) {
    OutlinedButton(onClick = choose, modifier = Modifier.testTag("import_audiobook")) { Text("导入有声书（MP3、M4B、DAISY）") }
}

@Composable
internal fun AudiobookRow(book: Audiobook, duplicateTitle: Boolean, open: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = open).testTag("audio_book:${book.id}").padding(12.dp)) {
        Text(book.title, style = MaterialTheme.typography.titleMedium)
        val version = if (duplicateTitle) " · ${book.filename} · ${book.id.take(8)}" else ""
        Text("${book.format.uppercase()} · ${audioTime(book.position)} / ${audioTime(book.duration)}$version",
            style = MaterialTheme.typography.bodyMedium)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun AudiobookScreen(gateway: EngineGateway, ep: EngineEndpoint, id: String, back: () -> Unit) {
    val context = LocalContext.current.applicationContext
    val scope = rememberCoroutineScope()
    val owner = LocalLifecycleOwner.current
    var attempt by remember { mutableIntStateOf(0) }
    var player by remember(ep, id) { mutableStateOf<AudiobookPlayer?>(null) }
    var error by remember(ep, id) { mutableStateOf("") }
    var leaving by remember { mutableStateOf(false) }
    LaunchedEffect(ep, id, attempt) {
        error = ""
        try {
            val book = Audiobook.parse(gateway.httpText(ep.port, "/api/audiobooks/$id").parsed().getJSONObject("book"))
            check(book.id == id) { "有声书版本已变化，请返回书架重选。" }
            player = AudiobookPlayer(context, gateway, ep, book)
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "无法加载有声书。" }
    }
    val p = player
    DisposableEffect(p, owner) {
        p?.open()
        val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_PAUSE) p?.pause() }
        owner.lifecycle.addObserver(observer)
        onDispose { owner.lifecycle.removeObserver(observer); p?.close() }
    }
    fun leave() {
        if (leaving) return
        leaving = true
        p?.pause()
        scope.launch {
            if (p == null || p.save()) back()
            leaving = false
        }
    }
    BackHandler(onBack = ::leave)
    Scaffold(topBar = { TopAppBar(title = { Text("有声书") }, navigationIcon = {
        TextButton(onClick = ::leave) { Text("← 返回") }
    }) }) { pad ->
        if (p == null) Column(Modifier.padding(pad).padding(16.dp)) {
            if (error.isEmpty()) CircularProgressIndicator() else {
                Text(error)
                TextButton(onClick = { attempt++ }) { Text("重新加载") }
            }
        } else {
            val book = p.book
            var scrub by remember(p) { mutableStateOf<Long?>(null) }
            var showSpeed by remember { mutableStateOf(false) }
            var showRewind by remember { mutableStateOf(false) }
            val activeChapter = if (book.headings.isEmpty()) book.chapters.indexOfLast { it.start <= p.position }
                else book.headings.indexOfLast { it.start != null && it.start <= p.position }
            LazyColumn(Modifier.padding(pad).fillMaxSize().testTag("audiobook_player"),
                contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                item {
                    Text(book.title, style = MaterialTheme.typography.headlineSmall)
                    Text(book.filename)
                    Text("${audioTime(scrub ?: p.position)} / ${audioTime(book.duration)}", modifier = Modifier.testTag("audio_clock"))
                    Slider(value = ((scrub ?: p.position).toDouble() / book.duration.coerceAtLeast(1)).toFloat().coerceIn(0f, 1f),
                        onValueChange = { scrub = (it * book.duration.toDouble()).toLong() },
                        onValueChangeFinished = { scrub?.let(p::seek); scrub = null }, enabled = p.ready && !p.reload,
                        modifier = Modifier.testTag("audio_seek"))
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Button(enabled = p.ready && !p.reload, onClick = { if (p.playing) p.pause() else p.play() },
                            modifier = Modifier.testTag("audio_play")) { Text(if (p.playing) "暂停" else "播放") }
                        Box {
                            TextButton(enabled = p.ready && !p.reload, onClick = { showSpeed = true }) { Text("${p.speed} 倍速") }
                            DropdownMenu(expanded = showSpeed, onDismissRequest = { showSpeed = false }) {
                                listOf(0.5f, 0.75f, 1f, 1.25f, 1.5f, 2f, 2.5f, 3f).forEach { rate ->
                                    DropdownMenuItem(text = { Text("$rate 倍") }, onClick = { showSpeed = false; p.chooseSpeed(rate) })
                                }
                            }
                        }
                    }
                    Box {
                        TextButton(onClick = { showRewind = true }) {
                            Text(if (p.rewindLimit == 0) "续听时回听 · 关闭" else "续听时回听 · 最多 ${p.rewindLimit / 1000} 秒")
                        }
                        DropdownMenu(expanded = showRewind, onDismissRequest = { showRewind = false }) {
                            for (ms in listOf(0, 5000, 15000, 30000)) {
                                DropdownMenuItem(text = { Text(if (ms == 0) "关闭" else "最多 ${ms / 1000} 秒") },
                                    onClick = { showRewind = false; p.chooseRewind(ms) })
                            }
                        }
                    }
                    if (p.message.isNotEmpty()) {
                        Text(p.message, color = MaterialTheme.colorScheme.error)
                        if (p.reload) TextButton(onClick = { player = null; attempt++ }) { Text("重新加载") }
                    }
                    if (p.saveError.isNotEmpty()) {
                        Text(p.saveError, color = MaterialTheme.colorScheme.error)
                        TextButton(onClick = { scope.launch { p.save() } }) { Text("重试保存") }
                    }
                    if (book.chapters.isNotEmpty()) Text("章节", style = MaterialTheme.typography.titleMedium)
                }
                if (book.headings.isNotEmpty()) items(book.headings.size) { index ->
                    val h = book.headings[index]
                    val current = index == activeChapter
                    ListItem(headlineContent = { Text(h.title) }, supportingContent = {
                        Text("${h.level} 级 · ${h.breadcrumb} · " + (h.start?.let(::audioTime) ?: h.error) + if (current) " · 当前章节" else "")
                    }, modifier = Modifier.padding(start = ((h.level - 1) * 12).dp).fillMaxWidth()
                        .clickable(enabled = h.start != null && p.ready && !p.reload) { h.start?.let(p::seek) }
                        .testTag("audio_chapter:$index"))
                } else items(book.chapters.size) { index ->
                    val chapter = book.chapters[index]
                    ListItem(headlineContent = { Text(chapter.title) },
                        supportingContent = { Text(audioTime(chapter.start) + if (index == activeChapter) " · 当前章节" else "") },
                        modifier = Modifier.fillMaxWidth().clickable(enabled = p.ready && !p.reload) { p.seek(chapter.start) }
                            .testTag("audio_chapter:$index"))
                }
            }
        }
    }
}
