package com.webnovel.mobile

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private fun JSONObject.withShelfMetadata(author: String, tags: List<String>): String {
    if (author.isNotBlank()) put("author", author.trim())
    if (tags.isNotEmpty()) put("tags", JSONArray(tags))
    return toString()
}

internal fun shelfNovel(title: String, key: String = "", source: String = "", url: String = "",
                       author: String = "", tags: List<String> = emptyList()) =
    JSONObject().put("kind", "novel").put("key", key).put("title", title)
        .put("source", source).put("url", url).withShelfMetadata(author, tags)

internal fun shelfManga(title: String, source: String, key: String, local: Boolean,
                       author: String = "", tags: List<String> = emptyList()) =
    JSONObject().put("kind", "manga").put("title", title).put("source", source)
        .put("key", key).put("local", local).withShelfMetadata(author, tags)

internal fun HttpText.shelfResponse(action: String = "读取分组"): JSONObject {
    val data = runCatching { JSONObject(body) }.getOrNull()
    if (!ok || data == null) error(data?.optString("error")?.ifBlank { null } ?: "${action}失败（HTTP $code）")
    return data
}

internal fun JSONArray.shelfObjects() = (0 until length()).map { getJSONObject(it) }

internal fun shelfEntryKey(work: JSONObject): String = JSONArray()
    .put(work.getString("kind")).put(work.optString("source")).put(work.getString("key")).toString()

private fun JSONObject.canOpenShelfWork() = optString("kind") == "manga" ||
    optBoolean("cached") || optString("url").isNotBlank()

internal fun openShelfWork(work: JSONObject, open: (Dest) -> Unit, remote: (JSONObject) -> Unit) {
    when {
        work.getString("kind") == "manga" -> open(Dest.MangaDetail(work.getString("source"),
            work.getString("key"), work.optBoolean("local")))
        work.optBoolean("cached") -> open(Dest.Detail(work.getString("key")))
        work.optString("url").isNotBlank() -> remote(work)
    }
}

@Composable
internal fun ShelfWorkButton(work: JSONObject, enabled: Boolean, modifier: Modifier, onClick: () -> Unit) {
    val kind = when {
        work.getString("kind") == "manga" -> if (work.optBoolean("local")) "漫画 · 本地目录" else "漫画"
        !work.canOpenShelfWork() -> "小说 · 本地文件已移除"
        !work.optBoolean("cached") -> "小说 · 书源详情"
        else -> "小说"
    }
    val details = listOfNotNull(kind, work.optString("author").takeIf { it.isNotBlank() },
        shelfStatuses[work.optString("status")], work.optString("source").takeIf { it.isNotBlank() }).joinToString(" · ")
    TextButton(enabled = enabled && work.canOpenShelfWork(), modifier = modifier, onClick = onClick) {
        Column(Modifier.fillMaxWidth()) {
            Text(work.getString("title"))
            Text(details, style = MaterialTheme.typography.labelSmall)
            val tags = work.bookTags()
            if (tags.isNotEmpty()) Text(tags.joinToString(" / "), maxLines = 2,
                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis, style = MaterialTheme.typography.labelSmall)
        }
    }
}

internal val remoteNovelSaver = Saver<JSONObject?, String>(
    save = { it?.toString() }, restore = { JSONObject(it) },
)

