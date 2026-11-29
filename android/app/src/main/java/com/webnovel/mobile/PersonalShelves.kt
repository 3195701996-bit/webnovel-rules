package com.webnovel.mobile

import android.net.Uri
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
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

internal fun shelfNovel(title: String, key: String = "", source: String = "", url: String = "") =
    JSONObject().put("kind", "novel").put("key", key).put("title", title)
        .put("source", source).put("url", url).toString()

internal fun shelfManga(title: String, source: String, key: String, local: Boolean) =
    JSONObject().put("kind", "manga").put("title", title).put("source", source)
        .put("key", key).put("local", local).toString()

private fun HttpText.shelfResponse(): JSONObject {
    val data = runCatching { JSONObject(body) }.getOrNull()
    if (!ok || data == null) error(data?.optString("error")?.ifBlank { null } ?: "读取分组失败（HTTP $code）")
    return data
}

private fun JSONArray.objects() = (0 until length()).map { getJSONObject(it) }

@Composable
internal fun PersonalShelves(gateway: MangaSearchGateway, ep: EngineEndpoint, itemJson: String,
                            open: (Dest) -> Unit, close: () -> Unit) {
    val target = remember(itemJson) { itemJson.takeIf { it.isNotEmpty() }?.let(::JSONObject) }
    var gid by rememberSaveable(itemJson) { mutableStateOf("") }
    fun back() { if (gid.isNotEmpty()) gid = "" else close() }
    BackHandler(enabled = gid.isNotEmpty()) { back() }
    val activeGroup = gid
    key(activeGroup, itemJson) {
        val scope = rememberCoroutineScope()
        var refresh by remember { mutableIntStateOf(0) }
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
        val rows = remember(payload) { payload?.optJSONArray(if (activeGroup.isEmpty()) "groups" else "entries")?.objects().orEmpty() }
        LaunchedEffect(ep, refresh, query, requestedPage) {
            loading = true; problem = ""
            val path = if (activeGroup.isNotEmpty()) "/api/shelves/${Uri.encode(activeGroup)}?q=${Uri.encode(query)}&page=$requestedPage"
                else if (target == null) "/api/shelves"
                else "/api/shelves?" + listOf("kind","key","source","url").joinToString("&") {
                    it + "=" + Uri.encode(target.optString(it))
                }
            try { payload = gateway.httpText(ep.port, path).shelfResponse() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { problem = e.message ?: "读取失败" }
            finally { loading = false }
        }
        val ready = !loading && !saving && problem.isEmpty()
        fun change(op: String, id: String = activeGroup, work: JSONObject? = null) {
            if (saving) return
            val body = JSONObject().put("op", op).put("id", id)
                .put("item", work)
                .put("revision", group?.optLong("revision")?.takeIf { op == "rename" || op == "delete" })
                .put("name", name.trim().takeIf { op == "create" || op == "rename" })
            saving = true
            scope.launch {
                try {
                    gateway.httpPost(ep.port, "/api/shelves", body.toString()).shelfResponse()
                    undo = if (activeGroup.isNotEmpty() && op == "remove") work.toString() else ""
                    message = when (op) {
                        "add" -> "已加入分组"; "remove" -> "已移出分组"; "rename" -> "已更新名称"; else -> "分组已就绪"
                    }
                    editor = ""; name = ""
                    if (op == "delete") gid = "" else refresh++
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { editor = ""; problem = e.message ?: "保存失败" }
                finally { saving = false }
            }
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
            AlertDialog(onDismissRequest = { if (!saving) remote = null }, title = { Text(item.getString("title")) },
                text = { Text("书源：${item.optString("source")}。这本小说还没有本地目录。") },
                confirmButton = { TextButton(enabled = !saving, onClick = {
                    saving = true
                    scope.launch {
                        try {
                            val b = JSONObject().put("source_uid", item.getString("source")).put("book_url", item.getString("url"))
                            gateway.httpPost(ep.port, "/api/tasks", b.toString()).shelfResponse()
                            message = "已提交下载，可在下载页查看进度。"; remote = null; refresh++
                        } catch (e: CancellationException) { throw e }
                        catch (e: Exception) { remote = null; problem = e.message ?: "提交失败" }
                        finally { saving = false }
                    }
                }) { Text("下载到书库") } }, dismissButton = { TextButton(onClick = { remote = null }) { Text("返回") } })
        }
        val title = when { target != null -> "保存到书架分组"; activeGroup.isEmpty() -> "书架分组"; else -> group?.optString("name") ?: "分组作品" }
        LazyColumn(Modifier.fillMaxSize().safeDrawingPadding().testTag("personal_shelves"),
            contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { back() }) { Text("← 返回") }
                    Text(title, style = MaterialTheme.typography.headlineSmall)
                }
                if (target != null) Text(target.optString("title"), style = MaterialTheme.typography.titleMedium)
                if (activeGroup.isEmpty()) {
                    TextButton(onClick = { name = ""; editor = "create" }, enabled = ready) { Text("新建分组") }
                } else {
                    if (group?.optBoolean("builtin") == false) Row {
                        TextButton(enabled = ready, onClick = { name = group.getString("name"); editor = "rename" }) { Text("重命名") }
                        TextButton(enabled = ready, onClick = { editor = "delete" }) { Text("删除分组") }
                    }
                    OutlinedTextField(query, { query = it; requestedPage = 1 }, label = { Text("在分组中查找") },
                        singleLine = true, modifier = Modifier.fillMaxWidth())
                }
                if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (problem.isNotEmpty()) {
                    Text(problem, color = MaterialTheme.colorScheme.error)
                    TextButton(onClick = { refresh++ }) { Text("刷新") }
                } else if (message.isNotEmpty()) Text(message)
                if (undo.isNotEmpty()) TextButton(enabled = ready, onClick = { change("add", work = JSONObject(undo)) }) { Text("撤销移出") }
                if (ready && activeGroup.isNotEmpty() && rows.isEmpty()) Text(if (query.isEmpty()) "分组为空，可在作品详情中加入。" else "没有匹配的作品")
            }
            items(rows, key = { if (activeGroup.isEmpty()) it.getString("id") else
                JSONArray().put(it.getString("kind")).put(it.optString("source")).put(it.getString("key")).toString() }) { row ->
                if (activeGroup.isEmpty()) {
                    val id = row.getString("id")
                    val label = row.getString("name")
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        if (target == null) {
                            TextButton(enabled = ready, onClick = { gid = id }, modifier = Modifier.weight(1f)) { Text(label) }
                            Text("${row.getInt("count")} 部")
                        } else {
                            Text(label, modifier = Modifier.weight(1f))
                            val included = row.getBoolean("contains")
                            FilterChip(selected = included, enabled = ready,
                                onClick = { change(if (included) "remove" else "add", id, target) },
                                label = { Text(if (included) "已加入" else "加入") }, modifier = Modifier.testTag("shelf_toggle_$id"))
                        }
                    }
                } else {
                    val manga = row.getString("kind") == "manga"
                    val cached = row.optBoolean("cached")
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        TextButton(enabled = ready && (manga || cached || row.has("url")), modifier = Modifier.weight(1f),
                            onClick = {
                                if (manga) open(Dest.MangaDetail(row.getString("source"), row.getString("key"), row.getBoolean("local")))
                                else if (cached) open(Dest.Detail(row.getString("key"))) else remote = row
                            }) {
                            Column(Modifier.fillMaxWidth()) {
                                Text(row.getString("title"))
                                Text(if (manga) (if (row.optBoolean("local")) "漫画 · 本地目录" else "漫画")
                                    else if (!cached && !row.has("url")) "本地文件已移除" else "小说", style = MaterialTheme.typography.labelSmall)
                            }
                        }
                        TextButton(enabled = ready, onClick = { change("remove", work = row) }) { Text("移出") }
                    }
                }
                HorizontalDivider()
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
