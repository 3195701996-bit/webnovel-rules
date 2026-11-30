package com.webnovel.mobile

import android.net.Uri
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

internal data class PublicationJump(val position: PublicationPosition, val origin: PublicationPosition?)

// Fetch even on a same-chapter jump or a return. The ordinary reader's prefetch
// cache can describe a previous TOC or a previous revision of the same chapter.
@Composable
internal fun PublicationJumpDialog(
    jump: PublicationJump, gateway: EngineGateway, ep: EngineEndpoint, bookKey: String,
    onRead: (ChapterContent) -> Unit, onDismiss: () -> Unit,
) {
    var attempt by remember { mutableIntStateOf(0) }
    var error by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(jump, attempt) {
        error = null
        val anchor = jump.position.anchor
        val path = bookPath(bookKey, "/chapter/${anchor.index}?chapter_url=${Uri.encode(anchor.url)}")
        val result = gateway.httpText(ep.port, path)
        val chapter = if (result.ok) EngineData.chapter(result.body) else null
        when {
            result.code == 409 || result.code == 404 -> error = "原章节已移除或无法唯一定位，请重新选择。"
            chapter == null -> error = "章节加载失败（HTTP ${result.code}）"
            !anchor.matches(chapter) -> error = "章节内容或位置已变化，请重新选择。"
            else -> onRead(chapter)
        }
    }
    val message = error
    AlertDialog(onDismissRequest = onDismiss, title = { Text("定位阅读位置") },
        text = { if (message == null) Text("正在核对章节…") else Text(message) },
        confirmButton = { if (message != null) TextButton(onClick = { attempt++ }) { Text("重试") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("关闭") } })
}

@Composable
internal fun PublicationRows(entries: List<PublicationEntry>, pages: Boolean, onPick: (PublicationAnchor) -> Unit) {
    var query by rememberSaveable(pages) { mutableStateOf("") }
    val filtered = remember(entries, query) { filterPublicationEntries(entries, query) }
    OutlinedTextField(value = query, onValueChange = { query = it }, singleLine = true,
        label = { Text(if (pages) "筛选原书页码" else "查找入口，如正文、附录") },
        modifier = Modifier.fillMaxWidth().padding(horizontal = WnSpace.lg).testTag("publication_filter"))
    if (filtered.isEmpty()) Text("没有匹配项", modifier = Modifier.padding(WnSpace.lg))
    else LazyColumn(Modifier.fillMaxWidth().testTag("publication_rows")) {
        items(filtered) { entry ->
            Row(Modifier.fillMaxWidth().clickable { onPick(entry.anchor) }
                .padding(horizontal = WnSpace.lg, vertical = 14.dp)) {
                Text(entry.label, modifier = Modifier.weight(1f))
                val destination = if (entry.anchor.paragraph == -1) "章标题" else "第 ${entry.anchor.paragraph + 1} 段"
                Text("第 ${entry.anchor.index} 章 · $destination", style = MaterialTheme.typography.labelMedium)
            }
            HorizontalDivider()
        }
    }
}
