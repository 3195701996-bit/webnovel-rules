package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import java.text.Normalizer

@Composable
internal fun ExcerptTagEditor(api: AnnotationApi, initial: BookAnnotation, onSaved: () -> Unit, onBack: () -> Unit) {
    var labels by rememberSaveable(initial.id) { mutableStateOf(ArrayList(initial.topicLabels)) }
    var revision by rememberSaveable(initial.id) { mutableStateOf(initial.revision) }
    var input by rememberSaveable { mutableStateOf("") }
    var editing by rememberSaveable { mutableIntStateOf(-1) }
    var conflict by rememberSaveable { mutableStateOf(false) }
    var latest by remember { mutableStateOf<BookAnnotation?>(null) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    val keyboard = LocalSoftwareKeyboardController.current
    fun applyInput() {
        val tag = Normalizer.normalize(input.trim(), Normalizer.Form.NFC)
        message = when {
            tag.codePointCount(0, tag.length) !in 1..32 || tag.any { it.isISOControl() || it in "\u2028\u2029" } -> "请输入 1 至 32 个字符的单行标签。"
            labels.withIndex().any { it.index != editing && it.value.equals(tag, true) } -> "这条摘录已有此标签。"
            editing < 0 && labels.size >= 12 -> "每条摘录最多 12 个标签。"
            else -> ""
        }
        if (message.isBlank()) {
            labels = ArrayList(labels).apply { if (editing >= 0) set(editing, tag) else add(tag) }
            editing = -1
            input = ""
            focus.clearFocus()
            keyboard?.hide()
        }
    }
    fun submit() {
        busy = true
        message = ""
        scope.launch {
            try {
                if (conflict) latest = api.topicMark(initial.id)
                else { api.setTopics(initial.id, revision, labels); onSaved() }
            } catch (e: CancellationException) { throw e }
            catch (e: TopicConflict) { conflict = true; message = e.message.orEmpty() }
            catch (e: Exception) { message = e.localizedMessage ?: "保存失败" }
            finally { busy = false }
        }
    }
    Dialog(onDismissRequest = { if (!busy) onBack() }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.widthIn(max = 600.dp).fillMaxWidth().fillMaxHeight(.92f)) {
            Column(Modifier.safeDrawingPadding().imePadding().padding(16.dp)) {
                Text("编辑摘录标签", style = MaterialTheme.typography.titleLarge)
                LazyColumn(Modifier.weight(1f).fillMaxWidth().testTag("tag_editor_list")) {
                    item { Text(initial.range.quote, maxLines = 2, overflow = TextOverflow.Ellipsis) }
                    items(labels.size) { index ->
                        Row(Modifier.fillMaxWidth()) {
                            TextButton(enabled = !busy, modifier = Modifier.weight(1f), onClick = { editing = index; input = labels[index] }) { Text(labels[index]) }
                            TextButton(enabled = !busy, onClick = {
                                labels = ArrayList(labels).apply { removeAt(index) }
                                if (index == editing) { editing = -1; input = "" } else if (editing > index) editing--
                            }, modifier = Modifier.testTag("remove_tag_$index")) { Text("移除") }
                        }
                    }
                    item {
                        OutlinedTextField(input, { input = it }, singleLine = true, enabled = !busy,
                            label = { Text(if (editing >= 0) "修改标签" else "新标签") },
                            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Done),
                            keyboardActions = KeyboardActions(onDone = { applyInput() }),
                            modifier = Modifier.fillMaxWidth().testTag("topic_input"))
                        TextButton(enabled = !busy && input.isNotBlank(), onClick = ::applyInput) { Text(if (editing >= 0) "应用改名" else "添加标签") }
                        if (message.isNotEmpty()) Text(message, color = MaterialTheme.colorScheme.error)
                        if (conflict) {
                            TextButton(enabled = !busy, onClick = ::submit) { Text("读取最新标签") }
                            latest?.let { fresh ->
                                Text("最新标签 · " + fresh.topicLabels.joinToString("、").ifEmpty { "无" })
                                TextButton(onClick = { revision = fresh.revision; latest = null; conflict = false; message = "" }) { Text("核对后保留草稿") }
                                TextButton(onClick = { labels = ArrayList(fresh.topicLabels); revision = fresh.revision
                                    latest = null; conflict = false; input = ""; editing = -1; message = "" }) { Text("采用最新标签") }
                            }
                        }
                    }
                }
                Row {
                    TextButton(onClick = onBack, enabled = !busy) { Text("取消") }
                    Button(onClick = ::submit, enabled = !busy && !conflict && input.isEmpty() && editing < 0) { Text("保存标签") }
                }
            }
        }
    }
}

