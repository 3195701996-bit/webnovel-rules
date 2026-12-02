@file:OptIn(ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)

package com.webnovel.mobile

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import androidx.compose.ui.platform.LocalContext
import android.os.Bundle
import androidx.activity.compose.BackHandler
import androidx.activity.viewModels
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp

class WebCaptureActivity : ReaderLockActivity() {
    private val session: WebCaptureSession by viewModels()

    override fun onReaderReady(savedInstanceState: Bundle?) {
        val page = runCatching { SharedPage.read(intent) }.getOrNull()
        if (page == null) { finish(); return }
        session.receive(page)
        readerContent {
            MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                WebCaptureScreen(session, ::finish)
            }
        }
    }
}

@Composable
private fun WebCaptureScreen(session: WebCaptureSession, close: () -> Unit) {
    val focus = LocalFocusManager.current
    var reading by rememberSaveable { mutableStateOf(false) }
    if (reading && session.bookKey.isNotEmpty()) {
        val ep = session.gateway.currentEndpoint()
        if (ep == null) {
            OfflineNovelReaderScreen(session.bookKey, 1, onBack = { reading = false }, restoreProgress = true)
        } else {
            val root = OfflineStore.runtimeDir(LocalContext.current)
            val start by produceState<Result<Pair<OfflineStore.OfflineNovelRow, Int>>?>(null, session.bookKey) {
                value = withContext(Dispatchers.IO) {
                    runCatching { checkNotNull(OfflineStore.novelCatalogFrom(root, session.bookKey).savedStart()) }
                }
            }
            val row = start?.getOrNull()
            when {
                start == null -> CircularProgressIndicator()
                row != null -> NovelReaderScreen(session.gateway, ep, session.bookKey, row.first.index, row.second,
                    onBack = { reading = false }, startUrl = row.first.url, localCatalog = true)
                else -> OfflineNovelReaderScreen(session.bookKey, 1, onBack = { reading = false }, restoreProgress = true)
            }
        }
        return
    }
    val result = session.preview
    fun back() {
        when {
            session.busy && result != null -> Unit
            session.saved || result == null -> close()
            else -> session.edit()
        }
    }
    BackHandler(onBack = ::back)
    val canPreview = session.url.text.isNotBlank() &&
        (session.scope != WebCaptureScope.Selection || session.passage.text.isNotBlank()) &&
        (session.scope != WebCaptureScope.Range || session.endUrl.text.isNotBlank())
    val blocks = remember(result, session.saved) {
        if (result == null || session.saved) emptyList() else previewBlocks(result.text)
    }
    val scroll = key(result, session.saved) { rememberLazyListState() }
    LaunchedEffect(session.problem) { if (session.problem.isNotBlank()) scroll.scrollToItem(0) }
    Scaffold(modifier = Modifier.imePadding(), bottomBar = {
        Surface(tonalElevation = 2.dp) {
            Box(Modifier.fillMaxWidth().navigationBarsPadding(), contentAlignment = Alignment.Center) {
                FlowRow(Modifier.widthIn(max = 720.dp).fillMaxWidth().padding(horizontal = 12.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (session.saved) {
                        Button(onClick = { reading = true }, modifier = Modifier.testTag("capture_read")) { Text("阅读本地版本") }
                        TextButton(onClick = close) { Text("完成") }
                    } else if (result != null) {
                        if (result.complete) Button(onClick = session::save, enabled = !session.busy, modifier = Modifier.testTag("capture_save")) {
                            Text(when {
                                session.busy -> "正在保存…"
                                session.bookKey.isNotEmpty() -> "重试加入稍后读"
                                result.rangeBook != null -> "存入本地书库"
                                else -> "保存到稍后读"
                            })
                        }
                        if (session.bookKey.isNotEmpty()) TextButton(onClick = { reading = true }) { Text("读已存版本") }
                        TextButton(onClick = session::edit, enabled = !session.busy) { Text("返回修改") }
                    } else {
                        Button(onClick = { focus.clearFocus(); session.inspect() }, enabled = !session.busy && canPreview,
                            modifier = Modifier.testTag("capture_preview")) {
                            Text(if (session.busy) "正在预览…" else "预览")
                        }
                        TextButton(onClick = close) { Text("取消") }
                    }
                }
            }
        }
    }) { padding ->
        Box(Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding), contentAlignment = Alignment.TopCenter) {
            LazyColumn(Modifier.widthIn(max = 720.dp).fillMaxSize().testTag("capture_page"), state = scroll,
                contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                item {
                    Text(when {
                        session.saved && result?.rangeBook != null -> "已存入本地书库"
                        session.saved -> "已加入稍后读"
                        result != null -> "确认收藏范围"
                        else -> "存到书架"
                    }, Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineSmall)
                }
                if (session.problem.isNotBlank()) item {
                    Text(session.problem, Modifier.semantics { liveRegion = LiveRegionMode.Polite },
                        color = MaterialTheme.colorScheme.error)
                }
                if (result != null) {
                    item {
                        Text(result.title, style = MaterialTheme.typography.titleLarge)
                        Text(result.scope.label)
                        SelectionContainer { Text("来源：${result.url}") }
                        if (session.saved) {
                            Text(if (session.created) "已保存本地版本。" else "已使用书架上的相同版本。")
                        } else when {
                            result.existing -> Text("书架已有相同版本，此次会复用。")
                            result.versions > 0 -> Text("此来源已有 ${result.versions} 个版本，此次内容将另存。")
                        }
                    }
                    if (result.rangeBook != null && !session.saved) {
                        val rows = result.rangeBook.getJSONArray("chapters")
                        item { Text("已读取 ${rows.length()} 章") }
                        items(rows.length()) { index ->
                            val row = rows.getJSONObject(index)
                            var expanded by rememberSaveable(result.revision, index) { mutableStateOf(false) }
                            TextButton(onClick = { expanded = !expanded }) {
                                Text("${row.getString("title")} · ${row.getJSONArray("pages").length()} 页")
                            }
                            if (expanded) SelectionContainer { Text(row.getString("text").take(400)) }
                        }
                    } else if (result.scope == WebCaptureScope.Link) item { Text("此版本只保存网址，可离线查看来源。") }
                    else if (!session.saved) {
                        items(blocks) { text -> SelectionContainer { Text(text) } }
                    }
                } else {
                    item { CaptureField(session.url, if (session.scope == WebCaptureScope.Range) "首章网址" else "来源网址", "capture_url", !session.busy, KeyboardType.Uri) }
                    if (session.scope == WebCaptureScope.Range) item {
                        CaptureField(session.endUrl, "末章网址", "capture_end_url", !session.busy, KeyboardType.Uri)
                    }
                    item { CaptureField(session.title, "标题（选填）", "capture_title", !session.busy) }
                    item {
                        Text("收藏范围", Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            WebCaptureScope.entries.forEach { scope ->
                                FilterChip(selected = scope == session.scope, onClick = { session.scope = scope },
                                    enabled = !session.busy, label = { Text(scope.label) },
                                    modifier = Modifier.testTag("capture_scope_${scope.wire}"))
                            }
                        }
                        Text(when (session.scope) {
                            WebCaptureScope.Link -> "只保存网址和来源。"
                            WebCaptureScope.Selection -> "只保存下方选段与来源。"
                            WebCaptureScope.Range -> "沿下一章读取到末章，同章分页合并。每次最多 50 章。"
                            WebCaptureScope.Article -> "保存当前一页。正文留空时，点预览会读取来源网址。"
                        })
                    }
                    if (session.scope == WebCaptureScope.Selection || session.scope == WebCaptureScope.Article) item {
                        val selection = session.scope == WebCaptureScope.Selection
                        CaptureField(if (selection) session.passage else session.article,
                            if (selection) "选中的文字" else "本页正文（选填）", "capture_text", !session.busy, multiline = true)
                    }
                }
            }
        }
    }
}

