package com.webnovel.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun HomeLibraryScreen(gateway: MangaSearchGateway, ep: EngineEndpoint, route: Dest.HomeLibraries,
                               open: (Dest) -> Unit, back: () -> Unit) {
    val api = remember(gateway, ep) { HomeLibraryApi(gateway, ep.port) }
    if (route.series.isNotEmpty()) {
        HomeServerBookmarks(api, route, open, back)
        return
    }
    val root = route.connection.isEmpty()
    val series = route.library.isNotEmpty()
    var page by rememberSaveable { mutableIntStateOf(1) }
    var query by rememberSaveable { mutableStateOf("") }
    var input by rememberSaveable { mutableStateOf("") }
    var refresh by remember { mutableIntStateOf(0) }
    var form by remember { mutableStateOf(false) }
    var edit by remember { mutableStateOf<HomeLibraryItem?>(null) }
    var remove by remember { mutableStateOf<HomeLibraryItem?>(null) }
    val list = rememberLazyListState()
    fun search() {
        query = input.trim()
        page = 1
        refresh++
        list.requestScrollToItem(0)
    }
    val title = if (series) route.libraryName else if (!root) route.connectionName else "家庭书库"
    key(api, route, page, query, refresh) {
        var result by remember { mutableStateOf<HomeLibraryPage?>(null) }
        var error by remember { mutableStateOf("") }
        LaunchedEffect(Unit) {
            try { result = api.load(route, page, query) }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.homeLibraryMessage() }
        }
        LazyColumn(Modifier.fillMaxSize().testTag("home_library_list"), state = list, contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                TextButton(back) { Text("返回") }
                Text(title, Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineSmall)
            }
            if (root) item { Button({ edit = null; form = true }) { Text("连接 Komga 服务器") } }
            if (series) item {
                OutlinedTextField(input, { if (it.length <= 256) input = it }, singleLine = true,
                    label = { Text("在本库搜索系列") }, modifier = Modifier.fillMaxWidth().testTag("home_series_query"),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { search() }))
                TextButton(::search) { Text("搜索") }
            }
            val loaded = result
            if (!root && !series) item {
                HomeProgressStatus(route.connection, loaded?.pending, api, gateway, ep.port)
            }
            when {
                error.isNotEmpty() -> item {
                    SearchStatusText(error)
                    OutlinedButton({ refresh++ }) { Text("重试") }
                }
                loaded == null -> item { SearchStatusText("正在读取…") }
                else -> {
                    if (loaded.items.isEmpty()) item {
                        SearchStatusText(when {
                            root -> "还没有连接家庭书库。"
                            !series -> "这个账号没有可访问的书库。"
                            query.isNotEmpty() -> "此书库中没有匹配的系列。"
                            else -> "此页没有系列。"
                        })
                        TextButton({ refresh++ }) { Text("刷新") }
                    }
                    items(loaded.items, key = { it.id }) { row ->
                        Column {
                            ListItem(headlineContent = { Text(row.title) },
                                supportingContent = if (row.detail.isEmpty()) null else { { Text(row.detail) } },
                                modifier = Modifier.clickable {
                                    when {
                                        root -> open(Dest.HomeLibraries(row.id, row.title))
                                        series -> open(Dest.MangaDetail("komga", row.id))
                                        else -> open(route.copy(library = row.id, libraryName = row.title))
                                    }
                                })
                            if (series) TextButton(onClick = {
                                open(route.copy(series = row.id.substringAfter('~'), seriesName = row.title))
                            }, modifier = Modifier.testTag("home_progress:${row.id}")) { Text("服务器进度") }
                            if (root) Row {
                                TextButton({ edit = row; form = true }) { Text("更新密钥") }
                                TextButton({ remove = row }) { Text("移除连接") }
                            }
                            HorizontalDivider()
                        }
                    }
                    if (series && (page > 1 || loaded.pages > 1)) item {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            TextButton({ page = minOf(page - 1, maxOf(1, loaded.pages)); list.requestScrollToItem(0) },
                                enabled = page > 1) { Text("上一页") }
                            Text("第 ${page} 页")
                            TextButton({ page++; list.requestScrollToItem(0) }, enabled = page < loaded.pages) { Text("下一页") }
                        }
                    }
                }
            }
        }
    }
    if (form) HomeConnectionDialog(api, edit, close = { form = false }, saved = { row ->
        form = false
        refresh++
        open(Dest.HomeLibraries(row.id, row.title))
    })
    remove?.let { row ->
        HomeRemoveDialog(row, api, close = { remove = null }, removed = { remove = null; refresh++ })
    }
}

