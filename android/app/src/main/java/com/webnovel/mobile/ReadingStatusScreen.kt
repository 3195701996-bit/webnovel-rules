package com.webnovel.mobile

import android.net.Uri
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
import org.json.JSONObject

private val readingStates = linkedMapOf("reading" to "在读", "paused" to "暂停", "dropped" to "弃读")

private fun HttpText.readingStateResponse(): JSONObject {
    val data = runCatching { JSONObject(body) }.getOrNull()
    if (!ok || data == null) error(data?.optString("error")?.ifBlank { null } ?: "读取阅读状态失败（HTTP $code）")
    return data
}

@Composable
internal fun ReadingStatusScreen(gateway: MangaSearchGateway, ep: EngineEndpoint, itemJson: String,
                                open: (Dest) -> Unit, back: () -> Unit) {
    val target = remember(itemJson) { itemJson.takeIf(String::isNotEmpty)?.let(::JSONObject) }
    var filter by rememberSaveable { mutableStateOf("reading") }
    var query by rememberSaveable { mutableStateOf("") }
    var page by rememberSaveable { mutableIntStateOf(1) }
    var refresh by remember { mutableIntStateOf(0) }
    val scope = rememberCoroutineScope()
    var remote by remember { mutableStateOf<JSONObject?>(null) }
    var message by remember { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf("") }
    var payload by remember(itemJson, filter, query, page, refresh, ep) { mutableStateOf<JSONObject?>(null) }
    LaunchedEffect(itemJson, filter, query, page, refresh, ep) {
        problem = ""
        val request = Uri.Builder().path("/api/reading-status").apply {
            if (target == null) {
                appendQueryParameter("status", filter)
                appendQueryParameter("q", query)
                appendQueryParameter("page", page.toString())
            } else {
                for (field in listOf("kind", "source", "url", "key"))
                    target.optString(field).takeIf(String::isNotBlank)?.let { appendQueryParameter(field, it) }
            }
        }
        try { payload = gateway.httpText(ep.port, request.toString()).readingStateResponse() }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) { problem = failure.message ?: "读取失败" }
    }
    fun choose(status: String) {
        val current = payload ?: return
        if (target == null || saving) return
        saving = true
        scope.launch {
            try {
                val body = JSONObject().put("item",target).put("status",status).put("revision",current.getInt("revision"))
                payload = gateway.httpPost(ep.port, "/api/reading-status", body.toString()).readingStateResponse()
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { problem = failure.message ?: "保存失败" }
            finally { saving = false }
        }
    }
    val entries = remember(payload) {
        payload?.optJSONArray("entries")?.let { rows -> List(rows.length()) { rows.getJSONObject(it) } }.orEmpty()
    }
    remote?.let { item ->
        DownloadRemoteNovelDialog(gateway, ep, item, open = open, close = { remote = null }, queued = {
            remote = null; message = "已提交下载，可在下载页查看进度。"; refresh++
        })
    }
    LazyColumn(modifier = Modifier.fillMaxSize().safeDrawingPadding().testTag("reading_status"),
        contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            TextButton(onClick = back) { Text("← 返回") }
            Text(target?.optString("title") ?: "阅读状态", style = MaterialTheme.typography.headlineSmall)
            if (target == null) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    for ((code,label) in readingStates) FilterChip(filter == code, { filter = code; page = 1 }, label = { Text(label) })
                }
                OutlinedTextField(query, { query = it; page = 1 }, label = { Text("按书名查找") },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
            }
            if (message.isNotEmpty()) Text(message)
            if (problem.isNotEmpty()) {
                Text(problem, color = MaterialTheme.colorScheme.error)
                TextButton(onClick = { refresh++ }) { Text("刷新") }
            } else if (payload == null || saving) LinearProgressIndicator(Modifier.fillMaxWidth())
            else if (target != null) {
                val status = payload?.optString("status")
                Text("当前状态 · " + (readingStates[status] ?: "未开始"))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    for ((code,label) in readingStates) FilterChip(code == status, { choose(code) },
                        enabled = code != status, label = { Text(label) })
                }
            } else if (entries.isEmpty()) Text("没有符合条件的作品")
        }
        items(entries, key = { listOf(it.optString("kind"),it.optString("source"),it.optString("key")).toString() }) { work ->
            val title = work.getString("title")
            val key = work.getString("key")
            val manga = work.getString("kind") == "manga"
            val cached = work.optBoolean("cached")
            Row(verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = {
                    when {
                        manga -> open(Dest.MangaDetail(work.getString("source"),key,work.optBoolean("local")))
                        cached -> open(Dest.Detail(key))
                        else -> remote = work
                    }
                }, enabled = manga || cached || work.has("url"), modifier = Modifier.weight(1f)) {
                    Column(Modifier.fillMaxWidth()) {
                        Text(title)
                        Text(if (manga) "漫画 · " + work.getString("source") else if (cached || work.has("url")) "小说"
                            else "小说 · 本地文件已移除", style = MaterialTheme.typography.labelSmall)
                    }
                }
                TextButton(onClick = { open(Dest.ReadingStatus(work.toString())) }) { Text("更改状态") }
            }
            HorizontalDivider()
        }
        val last = payload?.optInt("pages",1) ?: 1
        if (last > 1) item {
            val shown = payload?.optInt("page",1) ?: 1
            Row(verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = { page = shown - 1 }, enabled = shown > 1) { Text("上一页") }
                Text("$shown / $last")
                TextButton(onClick = { page = shown + 1 }, enabled = shown < last) { Text("下一页") }
            }
        }
    }
}
