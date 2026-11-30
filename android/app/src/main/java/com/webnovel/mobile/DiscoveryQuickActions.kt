package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

@OptIn(ExperimentalFoundationApi::class)
internal fun Modifier.discoveryClicks(onClick: () -> Unit, onLongClick: () -> Unit) =
    combinedClickable(role = Role.Button, onClick = onClick, onLongClickLabel = "作品操作",
        onLongClick = onLongClick)

internal class DiscoveryQuickActions {
    var choices by mutableStateOf(emptyList<SearchShelfVersion>())
        private set
    private var feedback by mutableStateOf<Pair<SearchShelfVersion, String>?>(null)

    fun open(versions: List<SearchShelfVersion>) {
        feedback = null
        choices = versions.distinctBy { it.identity }
    }

    fun finish(version: SearchShelfVersion, message: String) {
        feedback = version to message
        close()
    }

    fun clearFeedback() { feedback = null }
    fun close() { choices = emptyList() }

    @Composable
    fun Feedback(version: SearchShelfVersion, showSource: Boolean = false) {
        feedback?.let { (updated, message) ->
            if (updated.identity == version.identity && updated.item.getString("kind") == version.item.getString("kind"))
                SearchStatusText(if (showSource) "$message · ${version.displaySource}" else message)
        }
    }
}

// Only rows with the same visible source and author need a technical identifier.
private fun editionHints(choices: List<SearchShelfVersion>): Map<SearchShelfVersion, String> = buildMap {
    for (matches in choices.groupBy { it.displaySource to it.author }.values) {
        if (matches.size == 1) continue
        val sourceCounts = matches.groupingBy { it.source }.eachCount()
        val shortIds = matches.associateWith { version ->
            if (version.item.getString("kind") == "novel")
                Uri.parse(version.locator).lastPathSegment.orEmpty().ifBlank { version.locator }
            else version.locator
        }
        val idCounts = shortIds.values.groupingBy { it }.eachCount()
        val locatorCounts = matches.groupingBy { it.locator }.eachCount()
        for (version in matches) {
            val shortId = shortIds.getValue(version)
            val hint = when {
                sourceCounts[version.source] == 1 -> "来源编号 ${version.source}"
                idCounts[shortId] == 1 -> "作品编号 $shortId"
                locatorCounts[version.locator] == 1 -> "作品地址 ${version.locator}"
                else -> "${version.source} · ${version.locator}"
            }
            put(version, hint)
        }
    }
}

@Composable
private fun EditionByline(version: SearchShelfVersion) {
    Text(version.displaySource)
    if (version.author.isNotEmpty()) Text("作者 ${version.author}", style = MaterialTheme.typography.bodySmall)
}

@Composable
internal fun DiscoveryQuickActionsDialog(actions: DiscoveryQuickActions, gateway: MangaSearchGateway, ep: EngineEndpoint) {
    val choices = actions.choices
    if (choices.isEmpty()) return
    if (choices.size > 1) {
        val hints = remember(choices) { editionHints(choices) }
        AlertDialog(onDismissRequest = actions::close, title = { Text("选择作品版本") }, text = {
            LazyColumn(Modifier.heightIn(max = 400.dp)) {
                items(choices, key = { it.identity }) { version ->
                    TextButton(onClick = { actions.open(listOf(version)) }) {
                        Column(Modifier.fillMaxWidth()) {
                            EditionByline(version)
                            hints[version]?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                        }
                    }
                }
            }
        }, confirmButton = { TextButton(onClick = actions::close) { Text("关闭") } })
        return
    }
    val version = choices.single()
    key(actions, version, ep) {
        DiscoveryActionDialog(version, gateway, ep, close = actions::close,
            completed = { actions.finish(version, it) })
    }
}

