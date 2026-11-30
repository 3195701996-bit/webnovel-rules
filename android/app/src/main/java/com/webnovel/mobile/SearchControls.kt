package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

@Composable
internal fun SearchQueryHeader(
    title: String, label: String, keyword: String, edit: (String) -> Unit,
    buttonLabel: String, enabled: Boolean, submit: () -> Unit, back: () -> Unit,
    backModifier: Modifier, fieldModifier: Modifier, submitModifier: Modifier,
    save: @Composable () -> Unit,
) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        TextButton(onClick = back, modifier = backModifier) { Text("← 返回") }
        Text(title, Modifier.weight(1f).semantics { heading() },
            style = MaterialTheme.typography.titleLarge)
        save()
    }
    Row(verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
        OutlinedTextField(
            value = keyword, onValueChange = edit, label = { Text(label) },
            modifier = Modifier.weight(1f).then(fieldModifier),
            singleLine = true, shape = WnPillShape,
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
            keyboardActions = KeyboardActions(onSearch = { if (enabled) submit() }),
            colors = OutlinedTextFieldDefaults.colors(
                focusedBorderColor = WnColors.accent, unfocusedBorderColor = WnColors.line,
            ),
        )
        Button(onClick = submit, enabled = enabled, shape = WnPillShape, modifier = submitModifier) {
            Text(buttonLabel)
        }
    }
}

@Composable
internal fun SearchStatusText(text: String, modifier: Modifier = Modifier) {
    Text(text, modifier.semantics { liveRegion = LiveRegionMode.Polite },
        style = MaterialTheme.typography.bodySmall, color = WnColors.inkDim)
}

