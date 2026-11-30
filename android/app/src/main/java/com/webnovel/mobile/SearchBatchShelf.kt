package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

/** One concrete search result, captured when the picker opens. */
internal class SearchShelfVersion(sourceName: String, itemJson: String, cover: String, contentTopics: List<ContentTopic>? = null) {
    val item = JSONObject(itemJson).apply {
        if (contentTopics != null) put("content_topics", contentTopics.topicJson())
        if (!has("author")) put("author", "")
        if (!has("tags")) put("tags", JSONArray())
        if (cover.isNotBlank()) put("cover", cover)
    }
    val locator = item.optString("url").ifBlank { item.getString("key") }
    val source = item.getString("source")
    val displaySource = sourceName.trim().ifBlank { "未命名来源" }
    val author = item.optString("author").trim()
    val sourceLabel = if (sourceName.isBlank() || sourceName == source) source else "$sourceName（$source）"
    val identity = JSONArray().put(source).put(locator).toString()
}

internal fun NovelSearchGroup.shelfVersion(src: NovelSearchSource) = SearchShelfVersion(
    src.sourceName,
    shelfNovel(name, source = src.sourceUid, url = src.bookUrl, author = src.author.ifBlank { author }, tags = src.tags),
    cover, src.contentTopics,
)

internal fun MangaSearchHit.shelfVersion() = SearchShelfVersion(sourceName,
    shelfManga(title, source, comicId, local = false, author = author, tags = tags), cover, contentTopics)

@Composable
internal fun SearchBatchButton(onClick: () -> Unit) {
    TextButton(onClick = onClick) { Text("批量收藏") }
}

@Composable
internal fun SearchBatchShelfDialog(
    snapshot: List<SearchShelfVersion>, range: String, allowFavorite: Boolean,
    gateway: MangaSearchGateway, ep: EngineEndpoint, close: () -> Unit, completed: (String) -> Unit,
) {
    val versions = remember(snapshot) {
        snapshot.filter { it.item.getString("source").isNotBlank() && it.locator.isNotBlank() }
            .distinctBy { it.identity }
    }
    var picked by remember { mutableStateOf(emptySet<String>()) }
    var choosingDestination by remember { mutableStateOf(false) }
    if (choosingDestination) {
        val selected = remember(picked, versions) { versions.filter { it.identity in picked } }
        SearchBatchDestination(selected, allowFavorite, gateway, ep, back = { choosingDestination = false }, completed)
        return
    }
    val allPicked = versions.isNotEmpty() && picked.size == versions.size
    AlertDialog(onDismissRequest = close, title = { Text("选择收藏版本") },
        text = {
            Column {
                Text("$range · ${versions.size} 个版本", style = MaterialTheme.typography.bodyMedium)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("已选 ${picked.size} 个", Modifier.weight(1f))
                    TextButton(enabled = versions.isNotEmpty(), onClick = {
                        picked = if (allPicked) emptySet() else versions.map { it.identity }.toSet()
                    }) { Text(if (allPicked) "清除全选" else "全选当前版本") }
                }
                LazyColumn(Modifier.fillMaxWidth().heightIn(max = 420.dp).testTag("search_batch_versions")) {
                    items(versions, key = { it.identity }) { version ->
                        val checked = version.identity in picked
                        Row(Modifier.fillMaxWidth().toggleable(checked, role = Role.Checkbox) {
                            picked = if (it) picked + version.identity else picked - version.identity
                        }.padding(vertical = WnSpace.sm), verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked, onCheckedChange = null)
                            Column(Modifier.weight(1f).padding(start = WnSpace.sm)) {
                                Text(version.item.getString("title").ifBlank { "（无标题）" })
                                Text(listOf(version.item.getString("author"), version.sourceLabel)
                                    .filter { it.isNotBlank() }.joinToString(" · "))
                                Text(version.locator, style = MaterialTheme.typography.labelSmall, color = WnColors.inkDim)
                            }
                        }
                    }
                }
            }
        },
        confirmButton = { TextButton(enabled = picked.isNotEmpty(), onClick = { choosingDestination = true }) {
            Text("选择去向")
        } },
        dismissButton = { TextButton(onClick = close) { Text("取消") } })
}