@Composable
private fun DiscoveryActionDialog(version: SearchShelfVersion, gateway: MangaSearchGateway, ep: EngineEndpoint,
                                  close: () -> Unit, completed: (String) -> Unit) {
    val item = version.item
    val manga = item.getString("kind") == "manga"
    val source = item.getString("source")
    val path = if (manga) "/api/manga/favorites/${Uri.encode(source)}/${Uri.encode(version.locator)}"
        else Uri.Builder().path("/api/shelves").appendQueryParameter("manual_only", "1")
            .appendQueryParameter("kind", "novel").appendQueryParameter("source", source)
            .appendQueryParameter("url", version.locator).build().toString()
    var saved by remember { mutableStateOf<Boolean?>(null) }
    var attempt by remember { mutableIntStateOf(0) }
    var saving by remember { mutableStateOf(false) }
    var errorText by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    LaunchedEffect(attempt) {
        try {
            check(source.isNotBlank() && version.locator.isNotBlank()) { "作品缺少来源或标识" }
            val state = gateway.httpText(ep.port, path).shelfResponse("读取作品状态")
            check(!state.has("error") && state.opt("ok") != false) {
                state.optString("error").ifBlank { "读取作品状态失败" }
            }
            val member = if (manga) state.opt("favorite") else {
                val group = state.getJSONArray("groups").shelfObjects().singleOrNull { it.getString("id") == "later" }
                    ?: error("稍后读分组已隐藏或不可用")
                group.opt("contains")
            }
            saved = member as? Boolean ?: error("作品状态响应无效")
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) { errorText = failure.message ?: "读取作品状态失败" }
    }

    val remove = saved == true
    val action = if (manga) (if (remove) "取消收藏" else "收藏")
        else (if (remove) "移出稍后读" else "加入稍后读")
    fun submit() {
        if (saving || saved == null) return
        saving = true
        errorText = ""
        scope.launch {
            try {
                // Use the selected-edition API for adds, including its catalog and duplicate checks.
                val response = when {
                    !remove -> {
                        val body = JSONObject().put("items", JSONArray().put(item))
                        if (manga) body.put("favorite", true) else body.put("id", "later")
                        gateway.httpPost(ep.port, "/api/shelves/batch", body.toString())
                    }
                    manga -> gateway.httpDelete(ep.port, path)
                    else -> gateway.httpPost(ep.port, "/api/shelves", JSONObject().put("op", "remove")
                        .put("id", "later").put("item", item).toString())
                }.shelfResponse(action)
                check(response.opt("ok") == true && !response.has("error")) {
                    response.optString("error").ifBlank { "${action}失败" }
                }
                if (!remove) {
                    val added = response.opt("added")
                    check(response.opt("total") == 1 && added is Int && added in 0..1 &&
                        response.opt("existing") == 1 - added) { "保存数量异常，请重试" }
                }
                completed(if (manga && !remove) "已加入收藏" else "已$action")
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { errorText = failure.message ?: "${action}失败" }
            finally { saving = false }
        }
    }
    AlertDialog(onDismissRequest = { if (!saving) close() }, title = { Text(item.getString("title")) },
        text = { Column {
            EditionByline(version)
            when {
                errorText.isNotBlank() -> Text(errorText, color = MaterialTheme.colorScheme.error)
                saved == null -> Text("正在读取作品状态…")
                manga -> Text(if (remove) "已收藏" else "未收藏")
                else -> Text(if (remove) "已在稍后读" else "未加入稍后读")
            }
        } },
        confirmButton = {
            if (saved == null && errorText.isNotEmpty()) TextButton(onClick = { errorText = ""; attempt++ }) { Text("重新读取") }
            else TextButton(enabled = saved != null && !saving, onClick = ::submit) {
                Text(when {
                    saving -> "正在保存…"
                    saved == null -> "读取中…"
                    errorText.isNotEmpty() -> "重试$action"
                    else -> action
                })
            }
        },
        dismissButton = { TextButton(enabled = !saving, onClick = close) { Text("关闭") } })
}
