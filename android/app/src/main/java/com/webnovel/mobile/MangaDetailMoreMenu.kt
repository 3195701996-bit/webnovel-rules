package com.webnovel.mobile

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

internal enum class MangaDetailPane(val title: String) {
    Catalog("漫画详情"), Tools("更多操作"), Download("选择下载"), Manage("管理本地章节")
}

@Composable
internal fun MangaDetailPanes(pane: MangaDetailPane, summary: @Composable () -> Unit,
    listState: LazyListState, content: LazyListScope.() -> Unit) {
    val window = LocalConfiguration.current
    val sideBySide = pane == MangaDetailPane.Catalog && window.screenWidthDp >= 840 && window.screenHeightDp >= 600
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Row(Modifier.widthIn(max = if (sideBySide) 1200.dp else 960.dp).fillMaxSize()) {
            if (sideBySide) {
                Column(Modifier.weight(1f).verticalScroll(rememberScrollState())
                    .testTag("detail_summary")) { summary() }
            }
            LazyColumn(Modifier.weight(if (sideBySide) 1.7f else 1f).testTag("manga_detail_list"),
                state = listState, contentPadding = PaddingValues(bottom = 24.dp)) {
                if (pane == MangaDetailPane.Catalog && !sideBySide) {
                    item(key = "summary") { Column { summary() } }
                }
                content()
            }
        }
    }
}

@Composable
internal fun MangaDetailChapterLabel(title: String, status: String, modifier: Modifier,
    statusColor: Color, statusModifier: Modifier = Modifier) {
    BoxWithConstraints(modifier) {
        val statusLabel = @Composable {
            Text(status, statusModifier, style = MaterialTheme.typography.labelSmall, color = statusColor)
        }
        if (maxWidth < 200.dp * LocalDensity.current.fontScale) {
            Column {
                Text(title, style = MaterialTheme.typography.bodyMedium)
                statusLabel()
            }
        } else {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(title, Modifier.weight(1f).padding(end = 8.dp), maxLines = 3,
                    overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodyMedium)
                statusLabel()
            }
        }
    }
}

@Composable
internal fun DetailSection(title: String) {
    HorizontalDivider()
    Text(title, Modifier.padding(horizontal = 16.dp, vertical = 8.dp).semantics { heading() },
        style = MaterialTheme.typography.titleMedium)
}

@Composable
internal fun MangaDetailFileActions(onRemove: () -> Unit, onCopyCatalog: () -> Unit,
    enabled: Boolean, onLocalMedia: () -> Unit, onDuplicates: () -> Unit, onTransfer: (() -> Unit)?,
    onMetadataCbz: (() -> Unit)?, onEinkExport: (() -> Unit)?) {
    Column(Modifier.fillMaxWidth()) {
        TextButton(onClick = onLocalMedia, enabled = enabled, modifier = Modifier.testTag("manage_local_media")) {
            Text("本地缓存管理")
        }
        if (onTransfer != null) TextButton(onClick = onTransfer, enabled = enabled) { Text("转移这本书") }
        TextButton(onClick = { onMetadataCbz?.invoke() }, enabled = enabled && onMetadataCbz != null) { Text("导出带书目信息的 CBZ") }
        TextButton(onClick = { onEinkExport?.invoke() }, enabled = enabled && onEinkExport != null) { Text("墨水屏导出") }
        TextButton(onClick = onDuplicates, enabled = enabled) { Text("核对本地重复页") }
        TextButton(onClick = onCopyCatalog, enabled = enabled, modifier = Modifier.testTag("copy_catalog_report")) {
            Text("复制章节核对信息")
        }
        TextButton(onClick = onRemove, enabled = enabled) { Text("从书库移除", color = MaterialTheme.colorScheme.error) }
    }
}


@Composable
internal fun MangaDetailCoverDialog(cover: String, loader: coil.ImageLoader, onClose: () -> Unit) {
    if (cover.isEmpty()) return
    androidx.compose.ui.window.Dialog(onDismissRequest = onClose,
        properties = androidx.compose.ui.window.DialogProperties(usePlatformDefaultWidth = false)) {
        Column(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.surface).safeDrawingPadding()) {
            TextButton(onClick = onClose) { Text("关闭完整封面") }
            coil.compose.SubcomposeAsyncImage(model = cover, imageLoader = loader, contentDescription = "完整封面",
                contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize().testTag("full_cover"),
                loading = { Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() } },
                error = { Box(Modifier.fillMaxSize(), Alignment.Center) { Text("封面加载失败") } })
        }
    }
}
