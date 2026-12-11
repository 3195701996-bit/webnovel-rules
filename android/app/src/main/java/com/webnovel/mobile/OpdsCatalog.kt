package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.snapshots.Snapshot
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

private fun JSONArray?.objects(): List<JSONObject> =
    (0 until (this?.length() ?: 0)).mapNotNull { this?.optJSONObject(it) }

internal fun HttpText.catalogData(): JSONObject {
    val data = runCatching { JSONObject(body) }.getOrNull()
    if (!ok || data == null) error(data?.optString("error")?.ifBlank { null } ?: "读取书目失败（HTTP $code）")
    return data
}

@Composable
internal fun OpdsCatalogButton(gateway: EngineGateway, endpoint: EngineEndpoint, onOpen: (Dest) -> Unit) {
    var open by rememberSaveable { mutableStateOf(false) }
    TextButton(onClick = { open = true }) { Text("在线书目") }
    if (open) OpdsBrowser(gateway, endpoint, { open = false }) { dest ->
        Snapshot.withMutableSnapshot {
            onOpen(dest)
            open = false
        }
    }
}

@Composable
private fun OpdsBrowser(gateway: EngineGateway, ep: EngineEndpoint, close: () -> Unit, onOpen: (Dest) -> Unit) {
    var history by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    val current = history.lastOrNull().orEmpty()
    val location = remember(current) { Uri.parse(current) }
    val preferences = LocalContext.current.getSharedPreferences("opds", 0)
    var address by rememberSaveable { mutableStateOf(preferences.getString("address", "").orEmpty()) }
    var showFacets by rememberSaveable(current) { mutableStateOf(false) }
    var retry by remember { mutableIntStateOf(0) }
    var result by remember(current, retry) { mutableStateOf<JSONObject?>(null) }
    var message by remember(current, retry) { mutableStateOf("") }
    var acquiring by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val holder = rememberSaveableStateHolder()
    var scan by rememberSaveable { mutableStateOf<String?>(null) }
    var streamKey by rememberSaveable { mutableStateOf("") }
    var privateEditing by rememberSaveable { mutableStateOf(false) }
    var privateEditJson by rememberSaveable { mutableStateOf("") }
    val privateEdit = remember(privateEditJson) { privateEditJson.takeIf(String::isNotEmpty)?.let(::JSONObject) }
    var privateRemoving by remember { mutableStateOf("") }
    scan?.let { initial ->
        IiifCatalog(gateway, ep, initial, streamKey) { scan = null; streamKey = "" }
        return
    }
    fun scoped(body: JSONObject): JSONObject {
        location.getQueryParameter("connection")?.let {
            body.put("connection", it).put("revision", location.getQueryParameter("revision")?.toIntOrNull() ?: 0)
        }
        return body
    }
    fun visit(url: String, query: String = "", connection: JSONObject? = null) {
        val builder = Uri.Builder().appendQueryParameter("url", url.trim()).appendQueryParameter("query", query)
        val id = connection?.getString("id") ?: location.getQueryParameter("connection")
        if (id != null) builder.appendQueryParameter("connection", id).appendQueryParameter("revision",
            connection?.getInt("revision")?.toString() ?: location.getQueryParameter("revision"))
        val request = builder.build().toString()
        if (request != current) history = ArrayList(history + request)
    }
    fun back() {
        if (acquiring) return
        if (history.isEmpty()) close() else history = ArrayList(history.dropLast(1))
    }
    LaunchedEffect(current, retry) {
        try {
            result = if (current.isEmpty()) gateway.httpText(ep.port, "/api/opds/catalogs").catalogData().also { data ->
                try { data.put("connections", gateway.httpText(ep.port, "/api/opds/connections").catalogData().getJSONArray("items")) }
                catch (cancelled: CancellationException) { throw cancelled }
                catch (error: Exception) { data.put("private_error", error.message ?: "无法读取私人连接") }
            } else gateway.httpPost(ep.port, "/api/opds/browse", scoped(JSONObject().put("url", location.getQueryParameter("url"))
                    .put("query", location.getQueryParameter("query"))).toString()).catalogData()
            if (current.isNotEmpty() && location.getQueryParameter("connection") == null && location.getQueryParameter("url") == address.trim()) {
                preferences.edit().putString("address", address.trim()).apply()
            }
        } catch (cancelled: CancellationException) { throw cancelled }
        catch (error: Exception) { message = error.message ?: "读取书目失败" }
    }
    Dialog(onDismissRequest = {
        if (!acquiring) {
            if (privateEditing) { privateEditing = false; retry++ } else back()
        }
    }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(modifier = Modifier.fillMaxSize()) {
            if (privateEditing) {
                PrivateOpdsEditor(gateway, ep, privateEdit, close = { privateEditing = false; retry++ }, busyChanged = { acquiring = it }) { item ->
                    // Publish the target and close the editor in one snapshot: disposing the
                    // editor's coroutine must not leave a saved connection on the old screen.
                    Snapshot.withMutableSnapshot {
                        visit(item.getString("url"), connection = item)
                        privateEditing = false
                    }
                }
            } else {
            Column(Modifier.fillMaxSize().safeDrawingPadding().padding(horizontal = 16.dp)) {
                Row {
                    TextButton(enabled = !acquiring, onClick = ::back) { Text("← 返回") }
                }
                Text(result?.optString("title")?.ifBlank { null } ?: "在线书目",
                    style = MaterialTheme.typography.headlineSmall)
                if (result == null && message.isEmpty() || acquiring) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (message.isNotBlank()) {
                    Text(message, color = MaterialTheme.colorScheme.error)
                    if (result == null) TextButton(onClick = { retry++ }) { Text("重试") }
                }
                holder.SaveableStateProvider(current) {
                    LazyColumn(Modifier.fillMaxSize().testTag("opds_catalog_list"), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        if (current.isEmpty()) {
                            item { Text("私人书目", style = MaterialTheme.typography.titleMedium) }
                            result?.optString("private_error")?.takeIf(String::isNotBlank)?.let { error -> item { Text(error) } }
                            items(result?.optJSONArray("connections").objects()) { item ->
                                Column {
                                    OutlinedButton(onClick = { visit(item.getString("url"), connection = item) }) { Text(item.getString("name")) }
                                    Text(item.getString("url"), style = MaterialTheme.typography.bodySmall)
                                    Row {
                                        TextButton(onClick = { privateEditJson = item.toString(); privateEditing = true }) { Text("修改连接") }
                                        TextButton(onClick = { privateRemoving = item.getString("id") }) { Text("移除连接") }
                                    }
                                    if (privateRemoving == item.getString("id")) {
                                        Text("仅移除连接，已取回的书和阅读记录继续保留。")
                                        Row {
                                            TextButton(enabled = !acquiring, onClick = {
                                                acquiring = true; message = ""
                                                scope.launch {
                                                    try {
                                                        gateway.httpDelete(ep.port, "/api/opds/connections/${Uri.encode(privateRemoving)}?revision=${item.getInt("revision")}").catalogData()
                                                        privateRemoving = ""; retry++
                                                    } catch (cancelled: CancellationException) { throw cancelled }
                                                    catch (error: Exception) { message = error.message ?: "移除失败" }
                                                    finally { acquiring = false }
                                                }
                                            }) { Text("确认移除") }
                                            TextButton(enabled = !acquiring, onClick = { privateRemoving = "" }) { Text("取消") }
                                        }
                                    }
                                }
                            }
                            item {
                                TextButton(onClick = { privateEditJson = ""; privateEditing = true }) { Text("添加私人书目") }
                                HorizontalDivider()
                                Text("公共书目", style = MaterialTheme.typography.titleMedium)
                            }
                            item { OutlinedButton(onClick = { scan = "" }) { Text("数字图书馆扫描册") } }
                            items(result?.optJSONArray("catalogs").objects()) { item ->
                                OutlinedButton(onClick = { visit(item.getString("url")) }) { Text(item.getString("title")) }
                            }
                            item {
                                OutlinedTextField(address, { address = it }, singleLine = true,
                                    label = { Text("OPDS 书目地址") }, modifier = Modifier.fillMaxWidth())
                                TextButton(enabled = address.isNotBlank(), onClick = { visit(address) }) { Text("打开书目") }
                            }
                        }
                        val search = result?.optString("search").orEmpty()
                        if (search.isNotBlank()) item {
                            var term by rememberSaveable { mutableStateOf(location.getQueryParameter("query").orEmpty()) }
                            OutlinedTextField(term, { term = it }, singleLine = true, label = { Text("检索此书目") },
                                modifier = Modifier.fillMaxWidth())
                            TextButton(enabled = term.isNotBlank() && !acquiring, onClick = { visit(search, term.trim()) }) { Text("搜索书目") }
                        }
                        val facets = result?.optJSONArray("facets").objects()
                        if (facets.isNotEmpty()) item {
                            TextButton(onClick = { showFacets = !showFacets }) {
                                Text(if (showFacets) "收起筛选与排序" else "筛选与排序")
                            }
                        }
                        if (showFacets) for (group in facets) {
                            item { Text(group.getString("title"), style = MaterialTheme.typography.titleMedium) }
                            items(group.optJSONArray("choices").objects()) { choice ->
                                TextButton(enabled = !acquiring, onClick = { visit(choice.getString("url")) }) {
                                    Text((if (choice.optBoolean("active")) "✓ " else "") + choice.getString("title"))
                                }
                            }
                        }
                        val sections = result?.optJSONArray("sections").objects()
                        if (current.isNotEmpty() && result != null && sections.all {
                                it.optJSONArray("books").objects().isEmpty() && it.optJSONArray("navigation").objects().isEmpty()
                            }) item { Text("书目当前没有匹配的作品") }
                        for (section in sections) {
                            val title = section.optString("title")
                            if (title.isNotBlank()) item { Text(title, style = MaterialTheme.typography.titleMedium) }
                            items(section.optJSONArray("navigation").objects()) { nav ->
                                TextButton(enabled = !acquiring, onClick = { visit(nav.getString("url")) }) { Text(nav.getString("title")) }
                            }
                            items(section.optJSONArray("books").objects()) { book ->
                                Column(Modifier.fillMaxWidth().padding(vertical = 6.dp).testTag("opds_book:${book.getString("title")}")) {
                                    Text(book.getString("title"), style = MaterialTheme.typography.titleMedium)
                                    if (book.optString("author").isNotEmpty()) Text(book.getString("author"))
                                    val languages = book.optJSONArray("languages")
                                    if (languages != null && languages.length() > 0) {
                                        Text((0 until languages.length()).joinToString("、") { index ->
                                            val tag = languages.getString(index)
                                            Locale.forLanguageTag(tag).getDisplayName(Locale.SIMPLIFIED_CHINESE).ifBlank { tag }
                                        }, style = MaterialTheme.typography.bodySmall)
                                    }
                                    val description = book.optString("description")
                                    if (description.isNotBlank()) {
                                        var expanded by rememberSaveable(book.optString("title"), description) { mutableStateOf(false) }
                                        TextButton(onClick = { expanded = !expanded }) { Text(if (expanded) "收起简介" else "作品简介") }
                                        if (expanded) Text(description, style = MaterialTheme.typography.bodyMedium)
                                    }
                                    val files = book.optJSONArray("files").objects()
                                    if (files.isEmpty()) Text("此项暂无可直接导入的版本")
                                    for (file in files) {
                                        if (file.optString("format") == "iiif") {
                                            TextButton(onClick = { scan = file.getString("url") }) { Text("打开扫描册") }
                                            continue
                                        }
                                        val streaming = file.optString("format") == "pse"
                                        OutlinedButton(enabled = !acquiring, onClick = {
                                            acquiring = true; message = ""
                                            scope.launch {
                                                try {
                                                    if (streaming) {
                                                        val args = JSONObject().put("url", file.getString("url"))
                                                            .put("mime", file.getString("mime"))
                                                            .put("count", file.getInt("count"))
                                                            .put("last_read", file.opt("last_read"))
                                                            .put("title", book.getString("title"))
                                                        streamKey = gateway.httpPost(ep.port, "/api/opds/stream", args.toString()).catalogData().getString("key")
                                                        scan = ""
                                                        return@launch
                                                    }
                                                    val args = JSONObject().put("url", file.getString("url")).put("format", file.getString("format"))
                                                        .put("title", book.getString("title"))
                                                    val data = gateway.httpPost(ep.port, "/api/opds/import", scoped(args).toString()).catalogData()
                                                    val source = data.optString("source")
                                                    val key = data.getString("key")
                                                    onOpen(if (source.isEmpty()) Dest.Detail(key) else Dest.MangaDetail(source, key, localCatalog = true))
                                                } catch (cancelled: CancellationException) { throw cancelled }
                                                catch (error: Exception) { message = error.message ?: "导入失败" }
                                                finally { acquiring = false }
                                            }
                                        }) {
                                            val action = if (file.optBoolean("sample")) "下载试读" else "加入书架"
                                            val label = listOf(action, file.getString("title"), file.optString("size_label"))
                                                .filter(String::isNotBlank).joinToString(" · ")
                                            Text(if (streaming) "逐页阅读 · ${file.getInt("count")} 页" else label)
                                        }
                                    }
                                    HorizontalDivider()
                                }
                            }
                        }
                        items(result?.optJSONArray("pages").objects()) { page ->
                            OutlinedButton(enabled = !acquiring, onClick = { visit(page.getString("url")) }) { Text(page.getString("title")) }
                        }
                    }
                }
            }
            }
        }
    }
}
