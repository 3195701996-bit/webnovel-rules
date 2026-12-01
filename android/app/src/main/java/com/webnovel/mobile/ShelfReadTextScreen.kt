package com.webnovel.mobile

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

private const val staleResult = "这条结果的版本或正文已变化，请重新查找。"

private class ReadTextHit(data: JSONObject) {
    val key = data.getString("key")
    val book = data.getString("book_title")
    val source = data.getString("source")
    val excerpt = data.getString("excerpt")
    val anchor = data.getJSONObject("anchor")
    val match = NovelReferenceMatch.from(anchor)
    // Keep the service's entire anchor, including its edition and any future identity fields.
    val request = JSONObject().put("key", key).put("anchor", anchor).toString()
    val identity = JSONArray(listOf(key, anchor.getString("read_edition"), match.anchor.url,
        match.anchor.revision, match.anchor.paragraph, match.start, anchor.getInt("end"))).toString()

    init {
        check(anchor.getString("read_edition").isNotBlank() && anchor.getString("chapter_url") == match.anchor.url &&
            anchor.getInt("chapter_index") == match.anchor.index &&
            anchor.getInt("end") == match.start + match.quote.codePointCount(0, match.quote.length)) { staleResult }
    }
}

private class ReadTextPage(data: JSONObject) {
    val hits = data.getJSONArray("items").let { items -> List(items.length()) { ReadTextHit(items.getJSONObject(it)) } }
    val next = if (data.isNull("next")) null else data.getString("next")
    val skipped = data.getInt("skipped")
}

private suspend fun openReadText(gateway: EngineGateway, port: Int, request: String): TopicPassage {
    val hit = JSONObject(request)
    val anchor = hit.getJSONObject("anchor")
    val body = JSONObject().put("anchor", anchor).put("read", true)
    val response = gateway.httpPost(port, bookPath(hit.getString("key"), "/locations/resolve"), body.toString())
    check(response.code != 409) { staleResult }
    val result = response.parsed()
    val (chapter, target) = NovelReferenceMatch.from(anchor).exactExcerpt(result, staleResult)
    val confirmed = result.getJSONArray("items").getJSONObject(0)
    check(confirmed.getString("read_edition") == anchor.getString("read_edition") &&
        confirmed.getInt("end") == anchor.getInt("end")) { staleResult }
    return TopicPassage(chapter, target.copy(followReflow = true), offline = false)
}