@Composable
private fun HomeConnectionDialog(api: HomeLibraryApi, edit: HomeLibraryItem?, close: () -> Unit, saved: (HomeLibraryItem) -> Unit) {
    var name by remember { mutableStateOf(edit?.title.orEmpty()) }
    var url by remember { mutableStateOf(edit?.url.orEmpty()) }
    // Never place a key in a navigation destination, saved-state Bundle, or preferences.
    var secret by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    AlertDialog(onDismissRequest = { if (!busy) close() }, title = { Text(if (edit == null) "连接 Komga 服务器" else "更新密钥") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(name, { if (it.length <= 100) name = it }, enabled = !busy, singleLine = true,
                    label = { Text("连接名称") }, modifier = Modifier.testTag("home_connection_name"))
                OutlinedTextField(url, { url = it }, enabled = !busy, readOnly = edit != null, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                    label = { Text("服务器地址") }, modifier = Modifier.testTag("home_connection_url"))
                if (edit != null) Text("请填写 ${edit.detail} 的新密钥。其他账号将作为独立连接。")
                OutlinedTextField(secret, { secret = it }, enabled = !busy, singleLine = true,
                    label = { Text("API 密钥") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                    visualTransformation = PasswordVisualTransformation(), modifier = Modifier.testTag("home_connection_key"))
                if (busy) SearchStatusText("正在验证账号…")
                if (error.isNotEmpty()) SearchStatusText(error)
            }
        }, confirmButton = {
            TextButton(enabled = !busy && name.isNotBlank() && url.isNotBlank() && secret.isNotBlank(), onClick = {
                busy = true
                error = ""
                scope.launch {
                    try { val row = api.connect(name.trim(), url.trim(), secret); secret = ""; saved(row) }
                    catch (e: CancellationException) { throw e }
                    catch (e: Exception) { error = e.homeLibraryMessage() }
                    finally { busy = false }
                }
            }) { Text(if (edit == null) "验证并连接" else "验证并更新") }
        }, dismissButton = { TextButton(close, enabled = !busy) { Text("取消") } })
}

@Composable
private fun HomeRemoveDialog(row: HomeLibraryItem, api: HomeLibraryApi, close: () -> Unit, removed: () -> Unit) {
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    AlertDialog(onDismissRequest = { if (!busy) close() }, title = { Text("移除「${row.title}」？") },
        text = { Column { Text("本机已下载的漫画会保留。"); if (error.isNotEmpty()) SearchStatusText(error) } },
        confirmButton = { TextButton(enabled = !busy, onClick = {
            busy = true
            error = ""
            scope.launch {
                try { api.remove(row.id); removed() }
                catch (e: CancellationException) { throw e }
                catch (e: Exception) { error = e.homeLibraryMessage() }
                finally { busy = false }
            }
        }) { Text("确认移除") } }, dismissButton = { TextButton(close, enabled = !busy) { Text("取消") } })
}


@Composable
private fun HomeProgressStatus(account: String, pending: Int?, api: HomeLibraryApi, gateway: MangaSearchGateway, port: Int) {
    val progress = HomeLibraryProgress.get(LocalContext.current)
    var local by remember(account) { mutableIntStateOf(0) }
    var remote by remember(account, pending) { mutableStateOf(pending) }
    var message by remember(account) { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(account) {
        progress.changes.collect { local = progress.count(account) }
    }
    val storageProblem by progress.storageProblem.collectAsState()
    if (storageProblem) SearchStatusText("无法读写本机进度，请检查应用存储后重试。")
    if (local > 0) SearchStatusText("本机待交给引擎：${local} 册")
    remote?.let { SearchStatusText(if (it == 0) "当前账号没有待同步进度。" else "当前账号待同步：${it} 册") }
    if (message.isNotEmpty()) SearchStatusText(message)
    if (local > 0 || remote != 0 || storageProblem) TextButton(enabled = !busy, onClick = {
        busy = true
        message = ""
        scope.launch {
            try {
                progress.handoff(gateway, port, account)
                remote = api.sync(account)
                local = progress.count(account)
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.homeLibraryMessage() }
            finally { busy = false }
        }
    }) { Text(if (busy) "同步中…" else "重试同步") }
}