/** Keep recovery beside this result set. Long per-source diagnostics open separately. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun SearchRecovery(
    prefix: String, empty: Boolean, offline: Boolean, partial: Boolean,
    interrupted: Boolean, failure: String, details: String, retry: () -> Unit,
    selfCheck: (@Composable () -> Unit)? = null,
) {
    if (!empty && !offline && !partial && !interrupted && failure.isBlank()) return
    var showDetails by rememberSaveable(details) { mutableStateOf(false) }
    val title = when {
        offline -> "本机当前没有网络"
        interrupted -> "搜索已中断"
        failure.isNotBlank() -> failure
        partial -> "部分来源未返回"
        else -> "没有结果"
    }
    val hint = when {
        offline -> "恢复网络后可重试，已下载的作品仍可阅读。"
        interrupted || failure.isNotBlank() -> if (empty) "可用原条件重试。" else "已返回的结果仍可打开。"
        empty && partial -> "暂未取得匹配结果，可重试或换一个来源再搜。"
        empty -> "试试更短的关键词，或选择全部源再搜索。"
        else -> ""
    }
    val errorTag = "${prefix}_search_errors"
    WnHairlineCard {
        Column(Modifier.padding(horizontal = WnSpace.md, vertical = WnSpace.xs)) {
            Text(title, Modifier.semantics { liveRegion = LiveRegionMode.Polite }.then(when {
                offline -> Modifier.testTag("${prefix}_search_offline")
                interrupted -> Modifier.testTag("${prefix}_search_interrupted")
                failure.isNotBlank() -> Modifier.testTag("${prefix}_search_failure")
                partial -> Modifier.testTag(errorTag)
                else -> Modifier.testTag("${prefix}_search_empty")
            }), style = MaterialTheme.typography.titleSmall,
                color = if (offline || partial || interrupted || failure.isNotBlank()) WnColors.danger else WnColors.ink)
            if (hint.isNotBlank()) {
                Text(hint, if (offline) Modifier.testTag(errorTag) else Modifier,
                    style = MaterialTheme.typography.bodySmall, color = WnColors.inkDim)
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(WnSpace.xs)) {
                TextButton(onClick = retry, modifier = Modifier.testTag("${prefix}_search_retry")) {
                    Text("重试")
                }
                selfCheck?.invoke()
                if (details.isNotBlank()) TextButton(onClick = { showDetails = true },
                    modifier = Modifier.testTag("${prefix}_search_details")) { Text("查看原因") }
            }
        }
    }
    if (showDetails && details.isNotBlank()) {
        AlertDialog(onDismissRequest = { showDetails = false }, title = { Text("搜索详情") },
            text = { Text(details, Modifier.verticalScroll(rememberScrollState())) },
            confirmButton = { TextButton(onClick = { showDetails = false }) { Text("关闭") } })
    }
}

@Composable
internal fun SearchSelfCheckReport(report: String) {
    val modifier = Modifier.testTag("manga_search_selfcheck_result")
    if ('\n' !in report) {
        SearchStatusText(report, modifier)
        return
    }
    var expanded by rememberSaveable(report) { mutableStateOf(false) }
    TextButton(onClick = { expanded = true }, modifier = modifier.fillMaxWidth()) {
        Text(report, Modifier.weight(1f), maxLines = 2, overflow = TextOverflow.Ellipsis,
            style = MaterialTheme.typography.bodySmall)
        Text("查看全文")
    }
    if (expanded) AlertDialog(onDismissRequest = { expanded = false },
        title = { Text("漫画源自检") },
        text = { Text(report, Modifier.verticalScroll(rememberScrollState())) },
        confirmButton = { TextButton(onClick = { expanded = false }) { Text("关闭") } })
}

@Composable
internal fun NovelSearchFilters(
    expanded: Boolean, toggle: () -> Unit, enabled: Boolean,
    sources: List<Pair<String, String>>, source: String, type: String, sort: String,
    setSource: (String) -> Unit, setType: (String) -> Unit, setSort: (String) -> Unit,
    resultActions: @Composable () -> Unit,
) {
    val types = listOf("all" to "全部类型", "name" to "书名", "author" to "作者")
    val orders = listOf("default" to "相关性", "update" to "最近更新", "word" to "字数最多")
    val sourceName = sources.find { it.first == source }?.second ?: source
    Row(verticalAlignment = Alignment.CenterVertically) {
        TextButton(onClick = toggle, modifier = Modifier.testTag("novel_search_filters")) {
            Text(if (expanded) "收起筛选与排序" else "筛选与排序")
        }
        val summary = listOf(sourceName, types.find { it.first == type }?.second,
            orders.find { it.first == sort }?.second).filterNotNull().joinToString(" · ")
        Text(if (expanded) "修改条件后点搜索" else summary, Modifier.weight(1f),
            maxLines = 2, overflow = TextOverflow.Ellipsis,
            style = MaterialTheme.typography.bodySmall, color = WnColors.inkDim)
        resultActions()
    }
    if (expanded) {
        SearchFilterRow("来源", source, sources, enabled, setSource)
        SearchFilterRow("匹配", type, types, enabled, setType)
        SearchFilterRow("排序", sort, orders, enabled, setSort)
    }
}

@Composable
private fun SearchFilterRow(label: String, value: String, options: List<Pair<String, String>>,
                            enabled: Boolean, select: (String) -> Unit) {
    var expanded by remember { mutableStateOf(false) }
    Box {
        TextButton(onClick = { expanded = true }, enabled = enabled, modifier = Modifier.fillMaxWidth()) {
            Text(label, Modifier.widthIn(min = 56.dp), style = MaterialTheme.typography.bodySmall)
            Text(options.find { it.first == value }?.second ?: value, Modifier.weight(1f))
            Icon(Icons.Filled.ArrowDropDown, contentDescription = null)
        }
        DropdownMenu(expanded, onDismissRequest = { expanded = false }) {
            options.forEach { (key, title) ->
                DropdownMenuItem(text = { Text(if (key == value) "✓ $title" else title) },
                    onClick = { expanded = false; select(key) })
            }
        }
    }
}
