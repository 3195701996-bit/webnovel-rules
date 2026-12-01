package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

internal data class NovelTextTarget(val paragraph: Int, val character: Int, val quote: String, val followReflow: Boolean = false)

internal fun HttpText.parsed(): JSONObject {
    val data = runCatching { JSONObject(body) }.getOrNull()
    if (!ok || data == null) error(data?.optString("error")?.ifBlank { null } ?: "请求失败（HTTP $code）")
    return data
}

private fun JSONObject.locations(): List<JSONObject> {
    val list = getJSONArray("items")
    return List(list.length()) { list.getJSONObject(it) }
}

@Composable
internal fun NovelLocationsDialog(
    gateway: EngineGateway, ep: EngineEndpoint, bookKey: String, visible: JSONObject?, hanMode: NovelHanMode,
    aliases: NovelAliases,
    onNotes: () -> Unit, onReferences: () -> Unit, onRead: (ChapterContent, NovelTextTarget) -> Unit, onClose: () -> Unit,
) {
    var input by rememberSaveable { mutableStateOf("") }
    var query by remember { mutableStateOf("") }
    var searchMode by remember { mutableStateOf(NovelHanMode.Original) }
    var searchAliases: NovelAliases by remember { mutableStateOf(NovelAliases()) }
    var cursor by remember { mutableStateOf("") }
    var scanned by remember { mutableIntStateOf(0) }
    var missing by remember { mutableIntStateOf(0) }
    var rows by remember { mutableStateOf(emptyList<JSONObject>()) }
    var message by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var choiceAnchor by remember { mutableStateOf<JSONObject?>(null) }
    var choiceCursor by remember { mutableStateOf("") }
    var choiceFor by remember { mutableStateOf("") }
    var editId by remember { mutableStateOf("") }
    var note by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()

    suspend fun bookmarks(prefix: String = "") {
        val data = gateway.httpText(ep.port, bookPath(bookKey, "/bookmarks")).parsed()
        editId = ""
        rows = data.locations()
        cursor = ""
        choiceCursor = ""
        choiceFor = ""
        message = prefix + if (rows.isEmpty()) "本书还没有书签" else "${rows.size} 枚书签"
    }
    fun perform(work: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch {
            try { work() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.message ?: "操作失败，请重试" }
            finally { busy = false }
        }
    }
    suspend fun save(a: JSONObject) {
        gateway.httpPost(ep.port, bookPath(bookKey, "/bookmarks"), JSONObject().put("anchor", a).toString()).parsed()
        bookmarks("已保存书签 · ")
    }
    suspend fun select(a: JSONObject, intent: String, continuation: String = "") {
        val body = JSONObject().put("anchor", a).put("read", intent == "read").put("cursor", continuation)
        val data = gateway.httpPost(ep.port, bookPath(bookKey, "/locations/resolve"), body.toString()).parsed()
        val choices = data.locations()
        val count = data.getInt("count")
        if (count != 1) {
            rows = if (continuation.isEmpty()) choices else rows + choices
            choiceAnchor = a
            choiceCursor = if (data.isNull("next")) "" else data.getString("next")
            choiceFor = intent
            cursor = ""
            message = "有 ${count} 处相同摘录，请核对上下文 · 已列出 ${rows.size} 处"
            return
        }
        val resolved = choices.single()
        if (intent == "save") save(resolved)
        else {
            val ch = EngineData.chapter(data.getJSONObject("chapter").toString()) ?: error("章节正文不可用")
            check(ch.downloaded && ch.index > 0 && ch.url.isNotBlank() && ch.revision.isNotBlank() &&
                (!a.has("url") || a.getString("url") == ch.url) &&
                (!resolved.has("url") || resolved.getString("url") == ch.url) &&
                (!resolved.has("revision") || resolved.getString("revision") == ch.revision)) {
                "章节内容或位置已变化，请重新查找"
            }
            val paragraph = resolved.getInt("paragraph")
            val start = resolved.getInt("start")
            val quote = resolved.getString("quote")
            val target = ch.verifiedExcerpt(paragraph, start, quote) ?: error("摘录位置已变化，请重新查找")
            onRead(ch, target)
        }
    }
    suspend fun search(append: Boolean) {
        if (!append) {
            rows = emptyList()
            choiceCursor = ""
            choiceFor = ""
            searchAliases = aliases
            query = searchAliases.searchQuery(input)
            searchMode = hanMode
            scanned = 0
            missing = 0
            cursor = ""
        }
        // A continuation belongs to the same query and display dictionary as its first page.
        do {
            val body = searchAliases.searchBody(query, cursor, searchMode)
            val response = if (body != null) {
                gateway.httpPost(ep.port, bookPath(bookKey, "/text-search"), body.toString())
            } else {
                val path = bookPath(bookKey, "/text-search?q=${Uri.encode(query)}&cursor=${Uri.encode(cursor)}&han=${searchMode.key}")
                gateway.httpText(ep.port, path)
            }
            val data = response.parsed()
            val batch = data.locations()
            rows = rows + batch
            scanned += data.getInt("searched")
            missing += data.getInt("missing")
            cursor = if (data.isNull("next")) "" else data.getString("next")
            message = "已列出 ${rows.size} 处 · 已检查 $scanned/${data.getInt("total")} 章" +
                if (missing > 0) "，其中 $missing 章缺少本地正文" else ""
            if (batch.isNotEmpty()) break
        } while (cursor.isNotEmpty())
    }

    LaunchedEffect(bookKey) { perform { bookmarks() } }
    AlertDialog(
        onDismissRequest = onClose, title = { Text("书签与正文查找") },
        text = {
            LazyColumn(modifier = Modifier.testTag("location_rows"), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                item {
                    OutlinedTextField(value = input, onValueChange = {
                        input = if (aliases.active.isEmpty()) it.take(240) else it
                    },
                        label = { Text(if (hanMode == NovelHanMode.Original) "查找已下载正文" else "按${hanMode.label}查找已下载正文") },
                        singleLine = true, modifier = Modifier.fillMaxWidth())
                    Row {
                        TextButton(onClick = onReferences) { Text("段落引用") }
                        TextButton(enabled = !busy && input.isNotBlank(), onClick = { perform { search(false) } }) { Text("查找") }
                        TextButton(enabled = !busy, onClick = { perform { bookmarks() } }) { Text("本书书签") }
                    }
                    TextButton(onClick = onNotes) { Text("本书笔记") }
                    TextButton(enabled = !busy && visible != null, onClick = { visible?.let { perform { save(it) } } }) {
                        Text("为当前段落加书签")
                    }
                    Text(if (busy) "正在读取…" else message, style = MaterialTheme.typography.bodySmall)
                }
                items(rows) { a ->
                    val loc = "${a.optInt("paragraph")}_${a.optInt("start")}"
                    HorizontalDivider()
                    Text("${a.getString("title")} · 第 ${a.getInt("paragraph") + 1} 段",
                        style = MaterialTheme.typography.titleSmall)
                    if (aliases.active.isNotEmpty()) Text("原文摘录", style = MaterialTheme.typography.labelSmall)
                    Text(buildAnnotatedString {
                        append(a.optString("before"))
                        withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append(a.getString("quote")) }
                        append(a.optString("after"))
                    })
                    if (a.has("id")) {
                        val id = a.getString("id")
                        if (editId == id) {
                            OutlinedTextField(value = note, onValueChange = { note = it }, label = { Text("书签备注") })
                            Row {
                                TextButton(enabled = !busy && note.codePointCount(0, note.length) <= 500, onClick = { perform {
                                    gateway.httpPost(ep.port, bookPath(bookKey, "/bookmarks/${id}"), JSONObject().put("note", note).toString()).parsed()
                                    bookmarks("已保存备注 · ")
                                } }) { Text("保存备注") }
                                TextButton(onClick = { editId = "" }) { Text("取消") }
                            }
                        } else {
                            if (a.optString("note").isNotBlank()) Text(a.getString("note"))
                            TextButton(onClick = { editId = id; note = a.optString("note") }) { Text("编辑备注") }
                        }
                    }
                    Row {
                        if (choiceFor != "save") TextButton(modifier = Modifier.testTag("read_loc_$loc"), enabled = !busy, onClick = { perform { select(a, "read") } }) { Text("从这里阅读") }
                        if (a.has("id")) TextButton(enabled = !busy, onClick = { perform {
                            gateway.httpDelete(ep.port, bookPath(bookKey, "/bookmarks/${a.getString("id")}")).parsed()
                            bookmarks("已移除书签 · ")
                        } }) { Text("移除书签") }
                        else if (choiceFor != "read") TextButton(modifier = Modifier.testTag("save_loc_$loc"), enabled = !busy, onClick = { perform { select(a, "save") } }) { Text("保存书签") }
                    }
                }
                if (choiceCursor.isNotEmpty()) item {
                    OutlinedButton(enabled = !busy, onClick = {
                        choiceAnchor?.let { perform { select(it, choiceFor, choiceCursor) } }
                    }) { Text("更多候选位置") }
                }
                if (cursor.isNotEmpty()) item {
                    OutlinedButton(enabled = !busy, onClick = { perform { search(true) } }) { Text("继续查找") }
                }
            }
        },
        confirmButton = { TextButton(onClick = onClose) { Text("关闭") } },
    )
}
