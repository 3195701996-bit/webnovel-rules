package com.webnovel.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp

internal fun PublicationPosition.matchesText(chapter: ChapterContent): Boolean {
    if (!anchor.matches(chapter) || offsetPx < 0) return false
    val text = if (anchor.paragraph == -1) chapter.name else chapter.paragraphs[anchor.paragraph]
    return if (anchor.paragraph >= 0 && text in chapter.images) character == 0
        else character in 0..text.length
}

@Composable
internal fun PublicationJumpDialog(message: String?, canRetry: Boolean, onRetry: () -> Unit, onDismiss: () -> Unit) {
    AlertDialog(onDismissRequest = onDismiss, title = { Text("定位阅读位置") },
        text = { if (message == null) Text("正在核对章节…") else Text(message) },
        confirmButton = { if (message != null && canRetry) TextButton(onClick = onRetry) { Text("重试") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("关闭") } })
}

@Composable
internal fun PublicationRows(
    entries: List<PublicationEntry>, pages: Boolean, han: NovelHanSettings, rules: List<NovelAlias>,
    onPick: (PublicationAnchor) -> Unit,
) {
    var query by rememberSaveable(pages) { mutableStateOf("") }
    val displayed = if (rules.isEmpty() && han.request.convert == null) emptyMap() else {
        val labels = remember(entries) { entries.map { it.label }.distinct() }
        val paragraphs = rememberHanParagraphs(labels, emptySet(), han, rules).paragraphs
        remember(paragraphs) { paragraphs.filter { it.source != it.text }.associate { it.source to it.text } }
    }
    val filtered = remember(entries, query, displayed) { filterPublicationEntries(entries, query, displayed) }
    OutlinedTextField(value = query, onValueChange = { query = it }, singleLine = true,
        label = { Text(if (pages) "筛选原书页码" else "查找入口，如正文、附录") },
        modifier = Modifier.fillMaxWidth().padding(horizontal = WnSpace.lg).testTag("publication_filter"))
    if (filtered.isEmpty()) Text("没有匹配项", modifier = Modifier.padding(WnSpace.lg))
    else LazyColumn(Modifier.fillMaxWidth().testTag("publication_rows")) {
        items(filtered) { entry ->
            Row(Modifier.fillMaxWidth().clickable { onPick(entry.anchor) }
                .padding(horizontal = WnSpace.lg, vertical = 14.dp)) {
                Text(displayed[entry.label] ?: entry.label, modifier = Modifier.weight(1f))
                val destination = if (entry.anchor.paragraph == -1) "章标题" else "第 ${entry.anchor.paragraph + 1} 段"
                Text("第 ${entry.anchor.index} 章 · $destination", style = MaterialTheme.typography.labelMedium)
            }
            HorizontalDivider()
        }
    }
}
