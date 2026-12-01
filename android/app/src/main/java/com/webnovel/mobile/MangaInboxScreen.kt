package com.webnovel.mobile

import android.net.Uri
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
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private val inboxKinds = mapOf("main" to "新增正篇", "extra" to "新增番外", "gap" to "较早未读",
    "repair" to "本地缺页", "review" to "待核对", "failed" to "检查失败")
private const val checkPath = "/api/manga/favorites/check-updates"

private data class Notice(val source: String, val comic: String, val title: String,
                          val chapter: String, val label: String, val index: Int, val reason: String, val localStatus: String)
private data class InboxPage(val counts: Map<String, Int>, val pending: Int, val page: Int,
                             val hasMore: Boolean, val total: Int, val notices: List<Notice>)

private fun HttpText.checkedBody(): String {
    if (!ok) error(EngineData.httpErrorMessage(body, fallback = "请求失败（HTTP ${code}）"))
    return body
}

private fun parseInbox(body: String, kind: String): InboxPage {
    val obj = JSONObject(body)
    require(obj.getString("kind") == kind)
    val counts = obj.getJSONObject("counts")
    val rows = obj.getJSONArray("items")
    return InboxPage(inboxKinds.keys.associateWith { counts.getInt(it) }, obj.getInt("pending"),
        obj.getInt("page"), obj.getBoolean("has_more"), obj.getInt("total"), List(rows.length()) {
            val row = rows.getJSONObject(it)
            Notice(row.getString("source"), row.getString("comic_id"), row.getString("title"),
                row.getString("chapter_id"), row.getString("label"), row.getInt("index"),
                row.getString("reason"), row.getString("local_status"))
        })
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun MangaInboxScreen(gateway: MangaSearchGateway, ep: EngineEndpoint,
                             onOpen: (Dest) -> Unit, onBack: () -> Unit) {
    var editingPlan by rememberSaveable { mutableStateOf(false) }
    var kind by rememberSaveable { mutableStateOf("main") }
    var page by rememberSaveable { mutableIntStateOf(1) }
    var query by rememberSaveable { mutableStateOf("") }
    var revision by remember { mutableIntStateOf(0) }
    var data by remember(ep, kind, page, query, revision) { mutableStateOf<InboxPage?>(null) }
    var loadError by remember(ep, kind, page, query, revision) { mutableStateOf("") }
    var feedback by remember { mutableStateOf("") }
    var checking by remember(ep) { mutableStateOf(false) }
    var downloading by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val snackbar = remember { SnackbarHostState() }

    LaunchedEffect(ep, kind, page, query, revision) {
        try {
            if (query.isNotEmpty()) delay(180)
            val body = gateway.httpText(ep.port, "/api/manga/inbox?kind=$kind&page=$page&q=${Uri.encode(query.trim())}").checkedBody()
            data = parseInbox(body, kind)
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { loadError = e.localizedMessage ?: "暂时无法读取追更记录" }
    }

    suspend fun watch(showFinished: Boolean) {
        var observed = showFinished
        do {
            val raw = gateway.httpText(ep.port, "$checkPath/status").checkedBody()
            val status = EngineData.mangaFavoriteCheckStatus(raw) ?: error("收藏检查状态无法读取")
            if (!status.running) {
                if (observed) {
                    ChapterNotices.refresh()
                    feedback = "检查完成 · ${status.succeeded} 部成功，${status.failed} 部失败"
                    revision++
                }
                return
            }
            observed = true
            feedback = "正在检查收藏 · ${status.checked} / ${status.total}"
            delay(700)
        } while (true)
    }
    LaunchedEffect(ep) {
        checking = true
        try { watch(false) }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) { feedback = e.localizedMessage ?: "无法读取检查进度" }
        finally { checking = false }
    }
    fun check(item: Notice?) {
        if (checking) return
        checking = true
        scope.launch {
            try {
                val path = if (item == null) checkPath else "$checkPath/${Uri.encode(item.source)}/${Uri.encode(item.comic)}"
                val result = EngineData.mangaFavoriteCheckStart(gateway.httpPost(ep.port, path).checkedBody())
                    ?: error("更新检查未能启动")
                if (MangaFavoriteStartupCheck.shouldWatch(result)) watch(true)
                else { feedback = "没有待检查的收藏"; revision++ }
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { feedback = e.localizedMessage ?: "检查失败" }
            finally { checking = false }
        }
    }
    fun download(item: Notice) {
        if (downloading) return
        downloading = true
        scope.launch {
            try {
                val request = JSONObject().put("title", item.title).put("chapters", JSONArray().put(item.chapter))
                val response = gateway.httpPost(ep.port, mangaPath(item.source, item.comic, "/download"), request.toString())
                val result = JSONObject(response.checkedBody())
                check(result.getBoolean("ok"))
                feedback = "${item.label} · " + if (result.getString("status") == "running") "已在下载队列" else "已提交下载"
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { feedback = e.localizedMessage ?: "提交下载失败" }
            finally { downloading = false }
            snackbar.currentSnackbarData?.dismiss()
            snackbar.showSnackbar(feedback)
        }
    }

    if (editingPlan) {
        FavoriteCheckScheduleScreen(gateway, ep, onOpen) { editingPlan = false }
        return
    }
    val content = data
    Scaffold(snackbarHost = { SnackbarHost(snackbar) }, contentWindowInsets = WindowInsets(0)) { inset ->
        LazyColumn(Modifier.fillMaxSize().padding(inset).testTag("manga_inbox"), contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                TextButton(onClick = onBack) { Text("← 返回书架") }
                Text("追更收件箱", style = MaterialTheme.typography.headlineSmall)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    inboxKinds.forEach { (key, label) ->
                        val count = content?.counts?.get(key)
                        FilterChip(kind == key, { kind = key; page = 1 }, label = {
                            Text(if (count == null) label else "$label $count")
                        }, modifier = Modifier.testTag("inbox_kind_$key"))
                    }
                }
                OutlinedTextField(query, { query = it; page = 1 }, Modifier.fillMaxWidth(),
                    label = { Text("查找作品或来源") }, singleLine = true)
                FlowRow {
                    TextButton({ check(null) }, enabled = !checking) { Text("检查收藏") }
                    TextButton({ editingPlan = true }, modifier = Modifier.testTag("favorite_schedule_open")) { Text("检查计划") }
                }
                if (feedback.isNotBlank()) Text(feedback)
                when {
                    loadError.isNotEmpty() -> {
                        Text(loadError, color = MaterialTheme.colorScheme.error)
                        TextButton({ revision++ }) { Text("重试读取") }
                    }
                    content == null -> Text("正在读取…")
                    else -> {
                        val unit = if (kind == "failed") "部" else "章"
                        Text(if (content.total == 0) "暂无${inboxKinds[kind]}" else "${content.total} $unit")
                        if (content.pending > 0) Text("${content.pending} 部收藏待建立追更目录")
                    }
                }
            }
            items(content?.notices.orEmpty(), key = { Triple(it.source, it.comic, it.chapter).toString() }) { item ->
                Column(Modifier.fillMaxWidth()) {
                    Text(item.title, style = MaterialTheme.typography.titleMedium)
                    Text(item.reason.ifBlank { item.label })
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (kind == "failed") TextButton({ check(item) }, enabled = !checking) { Text("重试这部") }
                        if (kind !in setOf("review", "failed", "repair")) TextButton({
                            onOpen(Dest.Manga(item.source, item.comic, item.index, 1, startChapterId = item.chapter,
                                startLabel = item.label, requireChapterId = true))
                        }) { Text("阅读这话") }
                        if (item.localStatus == "complete") Text("已缓存", Modifier.padding(vertical = 10.dp))
                        else if (kind !in setOf("failed", "review")) {
                            TextButton({ download(item) }, enabled = !downloading) {
                                Text(if (item.localStatus == "partial") "补齐这话" else "下载这话")
                            }
                        }
                        TextButton({ onOpen(Dest.MangaDetail(item.source, item.comic)) }) { Text("查看目录") }
                    }
                    HorizontalDivider()
                }
            }
            if (content != null && (content.page > 1 || content.hasMore)) item {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton({ page = content.page - 1 }, enabled = content.page > 1) { Text("上一页") }
                    Text("第 ${content.page} 页", Modifier.padding(vertical = 10.dp))
                    TextButton({ page = content.page + 1 }, enabled = content.hasMore) { Text("下一页") }
                }
            }
        }
    }
}
