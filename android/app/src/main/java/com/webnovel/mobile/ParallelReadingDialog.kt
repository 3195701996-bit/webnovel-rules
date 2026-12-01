package com.webnovel.mobile

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.flow.first
import java.util.UUID

@Composable
internal fun ParallelReadingDialog(ep: EngineEndpoint, bookKey: String, entry: ParallelCursor,
                                   prefs: ReaderPrefs, close: () -> Unit) {
    val token = rememberSaveable { UUID.randomUUID().toString() }
    val owner: ParallelReadingOwner = viewModel(key = "parallel-reading-" + ep.instanceId)
    val context = LocalContext.current
    val model = remember(token, owner) { owner.session(token, context, ep, bookKey) }
    var picking by rememberSaveable { mutableStateOf<String?>(null) }
    LaunchedEffect(model) { if (model.pair == null && !model.busy) model.reload() }
    LaunchedEffect(model.closed) { if (model.closed) close() }
    Dialog(onDismissRequest = model::leave, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize()) {
            Column(Modifier.fillMaxSize().systemBarsPadding()) {
                Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text("双书对读", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge)
                    TextButton(enabled = !model.busy, onClick = model::leave, modifier = Modifier.testTag("parallel_close")) { Text("返回原文") }
                }
                if (model.error.isNotEmpty()) {
                    Text(model.error, color = MaterialTheme.colorScheme.error)
                    Row {
                        TextButton(enabled = !model.busy, onClick = {
                            if (model.conflict || model.pair == null) model.reload() else model.retry()
                        }) { Text(if (model.conflict || model.pair == null) "重新读取" else "重试保存") }
                        TextButton(enabled = !model.busy, onClick = model::discardAndLeave) { Text("放弃未保存位置并退出") }
                    }
                }
                val state = model.pair
                if (state == null) {
                    if (model.busy) Text("正在读取对读记录…")
                } else BoxWithConstraints(Modifier.fillMaxSize()) {
                    val wide = maxWidth >= 720.dp
                    Column(Modifier.fillMaxSize().padding(horizontal = 8.dp)) {
                        if (!wide) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            for (side in listOf("left", "right")) FilterChip(selected = model.active == side,
                                enabled = !model.busy && !model.conflict, onClick = {
                                    if (state.book(side) == null) picking = side else model.activate(side)
                                }, modifier = Modifier.testTag("parallel_tab_$side"), label = {
                                    Text(if (side == "left") "左书" else if (state.right == null) "选择第二本" else "右书")
                                })
                        }
                        Row(Modifier.fillMaxSize(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            for (side in listOf("left", "right")) if (wide || side == model.active) {
                                val key = state.book(side)
                                key(side, key, model.generation) {
                                    Column(Modifier.weight(1f).fillMaxHeight().testTag("parallel_pane_$side")) {
                                        if (key == null) TextButton(enabled = !model.busy, onClick = { picking = side },
                                            modifier = Modifier.testTag("parallel_book_$side")) { Text("选择第二本") }
                                        else ParallelPane(model, side, key, entry.takeIf { key == bookKey }, prefs, wide) { picking = side }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    val side = picking
    val pair = model.pair
    if (side != null && pair != null) ParallelBookPicker(model.api, pair, side, { picking = null }, {
        picking = null
        model.swap()
    }) {
        picking = null
        model.replace(side, it.key)
    }
}

@Composable
private fun ParallelBookPicker(api: ParallelReadingApi, pair: ParallelPair, side: String, close: () -> Unit,
                               swap: () -> Unit, choose: (ParallelBook) -> Unit) {
    var options by remember { mutableStateOf<List<ParallelBook>?>(null) }
    var query by rememberSaveable { mutableStateOf("") }
    var attempt by remember { mutableIntStateOf(0) }
    var error by remember { mutableStateOf("") }
    LaunchedEffect(attempt) {
        withContext(Dispatchers.Main.immediate) {
            error = ""
            try {
                val other = if (side == "left") pair.right else pair.left
                options = api.books(other ?: pair.left).filter { it.key != pair.left && it.key != pair.right }
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "无法读取本地书库。" }
        }
    }
    AlertDialog(onDismissRequest = close, title = { Text(if (side == "left") "选择左书" else "选择右书") }, text = {
        Column {
            if (pair.right != null) TextButton(onClick = swap) { Text("互换左右书") }
            OutlinedTextField(query, { query = it }, label = { Text("查找书名或版本") }, singleLine = true)
            val all = options
            val matches = remember(all, query) { all.orEmpty().filter {
                listOf(it.name, it.caption, it.key).any { value -> value.contains(query.trim(), ignoreCase = true) }
            } }
            when {
                error.isNotBlank() -> { Text(error); TextButton(onClick = { attempt++ }) { Text("重试") } }
                all == null -> Text("正在读取本地书库…")
                matches.isEmpty() -> Text("没有符合条件的其他本地作品。")
                else -> LazyColumn(Modifier.testTag("parallel_books")) {
                    items(matches, key = { it.key }) { book ->
                        TextButton(onClick = { choose(book) }, modifier = Modifier.fillMaxWidth().testTag("parallel_pick_" + book.key)) {
                            Column(Modifier.fillMaxWidth()) {
                                Text(book.name)
                                if (book.caption.isNotBlank()) Text(book.caption, style = MaterialTheme.typography.bodySmall)
                                Text(book.key, style = MaterialTheme.typography.labelSmall)
                            }
                        }
                    }
                }
            }
        }
    }, confirmButton = { TextButton(onClick = close) { Text("取消") } })
}

@Composable
private fun ParallelPane(model: ParallelSession, side: String, book: String, entry: ParallelCursor?, prefs: ReaderPrefs,
                         wide: Boolean, pickBook: () -> Unit) {
    var rows by remember { mutableStateOf(emptyList<ChapterItem>()) }
    var name by remember { mutableStateOf(book) }
    var content by remember { mutableStateOf<ParallelText?>(null) }
    var chosen by remember { mutableStateOf<ChapterItem?>(null) }
    var attempt by remember { mutableIntStateOf(0) }
    var error by remember { mutableStateOf("") }
    var toc by rememberSaveable { mutableStateOf(false) }
    val checkpoint = remember(attempt) { model.position(book) ?: entry }
    LaunchedEffect(attempt) {
        withContext(Dispatchers.Main.immediate) {
            content = null
            error = ""
            try {
                val catalog = model.api.catalog(book)
                name = catalog.first
                rows = catalog.second
                check(rows.isNotEmpty()) { "本书没有可唯一定位的本地章节。" }
                val body = model.api.body(book, rows, checkpoint, chosen)
                if (chosen != null) model.selectedChapter(book)
                content = body
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "无法读取正文，请重试或重新选章。" }
        }
    }
    if (wide) Text(if (side == "left") "左书" else "右书", style = MaterialTheme.typography.labelMedium)
    Text(name, maxLines = 2, style = MaterialTheme.typography.titleMedium)
    Text(book, style = MaterialTheme.typography.labelSmall, maxLines = 2)
    Row {
        TextButton(enabled = !model.busy && !model.conflict, onClick = pickBook,
            modifier = Modifier.testTag("parallel_book_$side")) { Text("换书") }
        TextButton(enabled = rows.isNotEmpty() && !model.busy && !model.conflict, onClick = { toc = true },
            modifier = Modifier.testTag("parallel_toc_$side")) { Text("选章") }
    }
    if (toc) AlertDialog(onDismissRequest = { toc = false }, title = { Text("选择本地章节") }, text = {
        LazyColumn { items(rows, key = { it.url }) { row ->
            TextButton(onClick = { toc = false; chosen = row; attempt++ },
                modifier = Modifier.fillMaxWidth().testTag("parallel_chapter_" + row.index)) {
                Text("${row.index} · ${row.label}")
            }
        } }
    }, confirmButton = { TextButton(onClick = { toc = false }) { Text("取消") } })
    val problem = model.invalid[book] ?: error
    val body = content
    if (problem.isNotBlank()) {
        Text(problem, color = MaterialTheme.colorScheme.error)
        if (model.invalid[book] == null) TextButton(onClick = { attempt++ }) { Text("重试读取") }
    } else if (body == null) Text("正在读取正文…")
    else key(attempt, body.chapter.url, body.chapter.revision) { ParallelBody(model, side, book, body, prefs) }
}

@Composable
private fun ParallelBody(model: ParallelSession, side: String, book: String, text: ParallelText, prefs: ReaderPrefs) {
    val ch = text.chapter
    val lines = ch.paragraphs
    val ink = colorsFor(prefs.theme)
    val density = LocalDensity.current
    var extraEnd by remember { mutableIntStateOf(0) }
    val han = rememberNovelHanSettings()
    val rules = rememberNovelAliases(book).value.active
    val list = remember(ch, text.at) { androidx.compose.foundation.lazy.LazyListState(text.at.paragraph + 1) }
    val shown = rememberHanParagraphs(lines, ch.images.keys, han, rules)
    val generation = remember(model) { model.generation }
    var initial by remember { mutableStateOf<ParallelCursor?>(null) }
    fun sample(): ParallelCursor? {
        if (model.generation != generation) return null
        val baseline = initial ?: return null
        val actual = list.parallelCursor(ch) ?: return null
        // A restored fraction can fall between physical pixels. Preserve it until the reader moves.
        return if (actual == baseline && baseline.paragraph == text.at.paragraph) text.at else actual
    }
    LaunchedEffect(list) {
        val target = text.at.paragraph + 1
        val visible = snapshotFlow { list.layoutInfo.visibleItemsInfo }.first { it.isNotEmpty() }
        val size = visible.firstOrNull { it.index == target }?.size ?: 0
        val offset = ((size.toLong() * text.at.fraction + 500) / 1000).toInt().coerceIn(0, (size - 1).coerceAtLeast(0))
        list.alignPublicationItem(target, offset) { extraEnd += it }
        initial = list.parallelCursor(ch)
        snapshotFlow { sample() to list.isScrollInProgress }.collect { (at, scrolling) ->
            if (at != null) model.observe(generation, book, side, at, scrolling)
        }
    }
    DisposableEffect(list) {
        val capture = ::sample
        model.captures[book] = capture
        onDispose { model.captures.remove(book, capture) }
    }
    LazyColumn(Modifier.fillMaxSize().background(ink.bg).testTag("parallel_body_$side"), state = list,
        userScrollEnabled = !model.busy && !model.conflict,
        contentPadding = PaddingValues(start = prefs.marginDp.dp, end = prefs.marginDp.dp, bottom = with(density) { extraEnd.toDp() })) {
        item { Text(han.label(ch.name, rules), color = ink.fg, style = MaterialTheme.typography.titleLarge) }
        items(lines.size) { i ->
            val picture = ch.images[lines[i]]
            Column(Modifier.fillMaxWidth().padding(bottom = prefs.paragraphGap)) {
                if (picture != null) NovelIllustrationView(book, picture, han, rules)
                else Text(shown.paragraphs[i].text, color = ink.fg, style = prefs.novelTextStyle())
            }
        }
    }
}
