package com.webnovel.mobile

import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.CancellationException
import org.json.JSONObject
import java.security.MessageDigest

/** Search results have a source UID and book URL. Match the same edition as engine.book_key_of. */
internal fun searchNovelKey(source: String, url: String): String {
    val digest = MessageDigest.getInstance("MD5").digest(url.toByteArray(Charsets.UTF_8))
    return source + "_" + digest.take(5).joinToString("") { "%02x".format(it) }
}

private fun JSONObject.onlinePosition(source: String, url: String): PositionWork? {
    val target = optJSONObject("position_target") ?: return null
    val catalog = target.getJSONObject("catalog")
    check(target.getString("kind") == "novel" && target.getString("key") == searchNovelKey(source, url) &&
        catalog.getString("source_uid") == source && catalog.getString("book_url") == url) { "目录与所选来源不一致，请重新读取。" }
    return PositionWork("novel", target.getString("key"), source, target.toString())
}

@Composable
internal fun SearchNovelCatalogDialog(gateway: MangaSearchGateway, ep: EngineEndpoint, source: String,
                                    url: String, title: String, onShelf: (String) -> Unit, onClose: () -> Unit, startMigration: Boolean = false) = key(gateway, ep, source, url) {
    var page by rememberSaveable(source, url) { mutableIntStateOf(1) }
    var openPosition by rememberSaveable { mutableStateOf(startMigration) }
    var position by remember(page) { mutableStateOf<PositionWork?>(null) }
    var hasMore by remember(page) { mutableStateOf(false) }
    var rows by remember(page) { mutableStateOf<List<String>?>(null) }
    var revision by rememberSaveable(source, url) { mutableStateOf("") }
    var changed by remember(source, url, page) { mutableStateOf(false) }
    var total by remember(source, url) { mutableIntStateOf(0) }
    var error by remember { mutableStateOf("") }
    var attempt by remember { mutableIntStateOf(0) }
    LaunchedEffect(ep, source, url, page, attempt) {
        error = ""
        try {
            val key = searchNovelKey(source, url)
            if (page == 1 && !openPosition) {
                val local = gateway.httpText(ep.port, bookPath(key))
                currentCoroutineContext().ensureActive()
                if (local.ok && EngineData.bookDetail(local.body) != null) {
                    onShelf(key)
                    return@LaunchedEffect
                }
                if (local.code != 404) error("本机目录读取失败（HTTP ${local.code}）")
            }
            val body = JSONObject().put("source_uid", source).put("book_url", url)
            val revisionQuery = if (page > 1 && revision.isNotEmpty()) "&catalog_revision=" + android.net.Uri.encode(revision) else ""
            val result = gateway.httpPost(ep.port, "/api/search-toc?page=$page$revisionQuery", body.toString())
            currentCoroutineContext().ensureActive()
            if (result.code == 409 && page > 1) {
                changed = true
                error = "来源目录已更新，请从第一页重新查看。"
                return@LaunchedEffect
            }
            val response = result.shelfResponse("读取书源目录")
            if (page == 1) revision = response.optString("catalog_revision")
            val chapters = response.getJSONArray("chapters")
            position = if (chapters.length() > 0) response.onlinePosition(source, url) else null
            hasMore = response.optBoolean("has_more")
            total = response.optInt("chapter_count", chapters.length())
            rows = (0 until chapters.length()).map { i ->
                val row = chapters.getJSONObject(i)
                val number = row.optInt("index", (page - 1) * 5000 + i + 1)
                "$number · ${row.optString("name").ifBlank { "未命名章节" }}"
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failure: Exception) {
            error = failure.message ?: "目录读取失败"
        }
    }
    val target = position
    if (openPosition && target != null && rows != null && error.isEmpty()) {
        ReadingPositionDialog(gateway, ep, target, title, reloadCatalog = {
            position = null
            rows = null
            changed = false
            page = 1
            revision = ""
            attempt++
        }) { openPosition = false }
    } else AlertDialog(onDismissRequest = onClose, title = { Text(title) }, text = {
        Column {
            val chapters = rows
            when {
                error.isNotEmpty() -> {
                    Text(error)
                    TextButton(onClick = { if (changed) page = 1 else attempt++ }) {
                        Text(if (changed) "查看新版目录" else "重试")
                    }
                }
                chapters == null -> Text("正在读取目录…")
                chapters.isEmpty() -> Text("书源没有返回章节")
                else -> {
                    Text("书源目录 · $total 章")
                    if (target != null) TextButton(onClick = { openPosition = true }) { Text("从其他版本迁入阅读位置") }
                    else if (openPosition) Text("当前来源没有可迁入阅读位置的目录。")
                    if (page > 1 || hasMore) Row {
                        TextButton(enabled = page > 1, onClick = { page-- }) { Text("上一页") }
                        TextButton(enabled = hasMore, onClick = { page++ }) { Text("下一页") }
                    }
                    key(page) {
                        LazyColumn(Modifier.fillMaxWidth()) { items(chapters) { label -> Text(label) } }
                    }
                }
            }
        }
    }, confirmButton = { TextButton(onClick = onClose) { Text("返回作品") } })
}
