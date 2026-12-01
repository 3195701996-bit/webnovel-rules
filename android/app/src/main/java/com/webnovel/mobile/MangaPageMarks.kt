package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

internal data class MangaPageMark(val id: String, val chapter: String, val label: String, val page: Int, val note: String, val embeddedName: String = "")

internal fun JSONObject.mangaPageMarks(): List<MangaPageMark> = buildList {
    fun append(rows: org.json.JSONArray, embedded: Boolean) {
        for (i in 0 until rows.length()) {
            val row = rows.getJSONObject(i)
            add(MangaPageMark(row.getString("id"), row.getString("chapter_id"), row.getString("label"),
                row.getInt("page"), if (embedded) "" else row.getString("note"), if (embedded) row.getString("name") else ""))
        }
    }
    append(getJSONArray("items"), false)
    optJSONArray("embedded")?.let { append(it, true) }
}

@Composable
internal fun MangaPageMarks(
    gateway: EngineGateway, ep: EngineEndpoint, source: String, comicId: String,
    current: MangaChapter?, visiblePages: List<Int>, onRead: (String, Int) -> String?,
    onDismiss: () -> Unit,
) {
    val path = mangaPath(source, comicId, "/bookmarks")
    var marks by remember(path) { mutableStateOf(emptyList<MangaPageMark>()) }
    var message by remember(path) { mutableStateOf("正在读取书签…") }
    var busy by remember(path) { mutableStateOf(true) }
    var editing by rememberSaveable(path) { mutableStateOf("") }
    var draft by rememberSaveable(path) { mutableStateOf("") }
    var removing by rememberSaveable(path) { mutableStateOf("") }
    val scope = rememberCoroutineScope()

    fun checked(response: HttpText): JSONObject {
        val json = runCatching { JSONObject(response.body) }.getOrNull()
        if (!response.ok || json == null) error(json?.optString("error")?.ifBlank { null } ?: "读取书签失败（HTTP ${response.code}）")
        return json
    }
    suspend fun refresh(result: String = "") {
        val response = checked(gateway.httpText(ep.port, path))
        val array = response.getJSONArray("items")
        val embedded = response.optJSONArray("embedded")
        marks = response.mangaPageMarks()
        message = result.ifBlank {
            if (marks.isEmpty()) "这部漫画还没有页书签"
            else "${array.length()} 枚个人书签" + if (embedded != null && embedded.length() > 0) " · ${embedded.length()} 个文件页标" else ""
        }
        response.optString("embedded_error").takeIf { it.isNotBlank() }?.let { message += " · $it" }
    }
    suspend fun runRequest(block: suspend () -> Unit) = withContext(Dispatchers.Main.immediate) {
        try { block() }
        catch (error: CancellationException) { throw error }
        catch (error: Exception) { message = error.message ?: "处理书签失败" }
        finally { busy = false }
    }
    fun runAction(block: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch { runRequest(block) }
    }

    AlertDialog(onDismissRequest = onDismiss, title = { Text("页书签") }, text = {
        Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            // Start after the dialog window has composed its loading state, even on a fast local GET.
            LaunchedEffect(path) { runRequest { refresh() } }
            Text(message, style = MaterialTheme.typography.bodySmall)
            if (current != null) Row {
                visiblePages.forEach { page ->
                    TextButton(enabled = !busy, onClick = {
                        runAction {
                            val body = JSONObject().put("chapter_id", current.id)
                                .put("label", current.label).put("page", page)
                            checked(gateway.httpPost(ep.port, mangaPath(source, comicId, "/bookmarks"), body.toString()))
                            refresh("已保存第 $page 页")
                        }
                    }) { Text("收藏第 $page 页") }
                }
            }
            LazyColumn(Modifier.fillMaxWidth().heightIn(max = 350.dp).testTag("manga_page_mark_list")) {
                items(marks, key = { it.id }) { mark ->
                    if (mark.embeddedName.isNotBlank()) Text("文件页标 · ${mark.embeddedName}")
                    Text("${mark.label.ifBlank { mark.chapter }} · 第 ${mark.page} 页",
                        style = MaterialTheme.typography.titleSmall)
                    if (mark.note.isNotBlank()) Text(mark.note, style = MaterialTheme.typography.bodySmall)
                    if (editing == mark.id) {
                        OutlinedTextField(value = draft, onValueChange = { if (it.length <= 500) draft = it },
                            label = { Text("书签备注") }, modifier = Modifier.fillMaxWidth())
                        Row {
                            TextButton(enabled = !busy, onClick = {
                                runAction {
                                    checked(gateway.httpPost(ep.port, mangaPath(source, comicId, "/bookmarks/${mark.id}"), JSONObject().put("note", draft).toString()))
                                    editing = ""
                                    refresh("备注已保存")
                                }
                            }) { Text("保存备注") }
                            TextButton(onClick = { editing = "" }) { Text("取消") }
                        }
                    } else if (removing == mark.id) {
                        Row {
                            TextButton(enabled = !busy, onClick = {
                                runAction {
                                    checked(gateway.httpDelete(ep.port, "$path/${mark.id}"))
                                    removing = ""
                                    refresh("书签已移除")
                                }
                            }) { Text("确认移除") }
                            TextButton(onClick = { removing = "" }) { Text("取消") }
                        }
                    } else {
                        Row {
                            TextButton(enabled = !busy, onClick = {
                                onRead(mark.chapter, mark.page)?.let { message = it }
                            }) { Text("从这里阅读") }
                            if (mark.embeddedName.isBlank()) TextButton(enabled = !busy, onClick = {
                                removing = ""; editing = mark.id; draft = mark.note
                            }) { Text("备注") }
                            if (mark.embeddedName.isBlank()) TextButton(enabled = !busy, onClick = { editing = ""; removing = mark.id }) { Text("移除") }
                        }
                    }
                    HorizontalDivider()
                }
            }
        }
    }, confirmButton = { TextButton(onClick = onDismiss) { Text("关闭") } },
        dismissButton = { TextButton(enabled = !busy, onClick = { runAction { refresh() } }) { Text("刷新") } })
}
