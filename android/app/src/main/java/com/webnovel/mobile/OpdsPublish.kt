package com.webnovel.mobile

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.net.Uri
import android.os.PersistableBundle
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.SecureFlagPolicy
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private const val PUBLISH = "/api/opds/publish"

private data class Edition(val id: String, val title: String, val author: String, val kind: String,
                           val format: String, val available: Boolean) {
    val description: String get() = listOf(if (kind == "manga") "漫画" else "小说", format.uppercase(), author,
        if (available) "" else "本地副本可读后出现在书目中")
        .filter(String::isNotBlank).joinToString(" · ")
}

private data class Publication(val revision: Any, val enabled: Boolean, val selected: Set<String>,
                               val editions: List<Edition>, val page: Int, val pages: Int, val total: Int,
                               val feedPath: String, val missing: Set<String>)

private enum class PublishAction(val title: String, val confirm: String) {
    Enable("启用发布", "确认启用"), Save("保存共享范围", "确认保存"),
    Disable("停用发布", "确认停用"), Rotate("重置密码", "确认重置"),
}

private fun HttpText.result(): JSONObject {
    if (!ok) error("请求失败（HTTP $code）")
    val obj = JSONObject(body)
    check(obj.getBoolean("ok")) { "引擎未接受请求" }
    return obj
}

// Keep only the range and catalog cursor through Activity recreation. Passwords stay in Publisher.
private class RangeDraft : ViewModel() {
    var ids by mutableStateOf<Set<String>?>(null)
    var revision: Any? = null
    var query = ""
    var page = 1

    fun leave() {
        ids = null
        revision = null
        query = ""
        page = 1
    }
}

