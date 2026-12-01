package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import java.text.DateFormat
import java.util.Date
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import org.json.JSONObject

private fun JSONObject.feedList(name: String): List<JSONObject> {
    val values = getJSONArray(name)
    return List(values.length()) { values.getJSONObject(it) }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun DiscoveryFeedScreen(gateway: EngineGateway, ep: EngineEndpoint, open: (Dest) -> Unit, back: () -> Unit) {
    val api = "/api/discovery-feed"
    val scope = rememberCoroutineScope()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val slots = remember { Semaphore(3) }
    var sections by remember { mutableStateOf(emptyList<JSONObject>()) }
    val busy = remember { mutableStateMapOf<String, Boolean>() }
    val failures = remember { mutableStateMapOf<String, String>() }
    var error by remember { mutableStateOf("") }
    var loaded by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(false) }
    var remote by remember { mutableStateOf<JSONObject?>(null) }
    var sorting by remember { mutableStateOf(false) }
    val actions = remember(ep, sorting) { DiscoveryQuickActions() }
    DiscoveryQuickActionsDialog(actions, gateway, ep)
    var moving by remember { mutableStateOf(false) }
    suspend fun move(id: String, direction: String) {
        if (moving) return
        moving = true
        try {
            val body = JSONObject().put("direction", direction)
            val reply = gateway.httpPost(ep.port, "/api/discovery-feed/$id/move", body.toString())
            val ids = runCatching { JSONObject(reply.body).getJSONArray("ids") }.getOrNull()
            if (reply.ok && ids != null) {
                val byId = sections.associateBy { it.getString("id") }
                sections = (0 until ids.length()).mapNotNull { byId[ids.getString(it)] }
            } else error = "调整顺序失败，请重试"
        } finally { moving = false }
    }
    var notice by remember { mutableStateOf("") }
    suspend fun update(item: JSONObject, force: Boolean) {
        val id = item.getString("id")
        if (busy[id] == true) return
        busy[id] = true
        try {
            slots.withPermit {
                val body = JSONObject().put("force", force)
                val reply = gateway.httpPost(ep.port, "/api/discovery-feed/$id/refresh", body.toString())
                val updated = runCatching { JSONObject(reply.body).getJSONObject("item") }.getOrNull()
                if (reply.ok && updated != null) {
                    sections = sections.map { if (it.getString("id") == id) updated else it }
                    failures.remove(id)
                } else failures[id] = "刷新失败，请重试"
            }
        } finally { busy.remove(id) }
    }
    suspend fun load(force: Boolean) {
        if (loading) return
        loading = true
        try {
            val reply = gateway.httpText(ep.port, "/api/discovery-feed")
            val data = runCatching { JSONObject(reply.body) }.getOrNull()
            if (!reply.ok || data == null || !data.has("items")) {
                error = "读取发现订阅失败，请重试"
                return
            }
            error = ""
            sections = data.feedList("items")
            if (sections.size < 2) sorting = false
            loaded = true
            val cutoff = System.currentTimeMillis() / 1000 - data.getInt("ttl_seconds")
            coroutineScope {
                for (section in sections) if (force || section.getLong("checked") <= cutoff) {
                    launch { update(section, force) }
                }
            }
        } finally { loading = false }
    }
    LaunchedEffect(ep, lifecycle) {
        lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) { load(false); delay(60_000) }
        }
    }
    val advisoryWorks = remember(sections) {
        buildMap {
            for (section in sections) {
                val kind = if (section.getJSONObject("query").getString("kind").startsWith("manga")) "manga" else "novel"
                for (row in section.feedList("rows")) put(row, row.discoveryAdvisoryWork(kind))
            }
        }
    }
    val readings = rememberAdvisories(gateway, ep, advisoryWorks.values.filterNotNull())
    remote?.let { item ->
        DownloadRemoteNovelDialog(gateway, ep, item, open = open, close = { remote = null }, queued = {
            remote = null; notice = "已提交下载，可在下载页查看进度"
        })
    }
    Scaffold(topBar = { TopAppBar(title = { Text("发现订阅") },
        navigationIcon = { TextButton(back) { Text("返回") } },
        actions = { TextButton({ open(Dest.Rss) }, Modifier.testTag("rss_open")) { Text("RSS 订阅") } }) }) { padding ->
        LazyColumn(Modifier.padding(padding).fillMaxSize(), contentPadding = PaddingValues(16.dp)) {
            item {
                AdvisoryPreferencesButton(gateway, ep, readings)
                Row {
                    if (sections.size > 1) TextButton({ sorting = !sorting }) { Text(if (sorting) "完成排序" else "调整顺序") }
                    TextButton({ open(Dest.SavedSearches) }) { Text("管理订阅") }
                    TextButton(enabled = !loading, onClick = { scope.launch { load(true) } }) { Text("刷新全部") }
                }
                if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
                if (notice.isNotEmpty()) Text(notice)
                if (!loaded && loading) LinearProgressIndicator()
                if (loaded && sections.isEmpty()) Text("还没有订阅。在搜索或分类页保存条件，再到「管理订阅」点「订阅」。")
            }
            for ((index, section) in sections.withIndex()) {
                val id = section.getString("id")
                val manga = section.getJSONObject("query").getString("kind").startsWith("manga")
                val works = section.feedList("rows")
                item(key = id) {
                    HorizontalDivider()
                    Text(section.getString("name"), style = MaterialTheme.typography.titleLarge)
                    Text(section.getString("description"), style = MaterialTheme.typography.bodySmall)
                    if (sorting) Row {
                        TextButton(enabled = !moving && index > 0, onClick = { scope.launch { move(id, "up") } }) { Text("上移") }
                        TextButton(enabled = !moving && index < sections.lastIndex, onClick = { scope.launch { move(id, "down") } }) { Text("下移") }
                    } else Row {
                        TextButton({ open(Dest.ReplaySearch(section.getJSONObject("query").toString())) }) { Text("查看全部") }
                        TextButton(enabled = busy[id] != true, onClick = { scope.launch { update(section, true) } }) {
                            Text(if (busy[id] == true) "刷新中…" else "刷新此订阅")
                        }
                    }
                    val issue = failures[id] ?: section.optString("error")
                    if (issue.isNotBlank()) Text(issue, color = MaterialTheme.colorScheme.error)
                    val stamp = section.optLong("success")
                    if (stamp > 0) {
                        Text("上次取得结果 " + DateFormat.getDateTimeInstance().format(Date(stamp * 1000)), style = MaterialTheme.typography.bodySmall)
                        if (works.isEmpty() && issue.isBlank()) Text("暂时没有匹配作品")
                    }
                }
                if (!sorting) items(works, key = { id + ":" + it.getString("href") }) { work ->
                    val source = work.getString("source")
                    val locator = work.getString("key")
                    val title = work.getString("title")
                    val author = work.optString("author")
                    val version = remember(work, manga) {
                        val item = if (manga) shelfManga(title, source, locator, local = false, author = author)
                            else shelfNovel(title, source = source, url = locator, author = author)
                        SearchShelfVersion(work.getString("source_name"), item, work.optString("cover"), advisoryWorks[work]?.evidence)
                    }
                    Column(Modifier.fillMaxWidth().heightIn(min = 48.dp).discoveryClicks(onClick = {
                        if (manga) open(Dest.MangaDetail(source, locator)) else remote = version.item
                    }, onLongClick = { actions.open(listOf(version)) }).padding(vertical = 8.dp)) {
                        Text(title)
                        Text(listOf(author, work.getString("source_name")).filter { it.isNotBlank() }.joinToString(" · "),
                            style = MaterialTheme.typography.bodySmall)
                        AdvisoryStatus(readings, advisoryWorks[work])
                        actions.Feedback(version)
                    }
                }
            }
        }
    }
}
