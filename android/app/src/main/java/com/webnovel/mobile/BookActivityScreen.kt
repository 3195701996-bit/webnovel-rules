package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

@Composable
internal fun BookActivityEntry(open: (() -> Unit)?) {
    if (open != null) TextButton(onClick = open, modifier = Modifier.testTag("book_activity_entry")) { Text("阅读活动") }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun BookActivityScreen(page: BookActivityPage, gateway: MangaSearchGateway, ep: EngineEndpoint?,
                                back: () -> Unit, connect: () -> Unit) {
    val queue = BookSessionQueue.get(LocalContext.current)
    val zone = rememberStatsDate().first
    var ascending by rememberSaveable(page.book) { mutableStateOf(false) }
    Scaffold(topBar = { TopAppBar(title = { Text("阅读活动") }, navigationIcon = {
        TextButton(onClick = back) { Text("返回详情") }
    }) }) { pad ->
        key(page.book, zone, ascending, ep?.port) {
            val rows = remember { mutableStateListOf<BookEvent>() }
            val seen = remember { HashSet<String>() }
            var next by remember { mutableStateOf<String?>(null) }
            var attempt by remember { mutableIntStateOf(0) }
            var loading by remember { mutableStateOf(true) }
            var error by remember { mutableStateOf("") }
            var pending by remember { mutableIntStateOf(0) }
            var paged by remember { mutableStateOf(false) }
            var syncAttempt by remember { mutableIntStateOf(0) }
            var syncing by remember { mutableStateOf(false) }
            var syncError by remember { mutableStateOf("") }
            val time = remember(zone) { SimpleDateFormat("HH:mm", Locale.getDefault()).apply { timeZone = TimeZone.getTimeZone(zone) } }
            fun refresh() {
                rows.clear()
                seen.clear()
                next = null
                paged = false
                attempt++
            }
            val queueChange by queue.changes.collectAsState()
            LaunchedEffect(queueChange, syncAttempt) {
                syncError = ""
                try {
                    pending = queue.count(page.book)
                    if (ep != null && pending > 0) {
                        syncing = true
                        queue.flush(gateway, ep.port, page.book)
                        pending = queue.count(page.book)
                        if (pending == 0 && !paged) refresh()
                    }
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { syncError = e.message ?: "本机待同步记录暂不可用" }
                finally { syncing = false }
            }
            // Load the requested page independently of a long offline delivery queue.
            LaunchedEffect(attempt) {
                error = ""
                loading = true
                try {
                    if (ep != null) {
                        val batch = fetchBookActivity(gateway, ep.port, page.book, zone, if (ascending) "asc" else "desc", next)
                        rows.addAll(batch.rows.filter { seen.add(it.id) })
                        next = batch.next
                    }
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { error = e.message ?: "读取记录失败" }
                finally { loading = false }
            }
            LazyColumn(Modifier.padding(pad).fillMaxSize().testTag("book_activity_list"), contentPadding = PaddingValues(16.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)) {
                item {
                    Text(page.title, style = MaterialTheme.typography.titleLarge)
                    if (ep != null) {
                        TextButton(onClick = { ascending = !ascending }) {
                            Text(if (ascending) "最早在前 · 切换顺序" else "最近在前 · 切换顺序")
                        }
                        TextButton(enabled = !loading, onClick = ::refresh) {
                            Text("刷新活动")
                        }
                    }
                    if (pending > 0) Text("本机有 $pending 条阅读会话待同步")
                    if (syncError.isNotEmpty()) Text(syncError, color = MaterialTheme.colorScheme.error)
                }
                itemsIndexed(rows, key = { _, event -> event.id }) { i, event ->
                    Column(Modifier.fillMaxWidth().testTag("book_event_${event.id}")) {
                        if (i == 0 || rows[i - 1].day != event.day) Text(event.day, Modifier.semantics { heading() },
                            style = MaterialTheme.typography.titleMedium)
                        Text("${time.format(Date(event.time))}  ${event.label}", style = MaterialTheme.typography.bodyLarge)
                        if (event.detail.isNotBlank()) Text(event.detail, style = MaterialTheme.typography.bodyMedium)
                    }
                }
                item {
                    when {
                        ep == null -> {
                            Text("本机引擎未连接，暂时无法读取本书活动。")
                            TextButton(onClick = connect) { Text("重新连接") }
                        }
                        loading -> Text("正在读取活动…")
                        error.isNotBlank() -> {
                            Text(error, color = MaterialTheme.colorScheme.error)
                            TextButton(onClick = { attempt++ }) { Text("重试") }
                        }
                        next != null -> OutlinedButton(onClick = { paged = true; loading = true; attempt++ }) { Text("加载更多") }
                        rows.isEmpty() -> Text("本版本暂无带日期的活动记录。")
                    }
                    if (ep != null && !syncing && (pending > 0 || syncError.isNotEmpty())) {
                        TextButton(onClick = { syncAttempt++ }) { Text("重试同步") }
                    }
                }
            }
        }
    }
}
