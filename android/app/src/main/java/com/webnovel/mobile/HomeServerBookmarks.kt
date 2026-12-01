package com.webnovel.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun HomeServerBookmarks(api: HomeLibraryApi, route: Dest.HomeLibraries, open: (Dest) -> Unit, back: () -> Unit) {
    var page by rememberSaveable { mutableIntStateOf(1) }
    var refresh by remember { mutableIntStateOf(0) }
    key(page, refresh, route) {
        var bookmarks by remember { mutableStateOf<ServerBookmarks?>(null) }
        var error by remember { mutableStateOf("") }
        LaunchedEffect(api) {
            try { bookmarks = api.bookmarks(route, page) }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.homeLibraryMessage() }
        }
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                TextButton(back) { Text("返回") }
                Text("${route.seriesName} · 服务器进度", Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineSmall)
                Text(route.connectionName)
            }
            val data = bookmarks
            if (error.isNotEmpty()) item { SearchStatusText(error); OutlinedButton({ refresh++ }) { Text("重试") } }
            else if (data == null) item { SearchStatusText("正在读取…") }
            else {
                if (data.pending > 0) item { SearchStatusText("当前账号待同步：${data.pending} 册") }
                if (data.items.isEmpty()) item { Text("此页没有服务器阅读记录。") }
                items(data.items, key = { it.book }) { record ->
                    ListItem(headlineContent = { Text(record.title) }, supportingContent = {
                        Text("第 ${record.page} / ${record.total} 页" + if (record.completed) " · 已读完" else "")
                    }, modifier = Modifier.clickable {
                        open(Dest.Manga("komga", "${route.connection}~${route.series}", 0, record.page,
                            startChapterId = record.book, startLabel = record.title, requireChapterId = true))
                    })
                }
                if (data.pages > 1 || page > 1) item { Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton({ page = minOf(page - 1, maxOf(data.pages, 1)) }, enabled = page > 1) { Text("上一页") }
                    Text("第 ${page} 页")
                    TextButton({ page++ }, enabled = page < data.pages) { Text("下一页") }
                } }
            }
        }
    }
}

@Composable
internal fun HomeImportCopy(gateway: MangaSearchGateway, ep: EngineEndpoint, work: String, enabled: Boolean, open: (String) -> Unit) {
    val api = remember(gateway, ep) { HomeLibraryApi(gateway, ep.port) }
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    TextButton(enabled = enabled && !busy, onClick = {
        busy = true
        error = ""
        scope.launch {
            try { open(api.importCopy(work)) }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.homeLibraryMessage() }
            finally { busy = false }
        }
    }) { Text(if (busy) "正在导入…" else "将完整下载的册转为独立本地 CBZ") }
    if (error.isNotEmpty()) SearchStatusText(error)
}
