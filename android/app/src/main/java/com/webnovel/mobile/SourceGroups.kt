package com.webnovel.mobile

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException

private fun JSONObject.records(field: String): List<JSONObject> {
    val array = getJSONArray(field)
    return List(array.length()) { array.getJSONObject(it) }
}

private val JSONObject.memberId get() = getString("kind") + ":" + getString("key")
private val JSONObject.memberLabel get() = (if (getString("kind") == "novel") "小说" else "漫画") + " · " + getString("name")
private val JSONObject.availability get() = when (getString("state")) {
    "ready" -> ""
    "disabled" -> "已停用"
    "missing" -> "已移除"
    else -> "当前无法搜索"
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun SourceGroupsScreen(gateway: MangaSearchGateway, ep: EngineEndpoint, open: (Dest) -> Unit, back: () -> Unit) {
    val scope = rememberCoroutineScope()
    var groups by remember { mutableStateOf(emptyList<JSONObject>()) }
    var sources by remember { mutableStateOf(emptyList<JSONObject>()) }
    var loaded by remember { mutableStateOf(false) }
    var refreshVersion by remember { mutableIntStateOf(0) }
    var loadError by remember { mutableStateOf("") }
    var committedMessage by rememberSaveable { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }
    var id by rememberSaveable { mutableStateOf("") }
    var editing by rememberSaveable { mutableStateOf(false) }
    var removing by remember { mutableStateOf(false) }
    var revision by rememberSaveable { mutableStateOf("") }
    var name by rememberSaveable { mutableStateOf("") }
    var filter by rememberSaveable { mutableStateOf("") }
    var selected by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var keyword by rememberSaveable { mutableStateOf("") }
    var query by rememberSaveable { mutableStateOf("") }
    var generation by remember { mutableIntStateOf(0) }
    val group = if (loaded) groups.find { it.getString("id") == id } else null
    val members = remember(group) { group?.records("members").orEmpty() }
    val choices = remember(sources, members) { (sources + members).distinctBy { it.memberId } }
    val duplicateNames = remember(choices) { choices.groupingBy { it.memberLabel }.eachCount().filterValues { it > 1 }.keys }
    fun label(member: JSONObject): String = if (member.memberLabel in duplicateNames) {
        member.memberLabel + "（" + member.getString("key") + "）"
    } else member.memberLabel
    fun refresh() {
        loaded = false
        loadError = ""
        refreshVersion++
    }
    LaunchedEffect(ep, refreshVersion) {
        loaded = false
        loadError = ""
        try {
            val reply = gateway.httpText(ep.port, "/api/source-groups")
            val data = JSONObject(reply.body)
            if (reply.ok) {
                val nextSources = data.records("sources")
                val nextGroups = data.records("groups")
                sources = nextSources
                groups = nextGroups
                loaded = true
                committedMessage = ""
            } else {
                loadError = data.optString("error").ifBlank { "读取来源分组失败" }
            }
        } catch (_: IOException) {
            loadError = "读取来源分组失败"
        } catch (_: JSONException) {
            loadError = "无法读取来源分组列表"
        }
    }
    fun startEdit() {
        revision = group?.get("revision")?.toString().orEmpty()
        name = group?.getString("name").orEmpty()
        selected = ArrayList(members.map { it.memberId })
        filter = ""; error = ""; editing = true
    }
    fun leave() {
        if (saving) return
        error = ""
        when {
            editing -> editing = false
            id.isNotEmpty() -> { id = ""; query = ""; keyword = "" }
            else -> back()
        }
    }
    BackHandler(editing || id.isNotEmpty()) { leave() }
    fun mutate(remove: Boolean) {
        if (saving || !loaded) return
        val token = if (remove) group?.get("revision")?.toString() ?: return else revision
        saving = true; error = ""
        val body = JSONObject().put("op", if (remove) "remove" else "save")
            .put("id", id).put("revision", token)
            .put("name", name.trim()).put("members", JSONArray(choices.filter { it.memberId in selected }))
        scope.launch {
            try {
                val reply = gateway.httpPost(ep.port, "/api/source-groups", body.toString())
                val data = runCatching { JSONObject(reply.body) }.getOrNull()
                if (reply.ok && data != null) {
                    id = if (remove) "" else data.getString("id")
                    editing = false; keyword = ""; query = ""
                    committedMessage = if (remove) "分组已删除" else "分组已保存"
                    refresh()
                } else {
                    error = data?.optString("error") ?: "保存分组失败，请重试"
                    if (reply.code == 409 || reply.code == 404) refresh()
                }
            } finally { saving = false }
        }
    }
    if (removing) AlertDialog(onDismissRequest = { removing = false }, title = { Text("删除「" + group?.optString("name") + "」分组？") },
        text = { Text("组内来源仍可使用。") }, confirmButton = {
            TextButton({ removing = false; mutate(true) }) { Text("删除") }
        }, dismissButton = { TextButton({ removing = false }) { Text("取消") } })
    val results = remember(id, query, group, generation) { mutableStateMapOf<String, JSONObject>() }
    var remote by remember { mutableStateOf<JSONObject?>(null) }
    var notice by remember { mutableStateOf("") }
    LaunchedEffect(ep, results, group, query, generation, editing) {
        if (editing || query.isBlank()) return@LaunchedEffect
        val slots = Semaphore(3)
        coroutineScope {
            members.filter { it.availability.isEmpty() }.forEach { member ->
                launch {
                    slots.withPermit {
                        val url = Uri.Builder().appendPath("api").appendPath("source-groups").appendPath(id)
                            .appendPath("search").appendQueryParameter("kind", member.getString("kind"))
                            .appendQueryParameter("source", member.getString("key")).appendQueryParameter("q", query).build()
                        val reply = gateway.httpText(ep.port, url.toString())
                        results[member.memberId] = runCatching { JSONObject(reply.body) }.getOrNull()
                            ?: JSONObject().put("error", "读取来源失败，请重试")
                    }
                }
            }
        }
    }
    val advisoryWorks = buildMap {
        for (member in members) {
            val rows = results[member.memberId]?.optJSONArray("rows") ?: continue
            for (row in rows.shelfObjects()) put(row, row.discoveryAdvisoryWork(member.getString("kind")))
        }
    }
    val readings = rememberAdvisories(gateway, ep, advisoryWorks.values.filterNotNull())
    remote?.let { DownloadRemoteNovelDialog(gateway, ep, it, open = open, close = { remote = null },
        queued = { remote = null; notice = "已提交下载" }) }
    val title = if (editing) { if (id.isEmpty()) "新建分组" else "编辑分组" }
                else group?.getString("name") ?: "来源分组"
    Scaffold(topBar = { TopAppBar(title = { Text(title, maxLines = 1) },
        navigationIcon = { TextButton({ leave() }, enabled = !saving) { Text("返回") } },
        actions = {
            if (editing) TextButton({ mutate(false) }, enabled = loaded && !saving && name.isNotBlank()) { Text("保存分组") }
            else if (loaded && id.isEmpty()) TextButton({ startEdit() }) { Text("新建分组") }
            else if (group != null) TextButton({ startEdit() }, enabled = !saving) { Text("编辑分组") }
        }) }) { padding ->
        key(id, editing) {
            LazyColumn(Modifier.fillMaxSize().padding(padding), contentPadding = PaddingValues(16.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)) {
                if (error.isNotEmpty()) item {
                    Text(error, color = MaterialTheme.colorScheme.error)
                }
                if (!loaded) {
                    if (loadError.isEmpty()) item { LinearProgressIndicator() }
                    else item {
                        Text(listOf(committedMessage, loadError).filter { it.isNotEmpty() }.joinToString("。"))
                        TextButton({ refresh() }) { Text("重试") }
                    }
                    return@LazyColumn
                }
                if (editing) {
                    item {
                        OutlinedTextField(name, { if (it.length <= 64) name = it }, label = { Text("分组名称") }, singleLine = true)
                        OutlinedTextField(filter, { filter = it }, label = { Text("筛选来源") }, singleLine = true)
                        Text("已选择 " + selected.size + " 个来源")
                    }
                    val matching = choices.filter { (it.memberLabel + " " + it.getString("key")).contains(filter.trim(), true) }
                    if (matching.isEmpty()) item { Text("没有匹配的来源") }
                    items(matching, key = { it.memberId }) { member ->
                        val uid = member.memberId
                        val checked = uid in selected
                        Row(Modifier.fillMaxWidth().toggleable(value = checked, role = Role.Checkbox, onValueChange = {
                            selected = ArrayList(if (it) selected + uid else selected - uid)
                        }).padding(vertical = 10.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            Checkbox(checked, null)
                            Text(listOf(label(member), member.availability).filter { it.isNotEmpty() }.joinToString(" · "))
                        }
                    }
                } else if (id.isEmpty()) {
                    if (groups.isEmpty()) item { Text("还没有来源分组") }
                    items(groups, key = { it.getString("id") }) { item ->
                        TextButton({ id = item.getString("id"); notice = "" }) {
                            Text(item.getString("name") + "（" + item.getJSONArray("members").length() + " 个来源）")
                        }
                    }
                } else if (group == null) item { Text("此分组已删除") }
                else {
                    if (members.isEmpty()) item { Text("此分组还没有来源，可在编辑分组中添加。") }
                    else item {
                        AdvisoryPreferencesButton(gateway, ep, readings)
                        OutlinedTextField(keyword, { keyword = it.take(200) }, singleLine = true, label = { Text("组内搜索") })
                        Button({ query = keyword.trim(); generation++ }, enabled = keyword.isNotBlank()) { Text("搜索") }
                        if (notice.isNotEmpty()) Text(notice)
                    }
                    for (member in members) {
                        val result = results[member.memberId]
                        item(key = member.memberId) {
                            HorizontalDivider()
                            Text(label(member), style = MaterialTheme.typography.titleMedium)
                            val info = when {
                                member.availability.isNotEmpty() -> member.availability
                                query.isBlank() -> ""
                                result == null -> "正在搜索…"
                                result.has("error") -> result.getString("error")
                                result.optString("warning").isNotBlank() -> result.getString("warning")
                                result.getJSONArray("rows").length() == 0 -> "没有匹配作品"
                                else -> ""
                            }
                            if (info.isNotEmpty()) Text(info)
                        }
                        if (result?.has("rows") == true) {
                            val works = result.records("rows")
                            items(works, key = { member.memberId + ":" + it.getString("href") }) { work ->
                                TextButton({
                                    if (member.getString("kind") == "manga") open(Dest.MangaDetail(work.getString("source"), work.getString("key")))
                                    else remote = JSONObject(work.toString()).put("kind", "novel").put("url", work.getString("key")).apply { remove("key") }
                                        .put("content_topics", advisoryWorks[work]?.evidence.orEmpty().topicJson())
                                }) { Text(work.getString("title")) }
                                AdvisoryStatus(readings, advisoryWorks[work])
                            }
                            if (works.isNotEmpty()) item {
                                TextButton({ open(Dest.ReplaySearch(result.getJSONObject("query").toString())) }) { Text("在此源查看全部") }
                            }
                        }
                    }
                    item { TextButton({ removing = true }, enabled = !saving) { Text("删除分组") } }
                }
            }
        }
    }
}
