package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import coil.ImageLoader
import coil.compose.SubcomposeAsyncImage
import coil.compose.SubcomposeAsyncImageContent
import coil.request.ImageRequest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private val catalogLabels = mapOf("title" to "书名", "author" to "作者", "description" to "简介", "cover" to "封面")

private fun JSONObject.editionLine(): String {
    val ids = optJSONArray("isbn") ?: JSONArray()
    return (listOf(optString("author"), optString("publisher"), optString("date")) +
        (0 until ids.length()).map { ids.getString(it) } + optString("edition")).filter(String::isNotBlank).joinToString(" · ")
}

@Composable
internal fun CatalogMatchDialog(gateway: EngineGateway, ep: EngineEndpoint, key: String, source: String?, close: () -> Unit, changed: () -> Unit) {
    var busy by remember(key, source) { mutableStateOf(false) }
    Dialog(onDismissRequest = { if (!busy) close() }) {
        CatalogMatchContent(gateway, ep, key, source, busy, { busy = it }, close, changed)
    }
}

@Composable
private fun CatalogMatchContent(gateway: EngineGateway, ep: EngineEndpoint, key: String, source: String?, busy: Boolean,
                                setBusy: (Boolean) -> Unit, close: () -> Unit, changed: () -> Unit) {
    val path = if (source == null) bookPath(key, "/catalog-match") else mangaPath(source, key, "/catalog-match")
    val scope = rememberCoroutineScope()
    val ctx = LocalContext.current
    val focus = LocalFocusManager.current
    var isbn by rememberSaveable(path) { mutableStateOf("") }
    var title by rememberSaveable(path) { mutableStateOf("") }
    var author by rememberSaveable(path) { mutableStateOf("") }
    var nextPage by remember { mutableStateOf("") }
    var items by remember { mutableStateOf(listOf<JSONObject>()) }
    var preview by remember { mutableStateOf<JSONObject?>(null) }
    val selected = remember { mutableStateMapOf<String, Boolean>() }
    val edits = remember { mutableStateMapOf<String, String>() }
    var local by remember { mutableStateOf<JSONObject?>(null) }
    var confirmUndo by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("") }
    val scroll = rememberScrollState()

    fun result(r: HttpText): JSONObject {
        val data = runCatching { JSONObject(r.body) }.getOrNull()
        check(r.ok && data?.optBoolean("ok") == true) { data?.optString("error") ?: "请求失败 · HTTP ${r.code}" }
        return checkNotNull(data)
    }
    suspend fun sendCatalog(body: JSONObject): JSONObject {
        val json = body.toString()
        val reply = if (source == null) {
            gateway.httpPost(ep.port, bookPath(key, "/catalog-match"), json)
        } else {
            gateway.httpPost(ep.port, mangaPath(source, key, "/catalog-match"), json)
        }
        return result(reply)
    }
    fun run(task: suspend () -> Unit) {
        if (busy) return
        setBusy(true)
        scope.launch {
            try { task() } catch (e: CancellationException) { throw e }
            catch (e: Exception) { status = e.message ?: "请重试" }
            finally { setBusy(false) }
        }
    }
    fun list(data: JSONObject) {
        val a = data.getJSONArray("items")
        nextPage = data.optString("next")
        items = (0 until a.length()).map { a.getJSONObject(it) }
        status = if (items.isEmpty()) "没有匹配结果，请核对查询条件。" else "请选择要核对的版本。"
    }
    LaunchedEffect(path) {
        try {
            val saved = result(gateway.httpText(ep.port, path))
            if (local == null) local = saved
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { if (!busy) status = e.message ?: "本地资料读取失败" }
    }
    Surface(shape = MaterialTheme.shapes.extraLarge, tonalElevation = 6.dp) {
        Column(Modifier.fillMaxWidth().padding(20.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("匹配外部书目", style = MaterialTheme.typography.headlineSmall)
            Column(Modifier.fillMaxWidth().weight(1f, fill = false).verticalScroll(scroll),
                verticalArrangement = Arrangement.spacedBy(6.dp)) {
                val p = preview
                if (p == null) {
                    Text("向 Open Library 查询。只发送填写的 ISBN，或书名和作者。")
                    OutlinedTextField(isbn, { isbn = it.take(24) }, label = { Text("ISBN") }, singleLine = true,
                        enabled = !busy, modifier = Modifier.fillMaxWidth().testTag("catalog_isbn"))
                    OutlinedTextField(title, { title = it.take(300) }, label = { Text("书名") }, singleLine = true,
                        enabled = !busy, modifier = Modifier.fillMaxWidth().testTag("catalog_title"))
                    OutlinedTextField(author, { author = it.take(300) }, label = { Text("作者") }, singleLine = true,
                        enabled = !busy, modifier = Modifier.fillMaxWidth().testTag("catalog_author"))
                    TextButton(enabled = !busy, onClick = { run {
                        focus.clearFocus()
                        items = emptyList(); nextPage = ""; confirmUndo = false; status = "正在搜索…"
                        list(sendCatalog(JSONObject().put("action","search").put("isbn",isbn).put("title",title).put("author",author)))
                    } }) { Text("搜索书目") }
                    for (row in items) {
                        HorizontalDivider()
                        Text(row.getString("title"), style = MaterialTheme.typography.titleMedium)
                        Text(row.editionLine())
                        TextButton(enabled = !busy, onClick = { run {
                            status = "正在读取此版本…"
                            val data = sendCatalog(JSONObject().put("action","preview").put("candidate",row.getString("candidate")))
                            edits.clear(); selected.clear(); preview = data
                            status = data.optString("notice").ifBlank { "仅应用勾选的字段。" }; scroll.scrollTo(0)
                        } }) { Text("预览此版") }
                        TextButton(enabled = !busy, onClick = { run {
                            list(sendCatalog(JSONObject().put("action","editions").put("candidate",row.getString("candidate"))))
                        } }) { Text("同作其他版本") }
                    }
                    if (nextPage.isNotEmpty()) TextButton(enabled = !busy, onClick = { run {
                        list(sendCatalog(JSONObject().put("action","editions").put("page",nextPage))); scroll.scrollTo(0)
                    } }) { Text("下一页版本") }
                    if (local == null && !busy && status.isNotBlank()) TextButton(onClick = { run {
                        local = result(gateway.httpText(ep.port, path)); status = ""
                    } }) { Text("重新读取本地资料") }
                    if (local?.optBoolean("restorable") == true) {
                        Text(local!!.getString("matched"))
                        TextButton(enabled = !busy, onClick = {
                            if (!confirmUndo) { confirmUndo = true; status = "恢复上次匹配的字段，保留之后的手动编辑。" }
                            else run {
                                val data = sendCatalog(JSONObject().put("action","restore").put("revision",local!!.getString("revision")))
                                local = data; confirmUndo = false; changed()
                                val kept = data.getJSONArray("kept")
                                status = "已恢复匹配前资料。" + if (kept.length() > 0) "保留后续编辑 · ${kept.join("、")}" else ""
                            }
                        }) { Text(if (confirmUndo) "确认恢复" else "恢复匹配前资料") }
                        if (confirmUndo) TextButton(onClick = { confirmUndo = false; status = "" }) { Text("保留当前资料") }
                    }
                } else {
                    val ed = p.getJSONObject("edition")
                    Text(ed.getString("title"), style = MaterialTheme.typography.titleMedium)
                    Text(ed.editionLine())
                    val fields = p.getJSONObject("fields")
                    for ((field,label) in catalogLabels.filterKeys(fields::has)) {
                        Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).toggleable(selected[field] == true,
                            enabled = !busy, role = Role.Checkbox, onValueChange = { selected[field] = it }),
                            verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(selected[field] == true, null); Spacer(Modifier.width(8.dp)); Text("采用$label")
                        }
                        Text("现有 · " + p.getJSONObject("current").optString(field).ifBlank { "空" })
                        if (field == "cover") {
                            val images = remember(ctx) {
                                ImageLoader.Builder(ctx).networkObserverEnabled(false).diskCache(null).build()
                            }
                            DisposableEffect(images) { onDispose { images.shutdown() } }
                            val image = remember(p, ep) { ImageRequest.Builder(ctx).data(ep.origin + p.getString("cover"))
                                .addHeader("X-Mobile-Token",ep.token).build() }
                            SubcomposeAsyncImage(image, "候选版本封面", imageLoader = images, modifier = Modifier.size(90.dp,120.dp),
                                success = { SubcomposeAsyncImageContent(Modifier.testTag("catalog_cover_pixels")) },
                                error = { Text("封面预览失败") })
                        } else {
                            OutlinedTextField(edits[field] ?: fields.getString(field), {
                                edits[field] = it.take(when(field) { "description" -> 8000; "title" -> 256; else -> 300 })
                            }, enabled = !busy, label = { Text("候选$label") }, modifier = Modifier.fillMaxWidth(), maxLines = 4)
                        }
                    }
                    TextButton(enabled = !busy, onClick = { preview = null; status = "请选择版本。"; confirmUndo = false }) { Text("返回候选版本") }
                }
                if (status.isNotBlank()) Text(status, Modifier.testTag("catalog_status"))
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                TextButton(enabled = !busy, onClick = close) { Text("关闭") }
                preview?.let { p ->
                    TextButton(enabled = !busy && selected.values.any { it }, onClick = { run {
                        val keys = selected.filterValues { it }.keys
                        local = sendCatalog(JSONObject().put("action","apply").put("token",p.getString("token"))
                            .put("fields",JSONArray(keys.toList())).put("edits",JSONObject(edits.filterKeys { it in keys })))
                        preview = null; items = emptyList(); nextPage = ""
                        status = if (local?.optBoolean("unchanged") == true) "选中字段已相同。" else "已应用选中字段。"
                        changed(); scroll.scrollTo(0)
                    } }) { Text("应用选中字段") }
                }
            }
        }
    }
}
