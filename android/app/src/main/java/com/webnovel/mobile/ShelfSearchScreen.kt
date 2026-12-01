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
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.isTraversalGroup
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

private val shelfKinds = mapOf("" to "全部类型", "novel" to "小说", "manga" to "漫画")
internal val shelfStatuses = mapOf(
    "reading" to "在读", "paused" to "暂停", "dropped" to "弃读", "unstarted" to "未开始",
)
private val statusOptions = mapOf("" to "全部状态") + shelfStatuses

internal data class ShelfRule(val q: String, val kind: String, val status: String) {
    constructor(rule: JSONObject?) : this(rule?.optString("q").orEmpty(),
        rule?.optString("kind").orEmpty(), rule?.optString("status").orEmpty())

    fun json(): JSONObject = JSONObject().put("q", q).put("kind", kind).put("status", status)

    fun summary(): String = listOf(q, shelfKinds.getValue(kind), statusOptions.getValue(status))
        .filter { it.isNotBlank() }.joinToString(" · ")

    fun searchPath(page: Int): String = Uri.Builder().path("/api/shelves/search")
        .appendQueryParameter("q", q).appendQueryParameter("kind", kind)
        .appendQueryParameter("status", status).appendQueryParameter("page", page.toString()).toString()

    companion object {
        val saver = listSaver<ShelfRule, String>(save = { listOf(it.q, it.kind, it.status) },
            restore = { ShelfRule(it[0], it[1], it[2]) })
    }
}

internal data class ShelfSearchRow(val entry: JSONObject, val work: AdvisoryWork?, val editionLabel: String)

internal fun shelfSearchRows(page: JSONObject): List<ShelfSearchRow> {
    val entries = page.getJSONArray("entries").shelfObjects()
    val titleCounts = entries.groupingBy { it.optString("title") }.eachCount()
    return entries.map { entry ->
        val work = entry.shelfAdvisoryWork()
        val sameTitle = titleCounts.getValue(entry.optString("title")) > 1
        ShelfSearchRow(entry, work, if (sameTitle) work?.edition?.label.orEmpty() else "")
    }
}

@Composable
private fun ShelfFilter(label: String, options: Map<String, String>, selected: String, enabled: Boolean, choose: (String) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Box {
        OutlinedButton(enabled = enabled, onClick = { expanded = true }) { Text("$label · ${options.getValue(selected)}") }
        DropdownMenu(expanded = expanded, onDismissRequest = { expanded = false }) {
            options.forEach { (code, text) ->
                DropdownMenuItem(text = { Text(text) }, onClick = { expanded = false; choose(code) })
            }
        }
    }
}