private class Publisher(val ep: EngineEndpoint, private val gateway: EngineGateway,
                        private val scope: CoroutineScope, private val draft: RangeDraft) {
    var current by mutableStateOf<Publication?>(null)
        private set
    val selected: Set<String> get() = draft.ids ?: current?.selected.orEmpty()
    private val names = mutableMapOf<String, Edition>()
    var query by mutableStateOf("")
        private set
    var busy by mutableStateOf(false)
        private set
    var writing by mutableStateOf(false)
        private set
    var stale by mutableStateOf(false)
        private set
    var notice by mutableStateOf("")
    var confirm by mutableStateOf<PublishAction?>(null)
    var password by mutableStateOf<String?>(null)
    private var retryQuery = ""
    private var retryPage = 1
    private var resetOnReload = false

    private suspend fun read(q: String, page: Int): Publication {
        val obj = gateway.httpText(ep.port, "$PUBLISH?page=$page&q=${Uri.encode(q)}").result()
        val revision = obj.get("revision")
        require(revision is Number || revision is String)
        require(obj.getString("username") == "reader" && obj.getString("feed_url") == "/opds/library")
        val ids = obj.getJSONArray("selected")
        val items = obj.getJSONArray("items")
        return Publication(revision, obj.getBoolean("enabled"), (0 until ids.length()).map { ids.getString(it) }.toSet(),
            (0 until items.length()).map { i ->
                val e = items.getJSONObject(i)
                Edition(e.getString("id"), e.getString("title"), e.optString("author"), e.getString("kind"),
                    e.getString("format"), e.getBoolean("available"))
            }, obj.getInt("page"), obj.getInt("pages"), obj.getInt("total"), obj.getString("feed_url"),
            obj.optJSONArray("missing_selected")?.let { a -> (0 until a.length()).map { a.getString(it) }.toSet() }.orEmpty())
    }

    private fun accept(next: Publication, q: String, reset: Boolean) {
        val revised = draft.revision != null && draft.revision != next.revision
        if (reset || revised) {
            if (!reset && revised) notice = "发布配置已变更，已载入最新范围。请重新核对。"
            draft.ids = null
            names.clear()
        }
        names.putAll(next.editions.associateBy { it.id })
        current = next
        draft.revision = next.revision
        draft.page = next.page
        draft.query = q
        query = q
        stale = false
        resetOnReload = false
    }

    fun load(q: String, page: Int, onLoaded: () -> Unit = {}) {
        if (busy) return
        scope.launch(start = CoroutineStart.UNDISPATCHED) {
            busy = true
            retryQuery = q
            retryPage = page
            notice = ""
            try {
                accept(read(q, page), q, reset = resetOnReload)
                onLoaded()
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { notice = "读取发布配置失败，请重试。"; stale = true }
            finally { busy = false }
        }
    }

    fun retry() = load(retryQuery, retryPage)

    fun toggle(id: String) {
        val ids = if (id in selected) selected - id else selected + id
        draft.ids = ids.takeUnless { it == current?.selected }
    }

    fun edition(id: String): Edition? = names[id]

    fun review(action: PublishAction) {
        val base = current ?: return
        if (busy || stale) return
        val scopeIds = if (action == PublishAction.Enable || action == PublishAction.Save) selected else base.selected
        // 搜索结果只是一页。需要补全确认清单时按同一修订读取未过滤目录，不改变草稿。
        val present = scopeIds - base.missing
        if (action == PublishAction.Disable || action == PublishAction.Rotate || names.keys.containsAll(present)) {
            confirm = action
            return
        }
        scope.launch(start = CoroutineStart.UNDISPATCHED) {
            busy = true
            try {
                var index = 1
                do {
                    val result = read("", index)
                    if (result.revision != base.revision) {
                        accept(read(query, base.page), query, reset = false)
                        return@launch
                    }
                    result.editions.filter { it.id in present }.forEach { names[it.id] = it }
                    if (result.page != index || index >= result.pages) break
                    index++
                } while (!names.keys.containsAll(present))
                confirm = action
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { notice = "无法核对完整范围，请重试。" }
            finally { busy = false }
        }
    }

    fun submit(action: PublishAction) {
        val base = current ?: return
        if (busy || stale || confirm != action) return
        confirm = null
        val applyRange = action == PublishAction.Enable || action == PublishAction.Save
        val ids = if (applyRange) selected else base.selected
        val enabled = when (action) {
            PublishAction.Save -> base.enabled
            PublishAction.Disable -> false
            else -> true
        }
        val body = JSONObject().put("revision", base.revision).put("enabled", enabled)
            .put("selected", JSONArray(ids.toList()))
        if (action == PublishAction.Rotate) body.put("rotate", true)
        scope.launch(start = CoroutineStart.UNDISPATCHED) {
            busy = true
            writing = true
            resetOnReload = true
            stale = true
            retryQuery = query
            retryPage = base.page
            notice = ""
            try {
                val response = gateway.httpPost(ep.port, PUBLISH, body.toString())
                val conflict = response.code == 409
                if (conflict) notice = "发布配置已被更改。请核对最新范围后再提交。"
                else {
                    val result = response.result()
                    if (action == PublishAction.Enable || action == PublishAction.Rotate) {
                        password = (result.opt("password") as? String)?.takeIf { it.isNotBlank() }
                    }
                    notice = "已提交发布配置。"
                }
                val unsaved = draft.ids
                val latest = read(query, base.page)
                accept(latest, query, reset = true)
                if (!conflict && !applyRange && latest.selected == base.selected) draft.ids = unsaved
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) {
                notice = if (notice.isEmpty()) "请刷新确认当前发布状态。若已生成的密码未收到，可重置密码。"
                    else "$notice 请刷新发布状态。"
            } finally { busy = false; writing = false }
        }
    }
}

private fun copyOpds(context: Context, label: String, text: String, sensitive: Boolean = false) {
    val clip = ClipData.newPlainText(label, text)
    if (sensitive) clip.description.extras = PersistableBundle().apply {
        putBoolean("android.content.extra.IS_SENSITIVE", true)
    }
    context.getSystemService(ClipboardManager::class.java).setPrimaryClip(clip)
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun OpdsPublishScreen(gateway: EngineGateway, ep: EngineEndpoint, back: () -> Unit) {
    val scope = rememberCoroutineScope()
    val draft = viewModel { RangeDraft() }
    val state = remember(gateway, ep, draft) { Publisher(ep, gateway, scope, draft) }
    val context = LocalContext.current
    val focus = LocalFocusManager.current
    val list = rememberLazyListState()
    var input by rememberSaveable { mutableStateOf("") }
    var askDiscard by rememberSaveable { mutableStateOf(false) }
    val dirty = draft.ids != null
    fun leave() {
        askDiscard = false
        input = ""
        list.requestScrollToItem(0)
        draft.leave()
        back()
    }
    fun requestBack() {
        if (state.writing) return
        if (dirty) askDiscard = true else leave()
    }
    fun showPage(q: String, number: Int) {
        state.load(q, number) { list.requestScrollToItem(0) }
    }
    fun submitSearch() {
        if (state.busy) return
        focus.clearFocus()
        showPage(input.trim(), 1)
    }

    BackHandler { requestBack() }
    LaunchedEffect(state) { state.load(draft.query, draft.page) }
    val page = state.current
    val editable = !state.busy && !state.stale
    Scaffold(Modifier.fillMaxSize().safeDrawingPadding(), contentWindowInsets = WindowInsets(0),
        bottomBar = {
            if (dirty && page != null) {
                Surface(tonalElevation = 3.dp) {
                    Row(Modifier.fillMaxWidth().testTag("opds_range_bar").padding(horizontal = 12.dp),
                        verticalAlignment = Alignment.CenterVertically) {
                        Text("已选 ${state.selected.size} 项", Modifier.weight(1f).semantics {
                            liveRegion = LiveRegionMode.Polite
                        }, style = MaterialTheme.typography.titleSmall)
                        if (state.stale && !state.writing) {
                            Button(onClick = state::retry, enabled = !state.busy) { Text("刷新") }
                        } else {
                            Button(onClick = { state.review(PublishAction.Save) }, enabled = editable,
                                modifier = Modifier.heightIn(min = 48.dp)) { Text("保存") }
                        }
                    }
                }
            }
        }) { padding ->
        if (page == null && !state.stale) {
            LinearProgressIndicator(Modifier.fillMaxWidth().padding(padding))
        } else {
            LazyColumn(Modifier.fillMaxSize().padding(padding).testTag("opds_publish_list"),
                state = list, contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                item {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        TextButton(onClick = ::requestBack, enabled = !state.writing) { Text("返回") }
                        Text("发布 OPDS", style = MaterialTheme.typography.headlineSmall)
                    }
                    Text("在本机启动此应用并保持引擎运行，其他阅读器即可通过回环地址取书。引擎停止时书目不可用，重启后请核对端口。")
                }
                if (page != null) item {
                    Text(if (page.enabled) "发布已启用 · 范围内 ${page.selected.size} 个版本" else "发布已停用",
                        style = MaterialTheme.typography.titleMedium)
                    if (page.enabled) {
                        val url = ep.origin + page.feedPath
                        Text(url, Modifier.testTag("opds_feed_url"))
                        Text("HTTP Basic 用户名：reader")
                        TextButton(onClick = { copyOpds(context, "OPDS 书目地址", url); state.notice = "已复制书目地址。" }) {
                            Text("复制书目地址")
                        }
                    }
                }
                if (state.notice.isNotEmpty()) item {
                    Text(state.notice, Modifier.testTag("opds_publish_notice").semantics { liveRegion = LiveRegionMode.Polite })
                }
                if (state.busy) item { LinearProgressIndicator(Modifier.fillMaxWidth()) }
                if (state.stale) item { Button(onClick = state::retry, enabled = !state.busy) { Text("刷新发布状态") } }
                if (page != null) {
                    item {
                        Text(if (dirty) "共享范围" else "共享范围 · 已选 ${state.selected.size} 个版本", style = MaterialTheme.typography.titleMedium)
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            OutlinedTextField(input, { input = it }, label = { Text("搜索书名或作者") },
                                modifier = Modifier.weight(1f).testTag("opds_publish_query"), singleLine = true,
                                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                                keyboardActions = KeyboardActions(onSearch = { submitSearch() }))
                            TextButton(onClick = ::submitSearch, enabled = !state.busy) { Text("搜索") }
                        }
                        FlowRow {
                            if (!page.enabled) {
                                Button(onClick = { state.review(PublishAction.Enable) }, enabled = editable) { Text("启用发布") }
                            }
                            if (page.enabled) {
                                TextButton(onClick = { state.review(PublishAction.Rotate) }, enabled = editable) { Text("重置密码") }
                                TextButton(onClick = { state.review(PublishAction.Disable) }, enabled = editable) { Text("停用发布") }
                            }
                        }
                    }
                    items(page.missing.filter { it in state.selected }, key = { "missing-$it" }) { id ->
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                            Text("已移出书库的版本 $id", Modifier.weight(1f))
                            TextButton(onClick = { state.toggle(id) }, enabled = editable) { Text("移出范围") }
                        }
                    }
                    if (page.editions.isEmpty()) item {
                        Text(if (state.query.isEmpty()) "书库中还没有可选版本。" else "没有匹配的版本。")
                    }
                    items(page.editions, key = { it.id }) { edition ->
                        val checked = edition.id in state.selected
                        Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("opds_edition_${edition.id}").toggleable(value = checked, role = Role.Checkbox,
                            enabled = editable, onValueChange = { state.toggle(edition.id) })
                            .padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked, onCheckedChange = null, enabled = editable)
                            Column(Modifier.weight(1f).padding(start = 8.dp)) {
                                Text(edition.title)
                                Text(edition.description,
                                    style = MaterialTheme.typography.bodySmall)
                            }
                        }
                    }
                    item {
                        Text("共 ${page.total} 个结果" + if (page.pages > 0) " · 第 ${page.page}/${page.pages} 页" else "")
                        Row {
                            TextButton(onClick = { showPage(state.query, page.page - 1) },
                                enabled = editable && page.page > 1) { Text("上一页") }
                            TextButton(onClick = { showPage(state.query, page.page + 1) },
                                enabled = editable && page.page < page.pages) { Text("下一页") }
                        }
                    }
                }
            }
        }
    }

    if (askDiscard && dirty) {
        AlertDialog(onDismissRequest = { askDiscard = false },
            title = { Text("放弃未保存的共享范围？") },
            text = { Text("当前已选 ${state.selected.size} 项。返回后将使用上次保存的范围。") },
            confirmButton = { TextButton(onClick = { askDiscard = false }) { Text("继续编辑") } },
            dismissButton = { TextButton(onClick = ::leave) { Text("放弃更改") } })
    } else state.confirm?.let { action ->
        val saved = page ?: return@let
        val ids = if (action == PublishAction.Save || action == PublishAction.Enable) state.selected else saved.selected
        AlertDialog(onDismissRequest = { state.confirm = null }, title = { Text(action.title) },
            text = {
                LazyColumn {
                    item { Text(when (action) {
                        PublishAction.Disable -> "停用后，当前密码立即失效，其他阅读器将无法访问此书目。"
                        PublishAction.Rotate -> "旧密码立即失效。请将新密码更新到其他阅读器。"
                        PublishAction.Save -> if (!saved.enabled) "保存以下 ${ids.size} 个版本。书目将保持停用。"
                            else "确认共享以下 ${ids.size} 个版本。持有只读密码的本机阅读器可以获取这些文件。"
                        PublishAction.Enable -> "确认共享以下 ${ids.size} 个版本。持有只读密码的本机阅读器可以获取这些文件。"
                    }) }
                    if (action == PublishAction.Enable || action == PublishAction.Save) {
                        items(ids.toList(), key = { it }) { id ->
                            val e = state.edition(id)
                            Text(e?.let { "${it.title} · ${it.description}" } ?: "已移出或未找到的版本 $id")
                        }
                    }
                }
            },
            confirmButton = { TextButton(onClick = { state.submit(action) }) { Text(action.confirm) } },
            dismissButton = { TextButton(onClick = { state.confirm = null }) { Text("取消") } })
    }
    state.password?.let { secret ->
        AlertDialog(onDismissRequest = {}, properties = DialogProperties(securePolicy = SecureFlagPolicy.SecureOn),
            title = { Text("本次生成的只读密码") }, text = {
                Column {
                    Text("用户名：reader。请现在复制密码，关闭后只能重新生成。")
                    Text(secret, Modifier.testTag("opds_one_time_password"))
                }
            }, confirmButton = { TextButton(onClick = { state.password = null }) { Text("已保存密码") } },
            dismissButton = { TextButton(onClick = { copyOpds(context, "OPDS 只读密码", secret, sensitive = true) }) {
                Text("复制密码")
            } })
    }
}