// A null group id denotes the ordinary manga favorite. The selected destination produces exactly one selector.
private data class BatchDestination(val groupId: String?, val name: String)
private val mangaFavorite = BatchDestination(null, "漫画收藏并追更")

@Composable
private fun SearchBatchDestination(
    versions: List<SearchShelfVersion>, allowFavorite: Boolean, gateway: MangaSearchGateway, ep: EngineEndpoint,
    back: () -> Unit, completed: (String) -> Unit,
) {
    var groups by remember { mutableStateOf(emptyList<BatchDestination>()) }
    var attempt by remember { mutableIntStateOf(0) }
    var loading by remember { mutableStateOf(true) }
    var loadError by remember { mutableStateOf("") }
    var destination by remember { mutableStateOf<BatchDestination?>(null) }
    var sending by remember { mutableStateOf(false) }
    var submitError by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    LaunchedEffect(ep, attempt) {
        loading = true
        loadError = ""
        try {
            val data = gateway.httpText(ep.port, "/api/shelves?manual_only=1").shelfResponse()
            if (data.has("error")) error(data.getString("error"))
            groups = data.getJSONArray("groups").shelfObjects()
                .filter { !it.optBoolean("hidden") && it.isNull("rule") }
                .map { BatchDestination(it.getString("id"), it.getString("name")) }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            loadError = e.message ?: "读取分组失败"
        } finally {
            loading = false
        }
    }
    fun submit() {
        val target = destination ?: return
        if (sending) return
        sending = true
        submitError = ""
        scope.launch {
            try {
                val body = JSONObject().put("items", JSONArray(versions.map { it.item })).also { request ->
                    if (target.groupId == null) request.put("favorite", true) else request.put("id", target.groupId)
                }
                val result = gateway.httpPost(ep.port, "/api/shelves/batch", body.toString()).shelfResponse("批量收藏")
                if (result.has("error") || !result.optBoolean("ok")) {
                    error(result.optString("error").ifBlank { "批量收藏失败" })
                }
                val added = result.getInt("added")
                val existing = result.getInt("existing")
                val total = result.getInt("total")
                completed("已加入「${target.name}」：新增 $added，已存在 $existing，共 $total 个版本")
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                submitError = e.message ?: "批量收藏失败"
            } finally {
                sending = false
            }
        }
    }
    AlertDialog(onDismissRequest = { if (!sending) back() }, title = { Text("将 ${versions.size} 个版本加入…") },
        text = {
            Column {
                if (submitError.isNotBlank()) SearchStatusText(submitError)
                LazyColumn(Modifier.fillMaxWidth().heightIn(max = 420.dp).testTag("search_batch_destinations").selectableGroup()) {
                    val destinations = if (allowFavorite) listOf(mangaFavorite) + groups else groups
                    items(destinations) { target ->
                        val selected = destination == target
                        Row(Modifier.fillMaxWidth().selectable(selected, enabled = !sending, role = Role.RadioButton) {
                            destination = target
                            submitError = ""
                        }.heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
                            RadioButton(selected, onClick = null)
                            Text(target.name, Modifier.padding(start = WnSpace.sm))
                        }
                    }
                    if (loading) item { SearchStatusText("正在读取手动分组…") }
                    else if (loadError.isNotBlank()) item {
                        SearchStatusText(loadError)
                        TextButton(onClick = { attempt++ }) { Text("重新读取分组") }
                    } else if (groups.isEmpty()) item { SearchStatusText("暂无可加入的手动分组") }
                }
            }
        },
        confirmButton = { TextButton(enabled = destination != null && !sending, onClick = ::submit) {
            Text(if (sending) "正在提交…" else if (submitError.isNotBlank()) "重试" else "确认加入")
        } },
        dismissButton = { TextButton(enabled = !sending, onClick = back) { Text("返回选版本") } })
}
