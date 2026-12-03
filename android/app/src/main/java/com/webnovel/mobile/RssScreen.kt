package com.webnovel.mobile

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.toggleable
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.Alignment
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import java.net.URI
import java.net.URISyntaxException
import java.text.DateFormat
import java.text.ParsePosition
import java.text.SimpleDateFormat
import java.util.Locale
import java.util.TimeZone
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull

// All call sites format on the UI thread. java.text also supports Android 7.
internal class RssDates(locale: Locale, zone: TimeZone) {
    private val iso = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ssZ", Locale.US).apply { isLenient = false }
    private val local = DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT, locale)
        .apply { timeZone = zone }

    fun label(stamp: String): String {
        val match = utcStamp.matchEntire(stamp) ?: return ""
        val offset = match.groupValues[2].replace("Z", "+0000").replace(":", "")
        val date = iso.parse(match.groupValues[1] + offset, ParsePosition(0)) ?: return ""
        return local.format(date)
    }

    fun lastCheck(feed: RssFeed, updatedLabel: String): String = label(feed.lastChecked)
        .takeIf { feed.error.isNotBlank() || it != updatedLabel }.orEmpty()

    private companion object {
        val utcStamp = Regex("""(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})""")
    }
}

@Composable
private fun rememberRssDates(): RssDates {
    val locale = LocalConfiguration.current.locales[0]
    val zone = TimeZone.getDefault()
    return remember(locale, zone) { RssDates(locale, zone) }
}

internal fun rssOriginalUrl(link: String): String? {
    val authority = try {
        URI(link).rawAuthority ?: return null
    } catch (_: URISyntaxException) {
        return null
    }
    // Reject even an empty user-info component before canonicalizing the HTTP(S) URL.
    if ('@' in authority) return null
    return link.toHttpUrlOrNull()?.toString()
}

internal class RssRequest {
    var busy by mutableStateOf(false)
        private set
    var error by mutableStateOf("")

