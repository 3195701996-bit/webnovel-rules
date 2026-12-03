package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun EditionLinksScreen(gateway: MangaSearchGateway, ep: EngineEndpoint, itemJson: String,
                               open: (Dest) -> Unit, back: () -> Unit) = key(ep, itemJson) {
    val anchor = remember { EditionRef.from(JSONObject(itemJson)) }
    val api = remember(gateway, ep) { EditionApi(gateway, ep.port) }
    var refresh by remember { mutableIntStateOf(0) }
    var group by remember(refresh) { mutableStateOf<EditionGroup?>(null) }
    var loadError by remember(refresh) { mutableStateOf("") }
    var notice by remember { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }
    var picker by rememberSaveable { mutableStateOf(false) }
    var editing by remember { mutableStateOf<EditionMember?>(null) }
    var unlinking by remember { mutableStateOf<EditionMember?>(null) }
    var remote by rememberSaveable(stateSaver = remoteNovelSaver) { mutableStateOf<JSONObject?>(null) }
    val scope = rememberCoroutineScope()

    LaunchedEffect(api, refresh) {
        try { group = api.group(anchor) }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) { loadError = failure.message ?: "读取失败" }
    }

    fun change(member: EditionMember, operation: EditionChange) {
        val snapshot = group ?: return
        if (saving) return
        saving = true
        notice = ""
        picker = false
        editing = null
        unlinking = null
        scope.launch {
            try { group = api.change(anchor, member, snapshot.revision, operation) }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) {
                notice = failure.message ?: "更新失败，请重试"
                // A stale write or an interrupted response requires a fresh anchor snapshot.
                refresh++
            } finally { saving = false }
        }
    }

    var coverage by rememberSaveable { mutableStateOf(false) }
    val loaded = group
    val captions = remember(loaded) { editionCaptions(loaded?.editions.orEmpty().associate { it.work to it.label }) }
    BackHandler(enabled = saving) {}
    if (coverage) IssueCoverageScreen(gateway, ep.port, anchor, open) { coverage = false; refresh++ }
    else Column(Modifier.fillMaxSize().safeDrawingPadding()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(enabled = !saving, onClick = back) { Text("← 返回") }
            Text("作品版本", style = MaterialTheme.typography.titleLarge)
        }
        if (notice.isNotEmpty()) Text(notice, Modifier.padding(horizontal = 16.dp))
        when {
            loadError.isNotEmpty() -> Column(Modifier.padding(16.dp)) {
                Text(loadError, color = MaterialTheme.colorScheme.error)
                TextButton(onClick = { refresh++ }) { Text("重新读取版本") }
            }
            loaded == null -> LinearProgressIndicator(Modifier.fillMaxWidth())
            else -> {
                LazyColumn(Modifier.testTag("edition_members"), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    item {
                        OutlinedButton(enabled = !saving, onClick = { picker = true }, modifier = Modifier.testTag("edition_link")) { Text("关联版本") }
                    }
                    if (anchor.kind == "manga") item { OutlinedButton(enabled = !saving, onClick = { coverage = true }) { Text("收录期号") } }
                    items(loaded.editions, key = { it.work.json().toString() }) { row ->
                        EditionMemberCard(row, captions.getValue(row.work), enabled = !saving, linked = loaded.editions.size > 1,
                            own = { change(row, EditionChange.Own(!row.owned)) },
                            prefer = { change(row, if (row.preferred) EditionChange.ClearPreferred else EditionChange.Prefer) },
                            edit = { editing = row }, unlink = { unlinking = row },
                            open = { row.work.openDetail(open) { remote = it } })
                    }
                }
                if (picker) EditionPicker(gateway, ep, api, anchor.kind, loaded, close = { picker = false }) { other, revision ->
                    change(loaded.editions.single { it.current }, EditionChange.Link(other, revision))
                }
            }
        }
    }

    editing?.let { row ->
        var name by rememberSaveable(row) { mutableStateOf(row.label) }
        AlertDialog(onDismissRequest = { editing = null }, title = { Text("版本名称") },
            text = { Column {
                Text(row.work.displayTitle)
                Text(captions[row.work] ?: row.work.routeLabel, style = MaterialTheme.typography.bodySmall)
                OutlinedTextField(name, { name = it }, label = { Text("版本名称") },
                    supportingText = { Text("留空可清除名称") }, singleLine = true)
            } },
            confirmButton = { TextButton(onClick = { change(row, EditionChange.Label(name.trim())) }) { Text("保存") } },
            dismissButton = { TextButton(onClick = { editing = null }) { Text("取消") } })
    }
    unlinking?.let { row ->
        AlertDialog(onDismissRequest = { unlinking = null }, title = { Text("解除关联") },
            text = { Column {
                Text("将「${row.label.ifEmpty { row.work.displayTitle }}」从本组移出？")
                Text(captions[row.work] ?: row.work.routeLabel, style = MaterialTheme.typography.bodySmall)
            } },
            confirmButton = { TextButton(onClick = { change(row, EditionChange.Unlink) }) { Text("解除关联") } },
            dismissButton = { TextButton(onClick = { unlinking = null }) { Text("取消") } })
    }
    remote?.let { work ->
        DownloadRemoteNovelDialog(gateway, ep, work, open = { dest ->
            remote = null
            if (anchor.sameEdition(EditionRef.from(work))) refresh++ else open(dest)
        }, close = { remote = null }, queued = {
            remote = null
            notice = "已提交下载，可在下载页查看进度。"
            refresh++
        })
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun EditionMemberCard(row: EditionMember, caption: String, enabled: Boolean, linked: Boolean, own: () -> Unit,
                             prefer: () -> Unit, edit: () -> Unit, unlink: () -> Unit, open: () -> Unit) {
    OutlinedCard(Modifier.fillMaxWidth().testTag("edition_row")) {
        Column(Modifier.padding(12.dp)) {
            Text(row.label.ifEmpty { row.work.displayTitle }, style = MaterialTheme.typography.titleMedium)
            if (row.label.isNotEmpty() && row.label != row.work.displayTitle) Text(row.work.displayTitle)
            Text(listOfNotNull("当前版本".takeIf { row.current }, caption).joinToString(" · "),
                modifier = Modifier.testTag(row.work.identityTag),
                maxLines = 3, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(selected = row.owned, enabled = enabled, onClick = own, modifier = Modifier.testTag("edition_own"), label = { Text("已持有") })
                FilterChip(selected = row.preferred, enabled = enabled, onClick = prefer, modifier = Modifier.testTag("edition_prefer"), label = { Text("阅读副本") })
            }
            FlowRow {
                TextButton(enabled = enabled, onClick = edit, modifier = Modifier.testTag("edition_label")) { Text("版本名称") }
                TextButton(enabled = enabled && row.work.canOpen, onClick = open, modifier = Modifier.testTag("edition_open")) { Text("打开详情") }
                if (linked) TextButton(enabled = enabled, onClick = unlink, modifier = Modifier.testTag("edition_unlink")) { Text("解除关联") }
            }
        }
    }
}

@Composable
private fun EditionPicker(gateway: MangaSearchGateway, ep: EngineEndpoint, api: EditionApi, kind: String,
                          group: EditionGroup, close: () -> Unit, link: (EditionRef, String) -> Unit) {
    var query by rememberSaveable { mutableStateOf("") }
    var page by rememberSaveable { mutableIntStateOf(1) }
    var retry by remember { mutableIntStateOf(0) }
    var selected by remember { mutableStateOf<EditionRef?>(null) }
    var results by remember(query, page, retry) { mutableStateOf<List<EditionRef>?>(null) }
    var pages by remember(query, page, retry) { mutableIntStateOf(1) }
    var searchError by remember(query, page, retry) { mutableStateOf("") }
    var candidate by remember(selected, retry) { mutableStateOf<EditionGroup?>(null) }
    var candidateError by remember(selected, retry) { mutableStateOf("") }
    LaunchedEffect(query, page, retry) {
        try {
            if (query.isNotEmpty()) delay(220)
            val data = gateway.httpText(ep.port, ShelfRule(query, kind, "").searchPath(page)).shelfResponse("检索版本")
            pages = data.getInt("pages")
            results = data.getJSONArray("entries").shelfObjects().filter { it.optString("kind") == kind }
                .map(EditionRef::from).filterNot { ref -> group.editions.any { it.work.sameEdition(ref) } }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) { searchError = failure.message ?: "检索失败" }
    }
    LaunchedEffect(selected, retry) {
        val ref = selected ?: return@LaunchedEffect
        try { candidate = api.group(ref) }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) { candidateError = failure.message ?: "读取候选版本失败" }
    }
    val choice = selected
    val matches = results
    val captions = remember(matches) { editionCaptions(matches.orEmpty().associateWith { "" }) }
    val selectedGroup = candidate
    AlertDialog(onDismissRequest = close, title = { Text("关联版本") }, text = {
        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (choice == null) {
                OutlinedTextField(query, { query = it; page = 1 }, singleLine = true, modifier = Modifier.testTag("edition_query"), label = { Text("在书架中搜索") })
                if (searchError.isNotEmpty()) {
                    Text(searchError, color = MaterialTheme.colorScheme.error)
                    TextButton(onClick = { retry++ }) { Text("重试") }
                } else if (matches == null) LinearProgressIndicator(Modifier.fillMaxWidth())
                else if (matches.isEmpty()) Text("本页没有可关联的版本")
                LazyColumn(Modifier.weight(1f, fill = false)) {
                    items(matches.orEmpty()) { work ->
                        TextButton(onClick = { selected = work }, modifier = Modifier.fillMaxWidth().testTag("edition_candidate")) {
                            Column(Modifier.fillMaxWidth()) {
                                Text(work.displayTitle)
                                Text(captions.getValue(work), Modifier.testTag(work.identityTag), maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                }
                if (pages > 1 || page > 1) Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(enabled = page > 1, onClick = { page-- }) { Text("上一页") }
                    Text("$page / $pages")
                    TextButton(enabled = page < pages, onClick = { page++ }) { Text("下一页") }
                }
            } else {
                Text(choice.displayTitle)
                Text(captions[choice] ?: choice.routeLabel, style = MaterialTheme.typography.bodySmall)
                if (candidateError.isNotEmpty()) {
                    Text(candidateError, color = MaterialTheme.colorScheme.error)
                    TextButton(onClick = { retry++ }) { Text("重试") }
                } else if (selectedGroup == null) LinearProgressIndicator(Modifier.fillMaxWidth())
                else if (selectedGroup.editions.size > 1) Text("将合并该作品的 ${selectedGroup.editions.size} 个关联版本。")
            }
        }
    }, confirmButton = {
        if (choice != null) TextButton(modifier = Modifier.testTag("edition_confirm_link"), enabled = selectedGroup != null, onClick = {
            if (selectedGroup != null) link(choice, selectedGroup.revision)
        }) { Text("确认关联") }
    }, dismissButton = {
        TextButton(onClick = { if (choice != null) selected = null else close() }) { Text(if (choice != null) "重新选择" else "取消") }
    })
}