@Composable
private fun ReadTextError(message: String) {
    Text(message, color = MaterialTheme.colorScheme.error,
        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
}

@Composable
internal fun ShelfReadTextScreen(gateway: EngineGateway, ep: EngineEndpoint, back: () -> Unit) {
    var draft by rememberSaveable { mutableStateOf("") }
    var query by rememberSaveable { mutableStateOf("") }
    var cursors by rememberSaveable { mutableStateOf(arrayListOf("")) }
    val cursor = cursors.last()
    var retry by remember { mutableIntStateOf(0) }
    var page by remember(ep, query, cursor, retry) { mutableStateOf<ReadTextPage?>(null) }
    var pageError by remember(ep, query, cursor, retry) { mutableStateOf("") }
    var expired by remember(ep, query, cursor, retry) { mutableStateOf(false) }
    val list = rememberLazyListState()
    val pendingList = remember { LazyListState() }
    val focus = LocalFocusManager.current

    var selectedHit by rememberSaveable { mutableStateOf("") }
    var request by rememberSaveable { mutableStateOf<String?>(null) }
    var session by rememberSaveable { mutableStateOf("") }
    var passage by remember(ep, request) { mutableStateOf<TopicPassage?>(null) }
    var openError by rememberSaveable { mutableStateOf("") }

    LaunchedEffect(ep, query, cursor, retry) {
        if (query.isEmpty()) return@LaunchedEffect
        try {
            val path = Uri.Builder().path("/api/shelves/read-text").appendQueryParameter("q", query)
            if (cursor.isNotEmpty()) path.appendQueryParameter("cursor", cursor)
            val response = gateway.httpText(ep.port, path.toString())
            expired = response.code == 409
            page = ReadTextPage(response.parsed())
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { pageError = e.message ?: "查找失败" }
    }
    val opening = request
    LaunchedEffect(ep, opening) {
        if (opening == null) return@LaunchedEffect
        try { passage = openReadText(gateway, ep.port, opening) }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) {
            openError = e.message ?: "无法核对原文，请重试。"
            request = null
        }
    }
    val found = passage
    if (opening != null && found != null) {
        val key = remember(opening) { JSONObject(opening).getString("key") }
        val dest = Dest.Novel(key, found.chapter.index, 0, found.chapter.url, session)
        BookSessionOwner(dest) {
            CompositionLocalProvider(LocalTopicPassage provides found) {
                NovelReaderScreen(gateway, ep, key, found.chapter.index, 0, { request = null }, startUrl = found.chapter.url)
            }
        }
        return
    }
    fun cancelOrReturn() { if (request != null) request = null else back() }
    BackHandler(enabled = opening != null) { request = null }
    fun resetSelection() {
        request = null
        selectedHit = ""
        openError = ""
        list.requestScrollToItem(0)
    }
    fun submit() {
        if (draft.isBlank()) return
        focus.clearFocus()
        resetSelection()
        cursors = arrayListOf("")
        query = draft
        retry++
    }
    val result = page
    LazyColumn(state = if (result == null) pendingList else list,
        modifier = Modifier.fillMaxSize().safeDrawingPadding().imePadding().testTag("read_text_list"),
        contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item("form") {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                TextButton(onClick = ::cancelOrReturn) { Text("← 返回检索") }
                Text("已读正文", style = MaterialTheme.typography.titleLarge)
                Text("查找本地小说中曾在阅读器显示的原文。")
                OutlinedTextField(draft, { draft = it }, label = { Text("输入读过的原文") },
                    singleLine = true, modifier = Modifier.fillMaxWidth().testTag("read_text_query"),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { submit() }))
                Button(onClick = ::submit, enabled = draft.isNotBlank()) { Text("查找原文") }
            }
        }
        when {
            pageError.isNotEmpty() -> item {
                ReadTextError(pageError)
                TextButton(onClick = {
                    if (expired) { resetSelection(); cursors = arrayListOf("") }
                    retry++
                }) { Text(if (expired) "从首页重新查找" else "重试") }
            }
            result == null && query.isNotEmpty() -> item { Text("正在查找…") }
            result != null -> {
                item("navigation") {
                    Text("第 ${cursors.size} 页 · 本页 ${result.hits.size} 处")
                    if (openError.isNotEmpty() && result.hits.none { it.identity == selectedHit }) {
                        ReadTextError(openError)
                    }
                    if (result.skipped > 0) Text("已略过 ${result.skipped} 项无法核对的记录")
                    Row {
                        TextButton(enabled = cursors.size > 1, onClick = {
                            resetSelection(); cursors = ArrayList(cursors.dropLast(1))
                        }) { Text("上一页") }
                        TextButton(enabled = result.next != null, onClick = {
                            result.next?.let { resetSelection(); cursors = ArrayList(cursors + it) }
                        }) { Text("下一页") }
                    }
                    if (result.hits.isEmpty()) Text(if (result.next != null) "本页没有匹配，可继续翻页。" else "本页没有匹配的已读原文。")
                }
                items(result.hits, key = { it.identity }) { hit ->
                    val chosen = selectedHit == hit.identity
                    Column {
                        OutlinedButton(onClick = {
                            focus.clearFocus()
                            selectedHit = hit.identity
                            openError = ""
                            session = UUID.randomUUID().toString()
                            request = hit.request
                        }, enabled = opening == null, shape = MaterialTheme.shapes.medium,
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp),
                            modifier = Modifier.fillMaxWidth().semantics { selected = chosen }) {
                            Column(Modifier.fillMaxWidth()) {
                                Text(hit.book, style = MaterialTheme.typography.titleMedium)
                                Text(listOf(hit.source, hit.key).filter { it.isNotEmpty() }.joinToString(" · "),
                                    style = MaterialTheme.typography.bodySmall)
                                Text("${hit.match.title} · 第 ${hit.match.anchor.paragraph + 1} 段")
                                Text(hit.excerpt, style = MaterialTheme.typography.bodyMedium)
                                if (chosen) Text(if (opening != null) "正在核对原文…" else "已选择")
                            }
                        }
                        if (chosen && openError.isNotEmpty()) ReadTextError(openError)
                    }
                }
            }
        }
    }
}
