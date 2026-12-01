package com.webnovel.mobile

import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.*
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

/** The catalogue starts with its filter header, followed by the current chapter rows. */
@Composable
internal fun NovelDetailPanes(
    information: @Composable (openCatalog: () -> Unit) -> Unit,
    catalog: LazyListScope.(heading: Modifier, locateChapter: (Int) -> Unit) -> Unit,
) {
    val singleList = rememberLazyListState()
    val catalogList = rememberLazyListState()
    BoxWithConstraints(Modifier.fillMaxSize()) {
        val split = maxWidth >= 840.dp && maxWidth / LocalDensity.current.fontScale >= 640.dp
        val list = if (split) catalogList else singleList
        val catalogHeader = if (split) 0 else 1
        val focus = LocalFocusManager.current
        val heading = remember { FocusRequester() }
        val headingModifier = Modifier.focusRequester(heading).focusable()
        var destination by remember { mutableStateOf<Int?>(null) }
        LaunchedEffect(destination, split) {
            val index = destination ?: return@LaunchedEffect
            list.scrollToItem(index)
            if (index == catalogHeader) heading.requestFocus()
            destination = null
        }
        val openCatalog = { destination = catalogHeader }
        val locate: (Int) -> Unit = { row ->
            focus.clearFocus()
            destination = catalogHeader + 1 + row
        }
        if (split) {
            val informationWidth = (maxWidth * .4f).coerceAtMost(500.dp)
            Row(Modifier.fillMaxSize()) {
                LazyColumn(Modifier.width(informationWidth).fillMaxHeight()
                    .testTag("novel_detail_info")) {
                    item { information(openCatalog) }
                }
                VerticalDivider()
                LazyColumn(Modifier.weight(1f).fillMaxHeight().testTag("book_detail_list"), state = list,
                    contentPadding = PaddingValues(bottom = WnSpace.xl)) { catalog(headingModifier, locate) }
            }
        } else {
            LazyColumn(Modifier.fillMaxSize().testTag("book_detail_list"), state = list,
                contentPadding = PaddingValues(bottom = WnSpace.xl)) {
                item(key = "book_information") { information(openCatalog) }
                catalog(headingModifier, locate)
            }
        }
    }
}

@Composable
internal fun NovelSummary(book: BookDetail, progress: ReadProgress?, localCount: Int?, expanded: Boolean, toggle: () -> Unit) {
    var titleClipped by remember(book.name) { mutableStateOf(false) }
    var bylineClipped by remember(book.author) { mutableStateOf(false) }
    var introClipped by remember(book.intro) { mutableStateOf(false) }
    val lines = if (expanded) Int.MAX_VALUE else 2
    Text(book.name, Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineSmall,
        maxLines = lines, overflow = TextOverflow.Ellipsis,
        onTextLayout = { if (!expanded) titleClipped = it.hasVisualOverflow })
    Text(buildString {
        append(book.author.ifBlank { "佚名" })
        append(if (localCount == null) " · 共 ${book.total} 章" else " · 本机可读 $localCount 章")
        if (progress?.started == true) append(" · 读到第 ${progress.idx} 章")
    }, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
        maxLines = lines, overflow = TextOverflow.Ellipsis,
        onTextLayout = { if (!expanded) bylineClipped = it.hasVisualOverflow })
    if (book.intro.isNotBlank()) {
        Spacer(Modifier.height(WnSpace.sm))
        Text(book.intro, style = MaterialTheme.typography.bodyMedium,
            maxLines = lines, overflow = TextOverflow.Ellipsis,
            onTextLayout = { if (!expanded) introClipped = it.hasVisualOverflow })
    }
    if (expanded || titleClipped || bylineClipped || introClipped) {
        val label = if (titleClipped || bylineClipped) "作品资料" else "简介"
        TextButton(toggle) { Text(if (expanded) "收起$label" else "展开$label") }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun NovelToolGroup(title: String, content: @Composable FlowRowScope.() -> Unit) {
    Column(Modifier.fillMaxWidth().padding(horizontal = WnSpace.lg, vertical = WnSpace.sm)) {
        Text(title, Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm), content = content)
    }
}
