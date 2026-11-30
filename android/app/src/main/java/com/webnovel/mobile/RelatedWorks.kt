package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import org.json.JSONArray
import org.json.JSONObject

data class RelatedWork(val key: String, val title: String, val source: String = "",
                               val local: Boolean = true, val reason: String = "")

internal fun sourceRecommendations(source: String, rows: JSONArray?): List<RelatedWork> =
    (0 until (rows?.length() ?: 0)).mapNotNull { index ->
        val row = rows?.optJSONObject(index) ?: return@mapNotNull null
        val id = row.optString("id")
        val title = row.optString("title")
        if (id.isBlank() || title.isBlank()) null else RelatedWork(id, title, source, false)
    }

private fun JSONArray?.labels(): List<String> =
    (0 until (this?.length() ?: 0)).mapNotNull { opt -> this?.optString(opt)?.takeIf { it.isNotBlank() } }

@Composable
internal fun RelatedWorksButton(gateway: EngineGateway, ep: EngineEndpoint, kind: String,
                               key: String = "", source: String = "", author: String = "",
                               tags: List<String> = emptyList(), url: String = "",
                               recommendations: List<RelatedWork> = emptyList(),
                               open: (RelatedWork) -> Unit) {
    val path = remember(kind, key, source, author, tags, url) {
        Uri.Builder().path("/api/related").appendQueryParameter("kind", kind).apply {
            if (key.isNotBlank()) appendQueryParameter("key", key)
            if (source.isNotBlank()) appendQueryParameter("source", source)
            if (author.isNotBlank()) appendQueryParameter("author", author)
            if (url.isNotBlank()) appendQueryParameter("url", url)
            tags.forEach { appendQueryParameter("tag", it) }
        }.build().toString()
    }
    var visible by remember(path) { mutableStateOf(false) }
    TextButton(onClick = { visible = true }) { Text("相似作品") }
    if (!visible) return
    var matches by remember(path) { mutableStateOf(emptyList<RelatedWork>()) }
    var message by remember(path) { mutableStateOf("") }
    var failed by remember(path) { mutableStateOf(false) }
    var attempt by remember(path) { mutableIntStateOf(0) }
    LaunchedEffect(path, attempt) {
        failed = false
        message = "正在查找书库…"
        val result = gateway.httpText(ep.port, path)
        val data = runCatching { JSONObject(result.body) }.getOrNull()
        val rows = data?.optJSONArray("entries")
        if (result.ok && rows != null) {
            matches = (0 until rows.length()).mapNotNull { index ->
                val row = rows.optJSONObject(index) ?: return@mapNotNull null
                val authors = row.optJSONArray("authors").labels()
                val shared = row.optJSONArray("tags").labels()
                val reason = listOfNotNull(
                    authors.takeIf { it.isNotEmpty() }?.joinToString("、", prefix = "同作者 · "),
                    shared.takeIf { it.isNotEmpty() }?.joinToString("、", prefix = "共同题材 · ")
                ).joinToString("　")
                RelatedWork(row.getString("key"), row.getString("title"), row.optString("source"), reason = reason)
            }
            message = when {
                matches.isNotEmpty() -> ""
                data.optBoolean("has_metadata") -> "书库中还没有同作者或相同题材的作品。"
                else -> "这部作品暂缺作者和题材信息。"
            }
        } else {
            failed = true
            message = data?.optString("error")?.takeIf { it.isNotBlank() } ?: "读取书库失败，可重试"
        }
    }
    val choose: (RelatedWork) -> Unit = { visible = false; open(it) }
    AlertDialog(onDismissRequest = { visible = false }, title = { Text("相似作品") },
        text = {
            LazyColumn(Modifier.heightIn(max = 440.dp)) {
                if (recommendations.isNotEmpty()) {
                    item { Text("来源推荐", style = MaterialTheme.typography.titleSmall) }
                    items(recommendations) { work -> TextButton(onClick = { choose(work) }) { Text(work.title) } }
                }
                item { Text("我的书库", style = MaterialTheme.typography.titleSmall) }
                if (message.isNotBlank()) item { Text(message) }
                if (failed) item { TextButton(onClick = { attempt++ }) { Text("重试") } }
                items(matches) { work ->
                    TextButton(onClick = { choose(work) }) {
                        Column { Text(work.title); Text(work.reason, style = MaterialTheme.typography.bodySmall) }
                    }
                }
            }
        }, confirmButton = { TextButton(onClick = { visible = false }) { Text("关闭") } })
}
