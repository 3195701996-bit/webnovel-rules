package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import java.util.UUID

@Composable
internal fun MindMapEntry(open: () -> Unit, enabled: Boolean = true) {
    TextButton(onClick = open, enabled = enabled,
        modifier = Modifier.heightIn(min = 48.dp).testTag("mind_map_entry")) { Text("读书思维导图") }
}

private val mindMapSelectionSaver = Saver<MindMapSelection?, String>(
    save = { it?.toJson()?.toString() }, restore = { MindMapSelection.restore(it) },
)

@Composable
internal fun NovelMindMapScreen(gateway: EngineGateway, ep: EngineEndpoint, key: String, back: () -> Unit) {
    val api = remember(gateway, ep, key) { NovelMindMapApi(gateway, ep.port, key) }
    var spec by rememberSaveable(key, stateSaver = mindMapSelectionSaver) { mutableStateOf<MindMapSelection?>(null) }
    val selection = rememberSaveableStateHolder()
    val request = spec
    if (request == null) {
        selection.SaveableStateProvider("selection") { MapSelection(api, back) { spec = it } }
        return
    }
    BackHandler { spec = null }
    var retry by remember { mutableIntStateOf(0) }
    var map by remember(api, request, retry) { mutableStateOf<BookMindMap?>(null) }
    var error by remember(api, request, retry) { mutableStateOf("") }
    LaunchedEffect(api, request, retry) {
        try { map = api.generate(request) }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "生成导图失败" }
    }
    val graph = map
    if (graph == null) {
        Column(Modifier.fillMaxSize().safeDrawingPadding().padding(16.dp)) {
            TextButton(onClick = { spec = null }) { Text("返回选章") }
            if (error.isEmpty()) Text("正在生成导图…") else {
                Text(error)
                TextButton(onClick = { retry++ }) { Text("重试") }
            }
        }
        return
    }

    var selected by rememberSaveable(request) { mutableStateOf<String?>(null) }
    var opening by remember { mutableStateOf<MapPassage?>(null) }
    var original by remember { mutableStateOf<TopicPassage?>(null) }
    var openError by remember { mutableStateOf("") }
    var session by remember { mutableStateOf("") }
    val graphState = rememberSaveableStateHolder()
    LaunchedEffect(opening) {
        opening?.let {
            try { original = api.open(it) }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { openError = e.message ?: "原文位置不可用"; opening = null }
        }
    }
    fun returnToGraph() { original = null; opening = null }
    BackHandler(enabled = opening != null) { returnToGraph() }
    val found = original
    if (found != null) {
        BookSessionOwner(Dest.Novel(key, found.chapter.index, 0, found.chapter.url, session)) {
            CompositionLocalProvider(LocalTopicPassage provides found) {
                NovelReaderScreen(gateway, ep, key, found.chapter.index, 0, ::returnToGraph, startUrl = found.chapter.url)
            }
        }
    } else graphState.SaveableStateProvider("graph") {
        GraphView(graph, selected, opening != null, openError, { spec = null }) { passage ->
            selected = passage.id
            session = UUID.randomUUID().toString()
            openError = ""
            opening = passage
        }
    }
}