    suspend fun run(action: suspend () -> Unit) {
        if (busy) return
        busy = true
        error = ""
        try {
            action()
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (e: Exception) {
            error = e.message ?: "请求失败，请重试"
        } finally {
            busy = false
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun RssLayout(title: String, back: () -> Unit, busy: Boolean, error: String, backTag: String = "rss_back",
                      content: @Composable ColumnScope.() -> Unit) {
    Scaffold(topBar = {
        TopAppBar(title = { Text(title, maxLines = 1, overflow = TextOverflow.Ellipsis) },
            navigationIcon = { TextButton(back, Modifier.testTag(backTag)) { Text("返回") } })
    }) { insets ->
        Column(Modifier.padding(insets).fillMaxSize()) {
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (error.isNotBlank()) Text(error, Modifier.padding(horizontal = 16.dp).testTag("rss_error"),
                color = MaterialTheme.colorScheme.error)
            content()
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun RssScreen(gateway: MangaSearchGateway, ep: EngineEndpoint, openAudio: (String) -> Unit, back: () -> Unit) {
    val dates = rememberRssDates()
    val api = remember(gateway, ep) { RssApi(gateway, ep.port) }
    val scope = rememberCoroutineScope()
    val request = remember(api) { RssRequest() }
    var feeds by remember(api) { mutableStateOf<List<RssFeed>?>(null) }
    var selected by rememberSaveable { mutableStateOf<String?>(null) }
    var outlineOpen by rememberSaveable { mutableStateOf(false) }
    var issueOpen by rememberSaveable { mutableStateOf(false) }
    var address by rememberSaveable { mutableStateOf("") }
    var deleteId by rememberSaveable { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf("") }
    val listState = rememberLazyListState()
    suspend fun load() = request.run { feeds = api.feeds() }
    fun update(feed: RssFeed) {
        val previous = feeds.orEmpty()
        feeds = if (previous.any { it.id == feed.id }) previous.map { if (it.id == feed.id) feed else it }
            else previous + feed
    }
    LaunchedEffect(api) { load() }

    BackHandler(onBack = back)
    if (outlineOpen) {
        RssOutlineScreen(gateway, ep) { outlineOpen = false; scope.launch { load() } }
        return
    }
    if (issueOpen) {
        RssIssueScreen(ep, feeds.orEmpty()) { reloadList ->
            issueOpen = false
            if (reloadList) scope.launch { load() }
        }
        return
    }
    val feed = feeds?.firstOrNull { it.id == selected }
    if (feed != null) {
        key(feed.id) {
            RssEntries(api, feed, ::update, openAudio, write = request, launchWrite = { action ->
                scope.launch { request.run(action) }
            }, back = { selected = null })
        }
        return
    }

    RssLayout("RSS 订阅", back, request.busy, request.error) {
        val rows = feeds
        if (rows == null) {
            if (!request.busy && request.error.isNotEmpty()) TextButton({ scope.launch { load() } }) { Text("重试") }
        } else {
            LazyColumn(Modifier.fillMaxSize().testTag("rss_feeds"), state = listState,
                contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                item {
                    OutlinedTextField(address, { address = it }, Modifier.fillMaxWidth().testTag("rss_url"),
                        enabled = !request.busy, label = { Text("RSS / Atom 地址") }, singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri))
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(enabled = !request.busy && address.isNotBlank(), modifier = Modifier.testTag("rss_add"),
                            onClick = {
                                scope.launch { request.run {
                                    notice = ""
                                    val (addedFeed, added) = api.add(address)
                                    update(addedFeed)
                                    address = ""
                                    notice = if (added) "已添加订阅" else "已订阅此信息源"
                                } }
                            }) { Text("添加订阅") }
                        OutlinedButton({ outlineOpen = true }, enabled = !request.busy) { Text("迁移订阅") }
                        OutlinedButton({ issueOpen = true }, Modifier.testTag("rss_issue_open"),
                            enabled = rows.isNotEmpty() && !request.busy) { Text("制作离线期刊") }
                    }
                    if (notice.isNotEmpty()) Text(notice)
                }
                if (rows.isEmpty()) item { Text("还没有 RSS 订阅") }
                items(rows, key = { it.id }) { row ->
                    Column {
                        Column(Modifier.fillMaxWidth().testTag("rss_feed_${row.id}").clickable(enabled = !request.busy) {
                            request.error = ""
                            notice = ""
                            selected = row.id
                        }.padding(vertical = 8.dp)) {
                            Text(row.title, style = MaterialTheme.typography.titleMedium)
                            Text(row.url, style = MaterialTheme.typography.bodySmall, maxLines = 2,
                                overflow = TextOverflow.Ellipsis)
                            Text("${row.unread} 条未读 · 共 ${row.count} 条")
                            val updated = dates.label(row.updatedAt)
                            val checked = dates.lastCheck(row, updated)
                            if (updated.isNotEmpty()) Text("上次更新 $updated", style = MaterialTheme.typography.bodySmall)
                            if (checked.isNotEmpty()) Text("上次检查 $checked", style = MaterialTheme.typography.bodySmall)
                            if (row.error.isNotBlank() && row.error != request.error) Text(row.error, color = MaterialTheme.colorScheme.error)
                        }
                        Row {
                            TextButton(enabled = !request.busy, modifier = Modifier.testTag("rss_refresh_${row.id}"),
                                onClick = {
                                    scope.launch { request.run {
                                        notice = ""
                                        val result = api.refresh(row.id)
                                        update(result.feed)
                                        request.error = result.error
                                    } }
                                }) { Text("刷新") }
                            TextButton({ deleteId = row.id }, Modifier.testTag("rss_delete_${row.id}"),
                                enabled = !request.busy) { Text("取消订阅") }
                        }
                        HorizontalDivider()
                    }
                }
            }
        }
    }
    feeds?.firstOrNull { it.id == deleteId }?.let { row ->
        AlertDialog(onDismissRequest = { deleteId = null }, title = { Text("取消订阅？") },
            text = { Text("将移除「${row.title}」及其缓存文章。") },
            confirmButton = { TextButton({
                deleteId = null
                scope.launch { request.run {
                    api.delete(row.id)
                    feeds = feeds.orEmpty().filterNot { it.id == row.id }
                    notice = "已取消订阅"
                } }
            }, Modifier.testTag("rss_delete_confirm")) { Text("确认取消订阅") } },
            dismissButton = { TextButton({ deleteId = null }, Modifier.testTag("rss_delete_cancel")) { Text("取消") } })
    }
}

@Composable
private fun RssEntries(api: RssApi, feed: RssFeed, updateFeed: (RssFeed) -> Unit, openAudio: (String) -> Unit, write: RssRequest,
                       launchWrite: (suspend () -> Unit) -> Unit, back: () -> Unit) {
    val dates = rememberRssDates()
    var unread by rememberSaveable { mutableStateOf(false) }
    var entryId by rememberSaveable { mutableStateOf<String?>(null) }
    var openedIndex by rememberSaveable { mutableIntStateOf(0) }
    val selected = entryId
    val navigateBack: () -> Unit = { if (selected == null) back() else entryId = null }
    BackHandler(onBack = navigateBack)
    key(unread) {
        val scope = rememberCoroutineScope()
        val request = remember(api) { RssRequest() }
        val listState = rememberLazyListState()
        var page by remember(api) { mutableStateOf<RssPage?>(null) }
        // Restore only the page depth and scroll anchor in the Activity bundle.
        // Rehydrate metadata from the local engine before laying out the restored list.
        var depth by rememberSaveable { mutableIntStateOf(1) }
        suspend fun load(restore: Boolean) = request.run {
            val pages = if (restore) depth else 1
            var loaded = if (restore) null else page
            var loadedDepth = if (restore) 0 else depth
            for (i in 0 until pages) {
                val offset = if (loaded == null) 0 else loaded.nextOffset ?: break
                val (currentFeed, newPage) = api.entries(feed.id, offset, unread)
                updateFeed(currentFeed)
                loaded = loaded?.append(newPage) ?: newPage
                loadedDepth++
            }
            page = loaded
            depth = loadedDepth
        }
        LaunchedEffect(api) { load(restore = true) }

        if (selected != null && page != null) {
            key(selected) {
                RssReader(api, feed.id, selected, write, updateFeed, openAudio, mark = { read, onSuccess ->
                    launchWrite {
                        val (updatedFeed, updatedEntry) = api.mark(feed.id, selected, read)
                        updateFeed(updatedFeed)
                        page = page?.update(updatedEntry, unread, openedIndex)
                        onSuccess(updatedEntry)
                    }
                }, back = { entryId = null })
            }
        } else {
            RssLayout(feed.title, navigateBack, request.busy || write.busy, request.error.ifBlank { write.error }) {
                Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(!unread, { unread = false }, label = { Text("全部") },
                        enabled = !request.busy && !write.busy, modifier = Modifier.testTag("rss_filter_all"))
                    FilterChip(unread, { unread = true }, label = { Text("仅未读") },
                        enabled = !request.busy && !write.busy, modifier = Modifier.testTag("rss_filter_unread"))
                }
                Row(Modifier.padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Row(Modifier.weight(1f).toggleable(feed.fullText, enabled = !request.busy && !write.busy,
                        role = Role.Switch, onValueChange = { enabled -> launchWrite {
                            updateFeed(api.fullText(feed.id, enabled))
                        } }).testTag("rss_full_text"), verticalAlignment = Alignment.CenterVertically) {
                        Text("补取原站全文", Modifier.weight(1f))
                        Switch(feed.fullText, onCheckedChange = null)
                    }
                    TextButton(onClick = { launchWrite {
                        val result = api.refresh(feed.id)
                        updateFeed(result.feed)
                        load(restore = true)
                        write.error = result.error
                    } }, enabled = !request.busy && !write.busy) { Text("刷新订阅") }
                }
                val current = page
                if (current == null) {
                    if (request.error.isNotEmpty()) TextButton({ scope.launch { load(restore = true) } }) { Text("重试") }
                } else {
                    LazyColumn(Modifier.fillMaxSize().testTag("rss_entries"), state = listState,
                        contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp)) {
                        if (current.items.isEmpty()) item { Text(if (unread) "没有未读文章" else "暂无文章") }
                        itemsIndexed(current.items, key = { _, row -> row.id }) { index, row ->
                            Column(Modifier.fillMaxWidth().testTag("rss_entry_${row.id}")
                                .clickable(enabled = !request.busy && !write.busy) {
                                    openedIndex = index
                                    write.error = ""
                                    entryId = row.id
                                }.padding(vertical = 12.dp)) {
                                Text(row.title, style = MaterialTheme.typography.titleMedium)
                                Text(listOf(if (row.read) "已读" else "未读", if (row.hasAudio) "音频附件" else "", row.author, dates.label(row.published))
                                    .filter(String::isNotBlank).joinToString(" · "), style = MaterialTheme.typography.bodySmall)
                            }
                            HorizontalDivider()
                        }
                        if (current.nextOffset != null) item {
                            OutlinedButton({ scope.launch { load(restore = false) } }, Modifier.testTag("rss_more"),
                                enabled = !request.busy && !write.busy) { Text("加载更多") }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun RssReader(api: RssApi, fid: String, eid: String, write: RssRequest, updateFeed: (RssFeed) -> Unit,
                      openAudio: (String) -> Unit, mark: (Boolean, (RssEntry) -> Unit) -> Unit, back: () -> Unit) {
    val dates = rememberRssDates()
    val request = remember(api) { RssRequest() }
    val scope = rememberCoroutineScope()
    var article by remember(api) { mutableStateOf<RssArticle?>(null) }
    var drawn by remember { mutableStateOf(false) }
    var autoHandled by rememberSaveable { mutableStateOf(false) }
    suspend fun load() = request.run {
        val detail = api.article(fid, eid)
        updateFeed(detail.feed)
        article = detail
    }
    fun setRead(read: Boolean) {
        mark(read) { updated ->
            autoHandled = true
            article = article?.copy(entry = updated)
        }
    }
    LaunchedEffect(api) { load() }
    LaunchedEffect(drawn) {
        if (drawn && !autoHandled && article?.entry?.read == false && !article?.text.isNullOrBlank()) setRead(true)
    }
    RssLayout("阅读文章", back, request.busy || write.busy, request.error.ifBlank { write.error }) {
        val detail = article
        if (detail == null) {
            if (request.error.isNotEmpty()) TextButton({ scope.launch { load() } }) { Text("重试") }
        } else {
            val blocks = remember(detail.text) { rssTextBlocks(detail.text.ifBlank { "此条目未提供正文" }) }
            val original = remember(detail.entry.link) { rssOriginalUrl(detail.entry.link) }
            LazyColumn(Modifier.fillMaxSize().testTag("rss_article"), contentPadding = PaddingValues(16.dp)) {
                item {
                    val context = LocalContext.current
                    var openFailed by rememberSaveable(original) { mutableStateOf(false) }
                    Text(detail.entry.title, style = MaterialTheme.typography.headlineSmall)
                    val byline = listOf(detail.entry.sourceLabel, if (detail.entry.originFailed) "未能补取原文" else "",
                        detail.entry.author, dates.label(detail.entry.published))
                        .filter(String::isNotBlank).joinToString(" · ")
                    if (byline.isNotEmpty()) Text(byline, style = MaterialTheme.typography.bodySmall)
                    Row {
                        TextButton({ setRead(!detail.entry.read) }, Modifier.testTag("rss_toggle_read"),
                            enabled = drawn && !write.busy) { Text(if (detail.entry.read) "标为未读" else "标为已读") }
                        if (original != null) TextButton(onClick = {
                            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(original)).addCategory(Intent.CATEGORY_BROWSABLE)
                            openFailed = try {
                                context.startActivity(intent)
                                false
                            } catch (_: ActivityNotFoundException) {
                                true
                            } catch (_: SecurityException) {
                                true
                            }
                        }, modifier = Modifier.testTag("rss_open_original")) { Text("打开原文") }
                    }
                    if (openFailed && original != null) {
                        Text("无法打开原文，可长按复制以下地址。", Modifier.testTag("rss_original_error"))
                        SelectionContainer { Text(original, style = MaterialTheme.typography.bodySmall) }
                    }
                }
                if (detail.entry.hasAudio) item { RssEpisodeAudio(api, fid, eid, openAudio) }
                itemsIndexed(blocks) { index, block ->
                    val tag = if (index == 0) "rss_article_text" else "rss_article_text_$index"
                    SelectionContainer {
                        Text(block, Modifier.testTag(tag).drawWithContent {
                            drawContent()
                            if (!drawn) drawn = true
                        }, style = MaterialTheme.typography.bodyLarge)
                    }
                }
                if (original != null) item {
                    SelectionContainer { Text(original, style = MaterialTheme.typography.bodySmall) }
                }
            }
        }
    }
}

// Keep long bulletins within Compose text layout limits. Prefer paragraph boundaries
// and preserve every character, including supplementary Unicode characters.
internal fun rssTextBlocks(text: String): List<String> = buildList {
    var start = 0
    while (start < text.length) {
        var end = (start + 4096).coerceAtMost(text.length)
        if (end < text.length) {
            val newline = text.substring(start, end).lastIndexOf('\n')
            if (newline >= 0) end = start + newline + 1
            else if (text[end - 1].isHighSurrogate() && text[end].isLowSurrogate()) end--
        }
        add(text.substring(start, end))
        start = end
    }
}
