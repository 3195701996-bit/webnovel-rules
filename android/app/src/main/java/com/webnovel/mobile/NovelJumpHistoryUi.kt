package com.webnovel.mobile

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.History
import androidx.compose.material3.*
import androidx.activity.ComponentActivity
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewmodel.compose.LocalViewModelStoreOwner
import androidx.lifecycle.viewmodel.compose.viewModel
import java.util.UUID
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

private class OpenNovelVisits : ViewModel() {
    val sessions = mutableMapOf<String, NovelJumpHistory>()
}

/** Rotation retains the open visit in memory. Only an opaque identifier is saved by Android. */
@Composable
internal fun rememberNovelJumpHistory(bookKey: String): NovelJumpHistory {
    val activity = LocalViewModelStoreOwner.current as? ComponentActivity
        ?: return remember(bookKey) { NovelJumpHistory() }
    val visits = viewModel<OpenNovelVisits>(activity) { OpenNovelVisits() }
    val sessionId = rememberSaveable(bookKey) { UUID.randomUUID().toString() }
    val history = remember(visits, sessionId) { visits.sessions.getOrPut(sessionId) { NovelJumpHistory() } }
    DisposableEffect(activity, visits, sessionId) {
        onDispose { if (!activity.isChangingConfigurations) visits.sessions.remove(sessionId) }
    }
    return history
}

@Composable
internal fun NovelJumpHistoryButton(onClick: () -> Unit) {
    IconButton(onClick = onClick, modifier = Modifier.testTag("novel_jump_history")) {
        Icon(Icons.Outlined.History, contentDescription = "最近跳转")
    }
}

@Composable
internal fun NovelJumpHistoryDialog(
    history: NovelJumpHistory, onPick: (Int, NovelJumpPoint) -> Unit, onDismiss: () -> Unit,
    busy: Boolean = false, error: String? = null,
) {
    val points = history.entries
    val cursor = history.cursor
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("最近跳转") },
        text = {
            Column {
                if (points.isEmpty()) {
                    Text("从目录或正文查找跳到其他位置后，可以在这里返回。")
                } else {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(
                            onClick = { onPick(cursor - 1, points[cursor - 1]) },
                            enabled = !busy && cursor > 0, modifier = Modifier.weight(1f).testTag("novel_jump_back"),
                        ) { Text("后退") }
                        OutlinedButton(
                            onClick = { onPick(cursor + 1, points[cursor + 1]) },
                            enabled = !busy && cursor < points.lastIndex,
                            modifier = Modifier.weight(1f).testTag("novel_jump_forward"),
                        ) { Text("前进") }
                    }
                    val order = points.indices.reversed().toList()
                    LazyColumn(
                        modifier = Modifier.fillMaxWidth().heightIn(max = 300.dp).weight(1f, fill = false)
                            .testTag("novel_jump_list"),
                        state = rememberLazyListState((points.lastIndex - cursor).coerceAtLeast(0)),
                    ) {
                        items(order, key = { it }) { i ->
                            val point = points[i]
                            val anchor = point.position.anchor
                            val current = i == cursor
                            val label = when {
                                anchor.paragraph < 0 -> "章首"
                                point.characterNumber > 1 -> "第 ${anchor.paragraph + 1} 段 · 第 ${point.characterNumber} 字符"
                                else -> "第 ${anchor.paragraph + 1} 段"
                            }
                            ListItem(
                                headlineContent = { Text(point.title.ifBlank { "第 ${anchor.index} 章" },
                                    maxLines = 2, overflow = TextOverflow.Ellipsis) },
                                supportingContent = { Text(if (current) "$label · 当前" else label) },
                                modifier = Modifier.fillMaxWidth().testTag("novel_jump_row_$i")
                                    .semantics { selected = current }
                                    .clickable(enabled = !busy && !current) { onPick(i, point) },
                            )
                        }
                    }
                }
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (!error.isNullOrBlank()) Text(error, color = MaterialTheme.colorScheme.error)
            }
        },
        confirmButton = { TextButton(onClick = onDismiss) { Text("关闭") } },
    )
}