@Composable
private fun MapSelection(api: NovelMindMapApi, back: () -> Unit, generate: (MindMapSelection) -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    var page by rememberSaveable { mutableIntStateOf(1) }
    var edition by rememberSaveable { mutableStateOf("") }
    var selected by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var topicText by rememberSaveable { mutableStateOf("") }
    val terms = remember(topicText) { topicText.split(Regex("[,，、；;\\n]")).map { it.trim() }.filter { it.isNotEmpty() }.distinct() }
    var retry by remember { mutableIntStateOf(0) }
    var catalog by remember(api, query, page, retry) { mutableStateOf<MapCatalog?>(null) }
    var message by remember { mutableStateOf("") }
    val focus = LocalFocusManager.current
    LaunchedEffect(api, query, page, retry) {
        message = ""
        try {
            val fresh = api.catalog(page, query)
            if (edition.isNotEmpty() && edition != fresh.edition) {
                selected = arrayListOf()
                message = "作品版本已变化，请重新选择章节。"
            }
            edition = fresh.edition
            catalog = fresh
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.message ?: "章节读取失败" }
    }
    val list = rememberLazyListState()
    LaunchedEffect(page, query) { list.scrollToItem(0) }
    Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding().padding(horizontal = 16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = back) { Text("返回") }
            Text("读书思维导图", style = MaterialTheme.typography.titleLarge)
        }
        catalog?.let { Text(it.title, style = MaterialTheme.typography.titleSmall, maxLines = 1) }
        OutlinedTextField(query, { query = it; page = 1 }, singleLine = true, label = { Text("筛选章节") },
            modifier = Modifier.fillMaxWidth().testTag("map_query"))
        OutlinedTextField(topicText, { topicText = it }, singleLine = true, label = { Text("主题词（可选，逗号分隔）") },
            isError = terms.size > 8, modifier = Modifier.fillMaxWidth().testTag("map_topics"))
        if (terms.size > 8) Text("最多输入 8 个主题词", color = MaterialTheme.colorScheme.error)
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("已选 ${selected.size} / 24 章", Modifier.weight(1f))
            TextButton(onClick = { selected = arrayListOf() }, enabled = selected.isNotEmpty()) { Text("清空") }
            Button(enabled = catalog != null && selected.isNotEmpty() && terms.size <= 8, onClick = {
                focus.clearFocus()
                generate(MindMapSelection(edition, selected.toList(), terms))
            }) { Text("生成导图") }
        }
        if (message.isNotBlank()) Row(verticalAlignment = Alignment.CenterVertically) {
            Text(message, Modifier.weight(1f), color = MaterialTheme.colorScheme.error)
            TextButton(onClick = { retry++ }) { Text("刷新目录") }
        }
        val result = catalog
        if (result == null) {
            if (message.isEmpty()) Text("正在读取目录…")
        } else {
            if (result.choices.isEmpty()) Text("没有匹配的章节")
            LazyColumn(state = list, modifier = Modifier.weight(1f).fillMaxWidth().testTag("map_choices")) {
                items(result.choices, key = { it.url }) { chapter ->
                    val checked = chapter.url in selected
                    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp)
                        .toggleable(checked, enabled = checked || selected.size < 24, role = Role.Checkbox) {
                            selected = ArrayList(if (checked) selected - chapter.url else selected + chapter.url)
                        }, verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(checked, onCheckedChange = null)
                        Text("${chapter.index} · ${chapter.title}", Modifier.padding(start = 8.dp))
                    }
                }
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                TextButton(enabled = result.page > 1, onClick = { page = result.page - 1 }) { Text("上一页") }
                Text("${result.page} / ${maxOf(1, result.pages)} · 共 ${result.total} 章")
                TextButton(enabled = result.page < result.pages, onClick = { page = result.page + 1 }) { Text("下一页") }
            }
        }
    }
}

