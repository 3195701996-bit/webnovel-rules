package com.webnovel.mobile

import android.content.ActivityNotFoundException
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.launch

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun RssIssueScreen(ep: EngineEndpoint, feeds: List<RssFeed>, back: (reloadList: Boolean) -> Unit) {
    val model: RssIssueBuilder = viewModel()
    val context = LocalContext.current.applicationContext
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    val listState = rememberLazyListState()
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/epub+zip")) { uri ->
        model.save(context, ep, uri)
    }
    val draft = model.draft
    val enabled = !model.locked
    val issue = model.preview
    val validation = remember(draft) { draft.validationError() }

    fun close() {
        val reloadList = model.missingFeed
        model.leave()
        back(reloadList)
    }
    BackHandler(onBack = ::close)
    LaunchedEffect(issue) { if (issue != null) listState.scrollToItem(0) }

    RssLayout("制作离线期刊", ::close, model.previewing || model.writing, "", backTag = "rss_issue_back") {
        Column(Modifier.fillMaxSize().imePadding()) {
            LazyColumn(Modifier.weight(1f).fillMaxWidth().testTag("rss_issue_form"), state = listState,
                contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (issue != null) item(key = "preview") { IssueSummary(issue) }
                item(key = "title") {
                    IssueField("期刊名称", "rss_issue_title", draft.title, enabled) {
                        model.edit(draft.copy(title = it))
                    }
                }
                item(key = "sources") {
                    Text("订阅源（已选 " + draft.feeds.size + "/32）", style = MaterialTheme.typography.titleMedium)
                    Text("按勾选顺序分组，每组从最新文章开始。", style = MaterialTheme.typography.bodySmall)
                }
                items(feeds, key = { "feed-" + it.id }) { feed ->
                    val selected = draft.feeds.indexOf(feed.id)
                    val label = if (selected < 0) feed.title else "${selected + 1}. ${feed.title}"
                    IssueToggle(label, "rss_issue_feed_" + feed.id, selected >= 0,
                        enabled && (selected >= 0 || draft.feeds.size < 32)) { checked ->
                        val ids = if (checked) draft.feeds + feed.id else draft.feeds - feed.id
                        model.edit(draft.copy(feeds = ids))
                    }
                }
                item(key = "unread") {
                    HorizontalDivider()
                    IssueToggle("仅收录未读文章", "rss_issue_unread", draft.unread, enabled) {
                        model.edit(draft.copy(unread = it))
                    }
                }
                item(key = "dates") {
                    Text("发布日期（UTC）", style = MaterialTheme.typography.titleMedium)
                    Text("可留空。填写 yyyy-MM-dd，包含起止当天，并跳过无日期文章。", style = MaterialTheme.typography.bodySmall)
                }
                item(key = "since") {
                    IssueField("开始日期", "rss_issue_since", draft.since, enabled) { model.edit(draft.copy(since = it)) }
                }
                item(key = "until") {
                    IssueField("结束日期", "rss_issue_until", draft.until, enabled) { model.edit(draft.copy(until = it)) }
                }
                item(key = "limit") {
                    IssueField("每个订阅最多收录的最新篇数", "rss_issue_limit", draft.limit, enabled, KeyboardType.Number) {
                        model.edit(draft.copy(limit = it))
                    }
                }
                item(key = "order") {
                    Text("阅读顺序", style = MaterialTheme.typography.titleMedium)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        for (order in RssIssueOrder.entries) {
                            FilterChip(selected = order == draft.order, enabled = enabled,
                                onClick = { model.edit(draft.copy(order = order)) },
                                label = { Text(order.label) }, modifier = Modifier.testTag("rss_issue_order_" + order.value))
                        }
                    }
                    Text("仅收录已缓存的正文。无日期文章排在最后。", style = MaterialTheme.typography.bodySmall)
                }
            }
            HorizontalDivider()
            Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp)) {
                val error = model.error.ifEmpty { validation.orEmpty() }
                if (error.isNotEmpty()) Text(error, Modifier.testTag("rss_issue_error"), color = MaterialTheme.colorScheme.error)
                if (model.writing) Text("正在保存期刊…")
                if (model.notice.isNotEmpty()) Text(model.notice, Modifier.testTag("rss_issue_notice"))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton({
                        focus.clearFocus()
                        scope.launch { model.loadPreview { previewRssIssue(ep, it) } }
                    }, Modifier.testTag("rss_issue_preview"), enabled = enabled && !model.previewing && validation == null) {
                        Text("预览")
                    }
                    Button({
                        val name = model.beginPicker() ?: return@Button
                        try {
                            picker.launch(name)
                        } catch (_: ActivityNotFoundException) {
                            model.pickerUnavailable()
                        }
                    }, Modifier.testTag("rss_issue_save"), enabled = model.canSave) { Text("保存 EPUB") }
                }
            }
        }
    }
}

@Composable
private fun IssueField(label: String, tag: String, value: String, enabled: Boolean,
                       keyboard: KeyboardType = KeyboardType.Text, change: (String) -> Unit) {
    OutlinedTextField(value, change, Modifier.fillMaxWidth().testTag(tag), enabled = enabled,
        label = { Text(label) }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = keyboard))
}

@Composable
private fun IssueToggle(label: String, tag: String, checked: Boolean, enabled: Boolean, change: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().testTag(tag).toggleable(checked, enabled = enabled, role = Role.Checkbox,
        onValueChange = change).heightIn(min = 48.dp), verticalAlignment = Alignment.CenterVertically) {
        Checkbox(checked = checked, enabled = enabled, onCheckedChange = null)
        Text(label, Modifier.padding(start = 12.dp))
    }
}

@Composable
private fun IssueSummary(issue: RssIssuePreview) {
    var allSources by remember(issue) { mutableStateOf(false) }
    Column(Modifier.fillMaxWidth().testTag("rss_issue_result"), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(issue.title, style = MaterialTheme.typography.titleMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
        Text("共 ${issue.total} 篇", Modifier.testTag("rss_issue_total"))
        if (issue.total == 0) Text("没有符合条件的缓存正文，请调整筛选条件。")
        for (source in if (allSources) issue.sources else issue.sources.take(3)) {
            Text("${source.title} · ${source.count} 篇", style = MaterialTheme.typography.bodySmall, maxLines = 1,
                overflow = TextOverflow.Ellipsis)
        }
        if (issue.sources.size > 3) TextButton({ allSources = !allSources }) {
            Text(if (allSources) "收起订阅明细" else "查看全部 ${issue.sources.size} 个订阅")
        }
        if (issue.sample.isNotEmpty()) {
            Text("开篇文章", style = MaterialTheme.typography.titleSmall)
            for ((index, article) in issue.sample.withIndex()) {
                Row(Modifier.fillMaxWidth().testTag("rss_issue_sample_$index"),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("${index + 1}. ${article.title}", Modifier.weight(2f), style = MaterialTheme.typography.bodySmall,
                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(article.sourceTitle, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall,
                        maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
            }
        }
        HorizontalDivider()
    }
}