@Composable
private fun CaptureField(state: TextFieldState, label: String, tag: String, enabled: Boolean,
                         keyboard: KeyboardType = KeyboardType.Text, multiline: Boolean = false) {
    val interaction = remember { MutableInteractionSource() }
    BasicTextField(state = state, modifier = Modifier.fillMaxWidth().testTag(tag), enabled = enabled,
        textStyle = MaterialTheme.typography.bodyLarge.copy(color = MaterialTheme.colorScheme.onSurface),
        cursorBrush = SolidColor(MaterialTheme.colorScheme.primary), interactionSource = interaction,
        keyboardOptions = KeyboardOptions(keyboardType = keyboard),
        lineLimits = if (multiline) TextFieldLineLimits.MultiLine(4, 8) else TextFieldLineLimits.SingleLine,
        decorator = { inner -> OutlinedTextFieldDefaults.DecorationBox(value = state.text.toString(),
            innerTextField = inner, enabled = enabled, singleLine = !multiline, visualTransformation = VisualTransformation.None,
            interactionSource = interaction, label = { Text(label) }) })
}

private fun previewBlocks(text: String): List<String> = buildList {
    var start = 0
    while (start < text.length) {
        var end = minOf(start + 1600, text.length)
        if (end != text.length) {
            val newline = text.lastIndexOf('\n', end - 1)
            if (newline > start) end = newline + 1
            else if (text[end - 1].isHighSurrogate()) end--
        }
        add(text.substring(start, end))
        start = end
    }
}