@Composable
private fun GraphView(map: BookMindMap, selectedId: String?, busy: Boolean, error: String, choose: () -> Unit,
                      open: (MapPassage) -> Unit) {
    var topics by rememberSaveable { mutableStateOf(false) }
    var outline by rememberSaveable { mutableStateOf(false) }
    var expanded by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    val groups = remember(map, topics) {
        if (topics) map.topics.map { topic ->
            MapGroup("topic:" + topic.label, topic.label, topic.passages.map { map.passages.getValue(it) })
        } else map.chapters.map { chapter ->
            MapGroup("chapter:" + chapter.url, chapter.title, chapter.passages.map { chapter to it })
        }
    }
    val list = rememberLazyListState()
    Column(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 16.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = choose) { Text("返回选章") }
            Text("读书思维导图", style = MaterialTheme.typography.titleLarge)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = !topics, onClick = { topics = false; list.requestScrollToItem(0) }, label = { Text("章节") })
            FilterChip(selected = topics, onClick = { topics = true; list.requestScrollToItem(0) }, label = { Text("主题") })
            FilterChip(selected = outline, onClick = { outline = !outline }, label = { Text("大纲列表") })
        }
        if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error,
            modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        if (busy) Text("正在核对原文…")
        LazyColumn(state = list, modifier = Modifier.fillMaxSize().testTag("mind_graph")) {
            item("root") {
                TreeRow(map.title, emptyList(), groups.isNotEmpty(), outline, heading = true)
            }
            groups.forEachIndexed { i, group ->
                val hasNext = i < groups.lastIndex
                val shown = group.key in expanded
                val branch = listOf(hasNext)
                val chapterCount = group.entries.map { it.first.url }.distinct().size
                val info = if (topics) "${chapterCount} 章 · ${group.entries.size} 段" else "${group.entries.size} 段"
                item(group.key) {
                    TreeRow("${group.label} · $info", branch, shown && group.entries.isNotEmpty(), outline,
                        expanded = shown.takeIf { group.entries.isNotEmpty() }, heading = true,
                        action = if (group.entries.isEmpty()) null else ({
                            expanded = ArrayList(if (shown) expanded - group.key else expanded + group.key)
                        }))
                }
                if (shown) items(group.entries.size, key = { group.key + "/" + group.entries[it].second.id }) { n ->
                    val (chapter, passage) = group.entries[n]
                    val caption = if (topics) chapter.title else passage.topics.joinToString("、")
                    TreeRow(passage.label, branch + (n < group.entries.lastIndex), false, outline, caption = caption,
                        selected = selectedId == passage.id, enabled = !busy, action = { open(passage) })
                }
            }
            if (groups.isEmpty()) item { Text(if (topics) "没有主题关联" else "所选章节没有可用段落") }
            items(map.unavailable) { Text("不可用：$it", Modifier.padding(vertical = 6.dp)) }
        }
    }
}

private data class MapGroup(val key: String, val label: String, val entries: List<Pair<MapChapter, MapPassage>>)

// Each flag represents a visible ancestor lane and whether it continues to a sibling.
// Draw through the full measured row height so branches stay joined when text wraps.
@Composable
private fun TreeRow(text: String, branch: List<Boolean>, children: Boolean, outline: Boolean,
                    caption: String = "", expanded: Boolean? = null, selected: Boolean = false,
                    enabled: Boolean = true, heading: Boolean = false, action: (() -> Unit)? = null) {
    val ink = MaterialTheme.colorScheme.primary
    val depth = branch.size
    val description = expanded?.let { if (it) "已展开" else "已折叠" }
    val node = Modifier.fillMaxWidth().heightIn(min = 48.dp).drawBehind {
        if (outline) return@drawBehind
        val step = 18.dp.toPx()
        fun x(lane: Int): Float {
            val pos = (lane + .5f) * step
            return if (layoutDirection == LayoutDirection.Ltr) pos else size.width - pos
        }
        fun line(x1: Float, y1: Float, x2: Float, y2: Float) =
            drawLine(ink, Offset(x1, y1), Offset(x2, y2), strokeWidth = 1.5.dp.toPx())
        val mid = size.height / 2
        branch.forEachIndexed { i, continues ->
            if (continues) line(x(i), 0f, x(i), size.height)
            else if (i == depth - 1) line(x(i), 0f, x(i), mid)
        }
        if (depth > 0) line(x(depth - 1), mid, x(depth), mid)
        if (children) line(x(depth), mid, x(depth), size.height)
        drawCircle(ink, 3.dp.toPx(), Offset(x(depth), mid))
    }.semantics(mergeDescendants = true) {
        if (heading) heading()
        if (description != null) stateDescription = description
        if (action != null && expanded == null) this.selected = selected
    }
    Column(node.then(if (action == null) Modifier else Modifier.clickable(enabled = enabled, role = Role.Button,
        onClickLabel = if (expanded == null) "定位原文" else if (expanded) "折叠" else "展开", onClick = action))
        .padding(start = if (outline) (depth * 12).dp else ((depth + 1) * 18).dp, top = 6.dp, bottom = 6.dp),
        verticalArrangement = Arrangement.Center) {
        val indicator = expanded?.let { if (it) "▾ " else "▸ " }.orEmpty()
        Text(indicator + text, style = if (heading) MaterialTheme.typography.titleSmall else MaterialTheme.typography.bodyMedium,
            color = if (selected) ink else MaterialTheme.colorScheme.onSurface)
        if (caption.isNotEmpty()) Text(caption, style = MaterialTheme.typography.labelSmall)
    }
}