@Composable
internal fun ShelfSearchScreen(gateway: MangaSearchGateway, ep: EngineEndpoint, groupJson: String,
                               open: (Dest) -> Unit, back: () -> Unit) {
    val group = remember(groupJson) { groupJson.takeIf { it.isNotEmpty() }?.let(::JSONObject) }
    val initial = remember(group) { ShelfRule(group?.getJSONObject("rule")) }
    var rule by rememberSaveable(groupJson, stateSaver = ShelfRule.saver) { mutableStateOf(initial) }
    var page by rememberSaveable { mutableIntStateOf(1) }
    var refresh by remember { mutableIntStateOf(0) }
    var payload by remember(ep, rule, page, refresh) { mutableStateOf<JSONObject?>(null) }
    var loadError by remember(ep, rule, page, refresh) { mutableStateOf("") }
    var saveError by remember { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }
    var naming by rememberSaveable { mutableStateOf(false) }
    var name by rememberSaveable { mutableStateOf("") }
    var remote by remember { mutableStateOf<JSONObject?>(null) }
    var notice by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val list = rememberLazyListState()
    // Measuring only the form while a restored page loads would clamp the saved result position.
    val pendingList = remember { LazyListState() }
    val focus = LocalFocusManager.current

    LaunchedEffect(ep, rule, page, refresh) {
        try {
            if (rule.q.isNotEmpty()) delay(220)
            payload = gateway.httpText(ep.port, rule.searchPath(page)).shelfResponse("检索")
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (failure: Exception) { loadError = failure.message ?: "检索失败" }
    }
    fun filter(next: ShelfRule) {
        list.requestScrollToItem(0)
        page = 1
        rule = next
        notice = ""
        saveError = ""
    }
    fun save() {
        if (saving || payload == null) return
        val body = JSONObject().put("rule", rule.json())
        if (group == null) body.put("op", "create").put("name", name.trim())
        else body.put("op", "rule").put("id", group.getString("id")).put("revision", group.getLong("revision"))
        saving = true
        saveError = ""
        scope.launch {
            try {
                val response = gateway.httpPost(ep.port, "/api/shelves", body.toString())
                if (response.code == 409 && group != null) {
                    saveError = "分组已变化，请返回分组查看最新规则后再编辑。"
                    return@launch
                }
                val result = response.shelfResponse("保存分组")
                naming = false
                name = ""
                if (group == null) open(Dest.Shelves(groupId = result.getString("id"))) else back()
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { saveError = failure.message ?: "保存失败" }
            finally { saving = false }
        }
    }

    BackHandler(enabled = saving) {}
    if (naming) AlertDialog(
        onDismissRequest = { if (!saving) naming = false },
        title = { Text("保存为智能分组") },
        text = { Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(rule.summary())
            OutlinedTextField(name, { name = it }, singleLine = true, label = { Text("分组名称") })
            if (saveError.isNotEmpty()) Text(saveError, color = MaterialTheme.colorScheme.error)
        } },
        confirmButton = { TextButton(enabled = !saving && payload != null && name.isNotBlank(), onClick = ::save) {
            Text(if (saving) "正在保存…" else "创建分组")
        } },
        dismissButton = { TextButton(enabled = !saving, onClick = { naming = false; saveError = "" }) { Text("取消") } },
    )
    remote?.let { item ->
        DownloadRemoteNovelDialog(gateway, ep, item, open = open, close = { remote = null }, queued = {
            remote = null
            notice = "已提交下载，可在下载页查看进度。"
            refresh++
        })
    }

    val result = payload
    val rows = remember(result) { result?.let(::shelfSearchRows).orEmpty() }
    val works = remember(rows) { rows.mapNotNull { it.work } }
    val readings = rememberAdvisories(gateway, ep, works)
    Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding()) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(enabled = !saving, onClick = back) { Text("← 返回") }
            Text(if (group == null) "跨书目搜索" else "编辑「${group.getString("name")}」的规则",
                style = MaterialTheme.typography.titleLarge)
        }
        LazyColumn(Modifier.fillMaxSize().testTag("shelf_search_list"), state = if (result == null) pendingList else list,
            contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                if (group == null) OutlinedButton(onClick = { focus.clearFocus(); open(Dest.ShelfReadText) },
                    modifier = Modifier.testTag("read_text_entry")) { Text("已读正文") }
                AdvisoryPreferencesButton(gateway, ep, readings)
                OutlinedTextField(rule.q, { filter(rule.copy(q = it)) }, singleLine = true, enabled = !saving,
                    label = { Text("检索条件") }, supportingText = { Text("可组合使用 \"完整短语\"、-排除词、author:作者、tag:标签") },
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { focus.clearFocus() }),
                    modifier = Modifier.fillMaxWidth())
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ShelfFilter("类型", shelfKinds, rule.kind, !saving) { focus.clearFocus(); filter(rule.copy(kind = it)) }
                    ShelfFilter("状态", statusOptions, rule.status, !saving) { focus.clearFocus(); filter(rule.copy(status = it)) }
                }
                if (rule.status == "unstarted") Text("未开始表示没有已知阅读记录。", style = MaterialTheme.typography.bodySmall)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(enabled = result != null && !saving && (group == null || rule != initial), onClick = {
                        focus.clearFocus()
                        if (group == null) { saveError = ""; naming = true } else save()
                    }) { Text(if (group == null) "保存为智能分组" else if (saving) "正在保存…" else "保存规则") }
                    if (rule != ShelfRule(null)) TextButton(enabled = !saving, onClick = {
                        focus.clearFocus(); filter(ShelfRule(null))
                    }) { Text("清空条件") }
                }
                if (notice.isNotEmpty()) Text(notice)
                if (saveError.isNotEmpty() && !naming) Text(saveError, color = MaterialTheme.colorScheme.error)
                when {
                    loadError.isNotEmpty() -> {
                        Text(loadError, color = MaterialTheme.colorScheme.error)
                        TextButton(onClick = { refresh++ }) { Text("重试检索") }
                    }
                    result == null -> LinearProgressIndicator(Modifier.fillMaxWidth())
                    rows.isNotEmpty() -> Text("共 ${result.getInt("total")} 部作品")
                    rule == ShelfRule(null) -> Text("书架中还没有可检索的作品")
                    else -> Text("没有符合条件的作品，可调整检索词、类型或阅读状态。")
                }
            }
            items(rows, key = { shelfEntryKey(it.entry) }) { row ->
                Column(Modifier.fillMaxWidth().testTag("shelf_search_row").semantics { isTraversalGroup = true }) {
                    ShelfWorkButton(row.entry, enabled = !saving, modifier = Modifier.fillMaxWidth()) {
                        openShelfWork(row.entry, open) { remote = it }
                    }
                    AdvisoryStatus(readings, row.work, row.editionLabel)
                }
                HorizontalDivider()
            }
            if (result != null && result.getInt("pages") > 1) item {
                val pages = result.getInt("pages")
                val shown = result.getInt("page")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    fun go(next: Int) { page = next; list.requestScrollToItem(0) }
                    TextButton(enabled = shown > 1 && !saving, onClick = { go(shown - 1) }) { Text("上一页") }
                    Text("$shown / $pages")
                    TextButton(enabled = shown < pages && !saving, onClick = { go(shown + 1) }) { Text("下一页") }
                }
            }
        }
    }
}