@Composable
internal fun DownloadRemoteNovelDialog(gateway: MangaSearchGateway, ep: EngineEndpoint, item: JSONObject,
                                      open: (Dest) -> Unit, close: () -> Unit, queued: () -> Unit) {
    val scope = rememberCoroutineScope()
    var sending by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val editionSource = item.optString("source")
    val editionUrl = item.optString("url")
    var preview by rememberSaveable(editionSource, editionUrl) { mutableStateOf("") }
    val initialWork = remember(item) { item.shelfAdvisoryWork() }
    var latestTopics by rememberSaveable(editionSource, editionUrl) { mutableStateOf<String?>(null) }
    val work = remember(initialWork, latestTopics) {
        latestTopics?.let { initialWork?.withDetail(JSONObject(it)) } ?: initialWork
    }
    var lookingUp by remember(item) { mutableStateOf(false) }
    var migratePosition by rememberSaveable(editionSource, editionUrl) { mutableStateOf(false) }
    var showCatalog by rememberSaveable(editionSource, editionUrl) { mutableStateOf(false) }
    if (showCatalog) {
        SearchNovelCatalogDialog(gateway, ep, editionSource, editionUrl, item.getString("title"),
            onShelf = { key -> showCatalog = false; open(Dest.Detail(key)) },
            onClose = { showCatalog = false }, startMigration = migratePosition)
        return
    }
    AlertDialog(onDismissRequest = { if (!sending) close() },
        title = { Text(item.getString("title")) },
        text = { Column(Modifier.verticalScroll(rememberScrollState())) {
            Text("书源：$editionSource")
            TextButton(enabled = !sending, onClick = { migratePosition = false; showCatalog = true }) { Text("查看完整目录") }
            TextButton(enabled = !sending, onClick = { migratePosition = true; showCatalog = true }) { Text("从其他版本迁入阅读位置") }
            AdvisoryDetail(gateway, ep, work)
            TextButton(modifier = Modifier.testTag("edition_entry"), enabled = !sending, onClick = {
                open(Dest.EditionLinks(EditionRef.from(item).json().toString()))
            }) { Text("作品版本") }
            if (preview.isNotEmpty()) Text(preview, maxLines = 8, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
            if (preview.isEmpty()) TextButton(enabled = !lookingUp, onClick = {
                lookingUp = true
                scope.launch {
                    try {
                        val body = JSONObject().put("source_uid", item.getString("source")).put("book_url", item.getString("url"))
                        val result = gateway.httpPost(ep.port, "/api/search-detail", body.toString()).shelfResponse()
                        initialWork?.withDetail(result)?.let { latest ->
                            latestTopics = JSONObject().put("content_topics", latest.evidence.topicJson()).toString()
                        }
                        preview = listOf(result.optString("last_chapter"), result.optString("intro"))
                            .filter { it.isNotBlank() }.joinToString("\n").ifEmpty { "来源未提供简介" }
                        error = ""
                    } catch (cancelled: CancellationException) { throw cancelled }
                    catch (failure: Exception) { error = failure.message ?: "简介读取失败" }
                    finally { lookingUp = false }
                }
            }) { Text(if (lookingUp) "正在读取…" else "查看作品简介") }
            if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
        } },
        confirmButton = { TextButton(enabled = !sending, onClick = {
            sending = true
            scope.launch {
                try {
                    val body = JSONObject().put("source_uid", item.getString("source")).put("book_url", item.getString("url"))
                    gateway.httpPost(ep.port, "/api/tasks", body.toString()).shelfResponse()
                    queued()
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (failure: Exception) { error = failure.message ?: "提交下载失败" }
                finally { sending = false }
            }
        }) { Text(if (sending) "正在提交…" else "下载到书库") } },
        dismissButton = { TextButton(enabled = !sending, onClick = close) { Text("返回") } })
}

@Composable
private fun ShelfMoveHandle(index: Int, offset: Int, count: Int, state: LazyListState, enabled: Boolean,
                            onTarget: (Int?) -> Unit, onMove: (Int) -> Unit, onChoose: () -> Unit) {
    val move by rememberUpdatedState(onMove)
    val target by rememberUpdatedState(onTarget)
    val drag = Modifier.pointerInput(index, offset, count, enabled) {
        if (!enabled) return@pointerInput
        var y = 0f
        var destination = index
        detectDragGesturesAfterLongPress(onDragStart = {
            val item = state.layoutInfo.visibleItemsInfo.firstOrNull { it.index == index + 1 }
            y = (item?.offset ?: 0) + (item?.size ?: 0) / 2f
            destination = index
            target(index)
        }, onDrag = { change, delta ->
            change.consume()
            y += delta.y
            val closest = state.layoutInfo.visibleItemsInfo.filter { it.index in 1..count }
                .minByOrNull { kotlin.math.abs(it.offset + it.size / 2f - y) }
            if (closest != null) destination = closest.index - 1
            target(destination)
        }, onDragCancel = { target(null) }, onDragEnd = {
            target(null)
            if (destination != index) move(offset + destination + 1)
        })
    }
    Box(drag.testTag("shelf_move_handle_" + (offset + index + 1))) {
        TextButton(enabled = enabled, onClick = onChoose) { Text("第 ${offset + index + 1} 位") }
    }
}

@Composable
internal fun PersonalShelves(gateway: MangaSearchGateway, ep: EngineEndpoint, itemJson: String,
                            open: (Dest) -> Unit, close: () -> Unit, initialGroup: String = "") {
    val target = remember(itemJson) { itemJson.takeIf { it.isNotEmpty() }?.let(::JSONObject) }
    var gid by rememberSaveable(itemJson, initialGroup) { mutableStateOf(initialGroup) }
    fun back() { if (gid.isNotEmpty() && initialGroup.isEmpty()) gid = "" else close() }
    BackHandler(enabled = gid.isNotEmpty()) { back() }
    val activeGroup = gid
    key(activeGroup, itemJson) {
        val scope = rememberCoroutineScope()
        var refresh by remember { mutableIntStateOf(0) }
        val listState = rememberLazyListState()
        var showHidden by rememberSaveable { mutableStateOf(false) }
        var arranging by rememberSaveable { mutableStateOf(false) }
        var dragTarget by remember { mutableStateOf<Int?>(null) }
        var picked by remember { mutableStateOf<JSONObject?>(null) }
        var moving by rememberSaveable { mutableStateOf("") }
        var position by rememberSaveable { mutableStateOf("") }
        var undoPosition by rememberSaveable { mutableIntStateOf(0) }
        var requestedPage by rememberSaveable { mutableIntStateOf(1) }
        var query by rememberSaveable { mutableStateOf("") }
        var loading by remember { mutableStateOf(true) }
        var saving by remember { mutableStateOf(false) }
        var problem by remember { mutableStateOf("") }
        var message by remember { mutableStateOf("") }
        var payload by remember { mutableStateOf<JSONObject?>(null) }
        var editor by rememberSaveable { mutableStateOf("") }
        var name by rememberSaveable { mutableStateOf("") }
        var undo by rememberSaveable { mutableStateOf("") }
        var remote by remember { mutableStateOf<JSONObject?>(null) }
        val group = payload?.optJSONObject("group")
        val smartRule = group?.optJSONObject("rule")
        val rows = remember(payload) { payload?.optJSONArray(if (activeGroup.isEmpty()) "groups" else "entries")?.shelfObjects().orEmpty() }
        val works = remember(rows) { rows.associateWith { it.shelfAdvisoryWork() } }
        val readings = rememberAdvisories(gateway, ep, works.values.filterNotNull())
        LaunchedEffect(ep, refresh, query, requestedPage, showHidden) {
            loading = true; problem = ""; picked = null
            val path = if (activeGroup.isNotEmpty()) "/api/shelves/${Uri.encode(activeGroup)}?q=${Uri.encode(query)}&page=$requestedPage"
                else if (target == null) "/api/shelves?include_hidden=" + if (showHidden) "1" else "0"
                else "/api/shelves?" + listOf("kind","key","source","url").joinToString("&") {
                    it + "=" + Uri.encode(target.optString(it))
                } + "&include_hidden=" + if (showHidden) "1" else "0"
            try { payload = gateway.httpText(ep.port, path).shelfResponse() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { problem = e.message ?: "读取失败" }
            finally { loading = false }
        }
        val ready = !loading && !saving && problem.isEmpty()
        fun change(op: String, id: String = activeGroup, work: JSONObject? = null, to: Int? = null) {
            if (saving) return
            val body = JSONObject().put("op", op).put("id", id)
                .put("item", work)
                .put("revision", group?.optLong("revision")?.takeIf { op in setOf("rename","delete","move","visibility") })
                .put("position", to)
                .put("hidden", group?.let { !it.optBoolean("hidden") }?.takeIf { op == "visibility" })
                .put("name", name.trim().takeIf { op == "create" || op == "rename" })
            saving = true
            scope.launch {
                try {
                    val result = gateway.httpPost(ep.port, "/api/shelves", body.toString()).shelfResponse()
                    undoPosition = result.optInt("removed_position")
                    moving = ""
                    undo = if (activeGroup.isNotEmpty() && op == "remove") work.toString() else ""
                    message = when (op) {
                        "add" -> "已加入分组"; "remove" -> "已移出分组"; "rename" -> "已更新名称"; "move" -> "已移动到第 ${to} 位"
                        "visibility" -> if (body.getBoolean("hidden")) "已隐藏，可在分组列表中找回" else "已恢复分组显示"
                        else -> "分组已就绪"
                    }
                    editor = ""; name = ""
                    if (op == "delete") back() else refresh++
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { editor = ""; problem = e.message ?: "保存失败" }
                finally { saving = false }
            }
        }
        fun openWork(work: JSONObject) = openShelfWork(work, open) { remote = it }
        fun drawBook() {
            if (!ready) return
            saving = true
            val filter = query
            scope.launch {
                try {
                    val result = gateway.httpText(ep.port, "/api/shelves/${Uri.encode(activeGroup)}/pick?q=${Uri.encode(filter)}").shelfResponse()
                    if (filter == query) {
                        picked = result.optJSONObject("entry")
                        if (picked == null) message = "没有匹配的作品"
                    }
                } catch (cancelled: CancellationException) { throw cancelled }
                catch (e: Exception) { problem = e.message ?: "抽取失败" }
                finally { saving = false }
            }
        }
        picked?.let { work ->
            val canOpen = work.canOpenShelfWork()
            AlertDialog(onDismissRequest = { picked = null }, title = { Text(work.getString("title")) },
                text = if (canOpen) null else ({ Text("本地文件已移除") }),
                confirmButton = { if (canOpen) TextButton(onClick = { picked = null; openWork(work) }) { Text("打开作品") } },
                dismissButton = { TextButton(onClick = { picked = null }) { Text("返回分组") } })
        }
        if (moving.isNotEmpty()) {
            val work = remember(moving) { JSONObject(moving) }
            val to = position.toIntOrNull()
            val count = group?.optInt("count") ?: 0
            AlertDialog(onDismissRequest = { moving = "" }, title = { Text("移动「${work.getString("title")}」") },
                text = { OutlinedTextField(position, { position = it }, label = { Text("移到第几位（1–$count）") },
                    singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number)) },
                confirmButton = { TextButton(enabled = ready && to != null && to in 1..count,
                    onClick = { moving = ""; change("move", work = work, to = to) }) { Text("移动") } },
                dismissButton = { TextButton(onClick = { moving = "" }) { Text("取消") } })
        }
        if (editor.isNotEmpty()) {
            val deleting = editor == "delete"
            AlertDialog(onDismissRequest = { if (!saving) editor = "" },
                title = { Text(when (editor) { "delete" -> "删除「${group?.optString("name")}」分组？"; "rename" -> "重命名"; else -> "新建分组" }) },
                text = {
                    if (deleting) Text("分组中 ${group?.optInt("count")} 部作品的下载和阅读记录将保留。")
                    else OutlinedTextField(name, { name = it }, label = { Text("分组名称") }, singleLine = true)
                },
                confirmButton = { TextButton(onClick = { change(editor) }, enabled = !saving && (deleting || name.isNotBlank())) {
                    Text(if (deleting) "删除分组" else "保存名称")
                } }, dismissButton = { TextButton(onClick = { editor = "" }, enabled = !saving) { Text("取消") } })
        }
        remote?.let { item ->
            DownloadRemoteNovelDialog(gateway, ep, item, open = open, close = { remote = null }, queued = {
                remote = null; message = "已提交下载，可在下载页查看进度。"; refresh++
            })
        }
        val title = when { target != null -> "保存到书架分组"; activeGroup.isEmpty() -> "书架分组"; else -> group?.optString("name") ?: "分组作品" }
        LazyColumn(Modifier.fillMaxSize().safeDrawingPadding().testTag("personal_shelves"),
            state = listState, contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { back() }) { Text("← 返回") }
                    Text(title, style = MaterialTheme.typography.headlineSmall)
                }
                if (target != null) Text(target.optString("title"), style = MaterialTheme.typography.titleMedium)
                if (activeGroup.isEmpty()) {
                    @OptIn(ExperimentalLayoutApi::class)
                    FlowRow {
                        if (target == null) {
                            TextButton(onClick = { open(Dest.SavedSearches) }) { Text("已保存的搜索") }
                            TextButton(onClick = { open(Dest.Rss) }, modifier = Modifier.testTag("rss_open")) { Text("RSS 订阅") }
                        }
                        TextButton(onClick = { name = ""; editor = "create" }, enabled = ready) { Text("新建分组") }
                        if ((payload?.optInt("hidden_count") ?: 0) > 0 || showHidden)
                            TextButton(enabled = ready, onClick = { showHidden = !showHidden }) {
                                Text(if (showHidden) "收起隐藏分组" else "查看隐藏分组")
                            }
                    }
                } else {
                    AdvisoryPreferencesButton(gateway, ep, readings)
                    if (smartRule != null) {
                        Text("智能分组 · " + ShelfRule(smartRule).summary(), style = MaterialTheme.typography.bodyMedium)
                        TextButton(enabled = ready, onClick = { open(Dest.ShelfSearch(group.toString())) }) { Text("编辑规则") }
                    }
                    if (group?.optBoolean("builtin") == false) Row {
                        TextButton(enabled = ready, onClick = { name = group.getString("name"); editor = "rename" }) { Text("重命名") }
                        TextButton(enabled = ready, onClick = { editor = "delete" }) { Text("删除分组") }
                    }
                    Row {
                        if ((payload?.optInt("total") ?: 0) > 0)
                            TextButton(enabled = ready, onClick = { drawBook() }) { Text("随机选一本") }
                        if (group != null) TextButton(enabled = ready, onClick = { change("visibility") }) {
                            Text(if (group.optBoolean("hidden")) "恢复分组显示" else "隐藏分组")
                        }
                        if (smartRule == null && query.isEmpty() && (group?.optInt("count") ?: 0) > 1)
                            TextButton(enabled = ready, onClick = { arranging = !arranging }) { Text(if (arranging) "完成排列" else "排列作品") }
                    }
                    OutlinedTextField(query, { query = it; requestedPage = 1; arranging = false }, label = { Text("在分组中查找") },
                        singleLine = true, modifier = Modifier.fillMaxWidth())
                }
                if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (problem.isNotEmpty()) {
                    Text(problem, color = MaterialTheme.colorScheme.error)
                    TextButton(onClick = { refresh++ }) { Text("刷新") }
                } else if (message.isNotEmpty()) Text(message)
                if (smartRule == null && undo.isNotEmpty()) TextButton(enabled = ready, onClick = { change("add", work = JSONObject(undo), to = undoPosition.takeIf { it > 0 }) }) { Text("撤销移出") }
                if (ready && activeGroup.isNotEmpty() && rows.isEmpty()) Text(when {
                    query.isNotEmpty() -> "没有匹配的作品"
                    smartRule != null -> "暂无符合规则的作品，可编辑规则调整范围。"
                    else -> "分组为空，可在作品详情中加入。"
                })
            }
            itemsIndexed(rows, key = { _, work -> if (activeGroup.isEmpty()) work.getString("id") else
                shelfEntryKey(work) }) { index, row ->
                if (activeGroup.isEmpty()) {
                    val id = row.getString("id")
                    val label = row.getString("name")
                    val smart = row.optJSONObject("rule") != null
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (target == null) {
                            TextButton(enabled = ready, onClick = { gid = id }, modifier = Modifier.weight(1f)) { Text(label) }
                            Text(listOfNotNull("已隐藏".takeIf { row.optBoolean("hidden") }, "智能分组".takeIf { smart },
                                "${row.getInt("count")} 部").joinToString(" · "))
                        } else {
                            Text(label, modifier = Modifier.weight(1f))
                            val included = row.optBoolean("contains")
                            if (smart) Text(if (included) "智能分组 · 已按规则收录" else "智能分组 · 未匹配",
                                modifier = Modifier.testTag("shelf_auto_$id"))
                            else FilterChip(selected = included, enabled = ready,
                                onClick = { change(if (included) "remove" else "add", id, target) },
                                label = { Text(if (included) "已加入" else "加入") }, modifier = Modifier.testTag("shelf_toggle_$id"))
                        }
                    }
                } else {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        ShelfWorkButton(row, ready, Modifier.weight(1f)) { openWork(row) }
                        if (smartRule == null && arranging) {
                            val offset = payload?.optInt("offset") ?: 0
                            ShelfMoveHandle(index, offset, rows.size, listState, ready, { dragTarget = it },
                                { change("move", work = row, to = it) }, {
                                    position = (offset + index + 1).toString(); moving = row.toString()
                                })
                        } else if (smartRule == null) TextButton(enabled = ready, onClick = { change("remove", work = row) }) { Text("移出") }
                    }
                }
                AdvisoryStatus(readings, works[row])
                if (arranging && dragTarget == index) HorizontalDivider(thickness = 3.dp, color = MaterialTheme.colorScheme.primary)
                else HorizontalDivider()
            }
            val pages = payload?.optInt("pages", 1) ?: 1
            val page = payload?.optInt("page", 1) ?: 1
            if (activeGroup.isNotEmpty() && pages > 1) item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(enabled = ready && page > 1, onClick = { requestedPage = page-1 }) { Text("上一页") }
                    Text("$page / $pages")
                    TextButton(enabled = ready && page < pages, onClick = { requestedPage = page+1 }) { Text("下一页") }
                }
            }
        }
    }
}