@Composable
internal fun ExcerptTopicsScreen(gateway: EngineGateway, ep: EngineEndpoint?, onBack: () -> Unit, onOpen: (Dest.TopicOriginal) -> Unit) {
    val context = LocalContext.current
    var vault by rememberSaveable { mutableStateOf(false) }
    if (vault && ep != null) VaultHistoryDialog(gateway, ep) { vault = false }
    val prefs = remember { context.getSharedPreferences("annotation_topics", 0) }
    var tag by rememberSaveable { mutableStateOf(prefs.getString("tag", "").orEmpty()) }
    var page by rememberSaveable { mutableIntStateOf(1) }
    var choosing by rememberSaveable { mutableStateOf(false) }
    var search by rememberSaveable { mutableStateOf("") }
    var refresh by remember { mutableIntStateOf(0) }
    val source = remember(gateway, ep) { ExcerptTopics(context, gateway, ep?.port) }
    var data by remember(source, tag, page, refresh) { mutableStateOf<TopicPage?>(null) }
    var error by remember(source, tag, page, refresh) { mutableStateOf("") }
    val list = key(tag, page) { rememberLazyListState() }
    LaunchedEffect(source, tag, page, refresh) {
        try {
            val result = source.page(tag, page)
            if (page > result.pages.coerceAtLeast(1)) page = result.pages.coerceAtLeast(1) else data = result
        } catch (e: CancellationException) { throw e } catch (e: Exception) { error = e.localizedMessage ?: "读取失败" }
    }
    fun select(value: String) {
        tag = value; page = 1; search = ""; choosing = false
        prefs.edit().putString("tag", value).apply()
    }
    BackHandler(enabled = choosing) { choosing = false }
    Column(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 12.dp)) {
        if (choosing) {
            TextButton(onClick = { choosing = false }) { Text("← 返回主题列表") }
            OutlinedTextField(search, { search = it }, singleLine = true, label = { Text("查找主题") }, modifier = Modifier.fillMaxWidth())
            LazyColumn(Modifier.fillMaxSize().testTag("topic_facets")) {
                item { TextButton(onClick = { select("") }) { Text("全部摘录") } }
                items(data?.topics.orEmpty().filter { it.first.contains(search, true) }, key = { it.first }) { (name, count) ->
                    TextButton(onClick = { select(name) }, modifier = Modifier.fillMaxWidth()) { Text("$name · $count") }
                }
            }
        } else {
            LazyColumn(Modifier.fillMaxWidth().weight(1f).testTag("topic_results"), state = list) {
                item {
                    TextButton(onClick = onBack) { Text("← 返回") }
                    Text("摘录主题", style = MaterialTheme.typography.titleLarge)
                    if (ep != null) TextButton(onClick = { vault = true }) { Text("Obsidian 投递记录") }
                    if (ep == null || data?.offline == true) Text("本机引擎未运行 · 离线只读")
                    TextButton(onClick = { choosing = true }, enabled = data != null) { Text("筛选主题 · " + tag.ifEmpty { "全部" }) }
                    if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
                    if (data == null && error.isBlank()) LinearProgressIndicator()
                    TextButton(onClick = { refresh++ }) { Text("刷新摘录") }
                    data?.let { Text("共 ${it.count} 条摘录") }
                }
                items(data?.items.orEmpty(), key = { it.key + "/" + it.mark.id }) { row ->
                    HorizontalDivider()
                    Text(row.book, style = MaterialTheme.typography.titleMedium)
                    Text("${row.mark.title} · 版本 ${row.key}", style = MaterialTheme.typography.labelMedium)
                    Text(row.mark.range.quote, maxLines = 3, overflow = TextOverflow.Ellipsis)
                    if (row.mark.topicLabels.isNotEmpty()) Text(row.mark.topicLabels.joinToString("、"))
                    TextButton(onClick = { onOpen(Dest.TopicOriginal(row.key, row.mark.id, row.mark.revision)) },
                        modifier = Modifier.testTag("topic_open_${row.key}_${row.mark.id}")) { Text("回到原段") }
                }
            }
            data?.takeIf { it.pages > 1 }?.let {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    TextButton(onClick = { page-- }, enabled = page > 1) { Text("上一页") }
                    Text("$page / ${it.pages}", Modifier.align(androidx.compose.ui.Alignment.CenterVertically))
                    TextButton(onClick = { page++ }, enabled = page < it.pages) { Text("下一页") }
                }
            }
        }
    }
}

@Composable
internal fun TopicOriginalScreen(dest: Dest.TopicOriginal, gateway: EngineGateway, ep: EngineEndpoint?, onBack: () -> Unit, onTopics: () -> Unit) {
    val ctx = LocalContext.current
    var passage by remember(dest, ep) { mutableStateOf<TopicPassage?>(null) }
    var error by remember(dest, ep) { mutableStateOf("") }
    LaunchedEffect(dest, ep) {
        try { passage = ExcerptTopics(ctx, gateway, ep?.port).open(dest) }
        catch (e: CancellationException) { throw e } catch (e: Exception) { error = e.localizedMessage ?: "原段不可用" }
    }
    val found = passage
    when {
        found == null -> Column(Modifier.safeDrawingPadding().padding(16.dp)) {
            TextButton(onClick = onBack) { Text("← 返回摘录") }
            Text(error.ifEmpty { "正在核对原版本与原段…" })
        }
        ep != null && !found.offline -> CompositionLocalProvider(LocalTopicPassage provides found) {
            NovelReaderScreen(gateway, ep, dest.key, found.chapter.index, 0, onBack,
                startUrl = found.chapter.url, onTopics = onTopics)
        }
        else -> {
            val list = rememberLazyListState(initialFirstVisibleItemIndex = found.target.paragraph)
            Column(Modifier.safeDrawingPadding().padding(12.dp)) {
                TextButton(onClick = onBack) { Text("← 返回摘录") }
                Text(found.chapter.name + " · 离线原文")
                LazyColumn(state = list, modifier = Modifier.fillMaxSize().testTag("topic_disk_original")) {
                    items(found.chapter.paragraphs.size) { Text(found.chapter.paragraphs[it], Modifier.padding(vertical = 6.dp)) }
                }
            }
        }
    }
}

internal val LocalTopicPassage = compositionLocalOf<TopicPassage?> { null }
