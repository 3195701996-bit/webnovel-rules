package com.webnovel.mobile

import android.text.Selection
import android.text.Spannable
import android.view.KeyEvent
import android.widget.TextView
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

/** Native selection handles, keyboard selection and accessibility ACTION_SET_SELECTION
 * all publish the same real offsets. A newly opened editor has only a caret. */
@Composable
internal fun SourceSelector(source: String, anchor: Int, focus: Int, description: String = "选择划线原文", changed: (Int, Int) -> Unit) {
    val ink = MaterialTheme.colorScheme.onSurface.toArgb()
    val onSelection by rememberUpdatedState(changed)
    AndroidView(modifier = Modifier.fillMaxWidth().height(154.dp), factory = { context ->
        object : TextView(context) {
            override fun onSelectionChanged(selStart: Int, selEnd: Int) {
                super.onSelectionChanged(selStart, selEnd)
                if (selStart >= 0 && selEnd >= 0) onSelection(selStart, selEnd)
            }
        }.apply {
            contentDescription = description
            textSize = 18f
            setTextColor(ink)
            isVerticalScrollBarEnabled = true
            setTextIsSelectable(true)
            setText(source, TextView.BufferType.SPANNABLE)
            setOnKeyListener { _, code, event ->
                if (!event.isShiftPressed || code != KeyEvent.KEYCODE_DPAD_LEFT && code != KeyEvent.KEYCODE_DPAD_RIGHT)
                    return@setOnKeyListener false
                if (event.action == KeyEvent.ACTION_DOWN && selectionStart >= 0 && selectionEnd >= 0) {
                    val next = if (code == KeyEvent.KEYCODE_DPAD_LEFT) layout.getOffsetToLeftOf(selectionEnd)
                        else layout.getOffsetToRightOf(selectionEnd)
                    Selection.extendSelection(text as Spannable, next)
                    bringPointIntoView(next)
                }
                true
            }
            post {
                requestFocus()
                Selection.setSelection(text as Spannable, anchor, focus)
                bringPointIntoView(focus)
            }
        }
    }, update = { it.setTextColor(ink) })
}

@Composable
internal fun AnnotationEditor(
    api: AnnotationApi, chapter: ChapterContent?, initial: Int, existing: BookAnnotation?,
    onSaved: () -> Unit, onReview: () -> Unit, onClose: () -> Unit,
) {
    val source = remember(chapter) { chapter?.let(::AnnotationText) }
    var a by rememberSaveable { mutableIntStateOf(initial) }
    var b by rememberSaveable { mutableIntStateOf(initial) }
    var composing by rememberSaveable { mutableStateOf(existing != null) }
    var color by rememberSaveable { mutableStateOf(existing?.color ?: AnnotationColor.Yellow) }
    var note by rememberSaveable { mutableStateOf(existing?.note.orEmpty()) }
    var message by rememberSaveable { mutableStateOf("") }
    var submitted by rememberSaveable { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    // After recreation the service may already have committed this POST. Inspect the
    // authoritative list before allowing another create with the same selection.
    if (submitted && !saving) {
        AlertDialog(onDismissRequest = onReview, title = { Text("核对保存结果") },
            text = { Text("保存时阅读器已重新打开，请到本书笔记查看结果。") },
            confirmButton = { TextButton(onClick = onReview) { Text("查看本书笔记") } })
        return
    }
    val range = remember(source, a, b, existing) { existing?.range ?: source?.selection(a, b) }
    val selectionTooLong = range != null && range.quote.codePointCount(0, range.quote.length) > 4096
    val scope = rememberCoroutineScope()

    fun back() {
        if (saving) return
        if (composing && existing == null) composing = false else onClose()
    }
    AlertDialog(onDismissRequest = ::back, title = { Text(if (composing) "颜色与想法" else "选择划线原文") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                if (!composing && source != null) {
                    Text("长按原文后拖动两端手柄，可跨段选择。键盘可用 Shift 加方向键。")
                    SourceSelector(source.text, a, b) { start, end -> a = start; b = end }
                    Text(if (selectionTooLong) "请将划线缩短至 4096 字以内" else range?.quote ?: "请选择连续正文，可跨段但不能包含插图", maxLines = 3, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.testTag("annotation_selection"))
                } else {
                    Text(range?.quote.orEmpty(), maxLines = 4, overflow = TextOverflow.Ellipsis)
                    AnnotationColor.entries.chunked(2).forEach { pair ->
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            pair.forEach { value ->
                                FilterChip(selected = color == value, enabled = !saving, onClick = { color = value },
                                    label = { Text(value.label) },
                                    colors = FilterChipDefaults.filterChipColors(selectedContainerColor = value.ink,
                                        selectedLabelColor = androidx.compose.ui.graphics.Color.Black))
                            }
                        }
                    }
                    OutlinedTextField(value = note, onValueChange = { if (it.codePointCount(0, it.length) <= 2000) note = it }, enabled = !saving,
                        label = { Text("我的想法（选填，最多 2000 字）") }, maxLines = 4,
                        modifier = Modifier.fillMaxWidth().testTag("annotation_note"))
                }
                if (message.isNotEmpty()) Text(message, color = MaterialTheme.colorScheme.error)
            }
        }, dismissButton = { TextButton(enabled = !saving, onClick = ::back) {
            Text(if (composing && existing == null) "重选原文" else "取消")
        } }, confirmButton = {
            TextButton(enabled = !saving && range != null && !selectionTooLong, onClick = {
                if (!composing) composing = true else if (!saving && range != null) {
                    saving = true
                    submitted = true
                    scope.launch {
                        try {
                            if (existing != null) api.update(existing, color, note)
                            else api.create(checkNotNull(chapter), range, color, note)
                            submitted = false
                            onSaved()
                        } catch (e: CancellationException) { throw e }
                        catch (e: Exception) { submitted = false; message = e.localizedMessage ?: "保存失败，请重试。" }
                        finally { saving = false }
                    }
                }
            }) { Text(if (saving) "保存中…" else if (composing) "保存" else "下一步") }
        })
}

@Composable
internal fun BookNotesDialog(
    api: AnnotationApi, url: String?, positioning: Boolean, onChanged: () -> Unit,
    onRead: (ChapterContent, NovelTextTarget) -> Unit, onTopics: (() -> Unit)? = null,
    onMindMap: (() -> Unit)? = null, onClose: () -> Unit,
) {
    var tagEditor by rememberSaveable { mutableStateOf<String?>(null) }
    var exchanging by rememberSaveable { mutableStateOf(false) }
    var exporting by rememberSaveable { mutableStateOf(false) }
    var vault by rememberSaveable { mutableStateOf(false) }
    var currentOnly by rememberSaveable { mutableStateOf(false) }
    var refresh by remember { mutableIntStateOf(0) }
    var rows by remember { mutableStateOf(emptyList<BookAnnotation>()) }
    var editing by rememberSaveable { mutableStateOf<String?>(null) }
    var deleting by rememberSaveable { mutableStateOf<String?>(null) }
    var message by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(true) }
    val scope = rememberCoroutineScope()
    val locked = busy || loading || positioning

    LaunchedEffect(api, currentOnly, url, refresh) {
        rows = emptyList()
        message = ""
        loading = true
        try { rows = api.list(if (currentOnly) url else null) }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.localizedMessage ?: "笔记读取失败。" }
        finally { loading = false }
    }

    fun changed() { refresh++; onChanged() }

    fun perform(work: suspend () -> Unit) {
        if (locked) return
        busy = true
        message = ""
        scope.launch {
            try { work() } catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.localizedMessage ?: "操作失败，请重试。" }
            finally { busy = false }
        }
    }

    tagEditor?.let { json ->
        val mark = remember(json) { BookAnnotation(JSONObject(json)) }
        ExcerptTagEditor(api, mark, onSaved = { tagEditor = null; changed() }, onBack = { tagEditor = null; refresh++ })
        return
    }
    if (vault) {
        ExcerptVaultDialog(api) { vault = false; refresh++ }
        return
    }
    if (exchanging) {
        ReadestExchangeDialog(api) { exchanging = false; changed() }
        return
    }
    if (exporting) {
        NoteExportDialog(api, if (currentOnly) url else null) { exporting = false; refresh++ }
        return
    }
    val edit = remember(editing) { editing?.let { BookAnnotation(JSONObject(it)) } }
    if (edit != null) {
        AnnotationEditor(api, null, 0, edit, onSaved = { editing = null; changed() },
            onReview = { editing = null; changed() }, onClose = { editing = null; refresh++ })
        return
    }
    val remove = remember(deleting) { deleting?.let { BookAnnotation(JSONObject(it)) } }
    if (remove != null) {
        AlertDialog(onDismissRequest = { if (!busy) deleting = null }, title = { Text("删除这条笔记？") },
            text = { Text(remove.range.quote, maxLines = 4, overflow = TextOverflow.Ellipsis) },
            dismissButton = { TextButton(enabled = !busy, onClick = { deleting = null }) { Text("取消") } },
            confirmButton = { TextButton(enabled = !locked, onClick = { perform {
                try { api.delete(remove); changed() } finally { deleting = null }
            } }) { Text("删除笔记") } })
        return
    }
    AlertDialog(onDismissRequest = onClose, title = { Text("阅读笔记") }, text = {
        Column {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(selected = !currentOnly, enabled = !busy && !positioning,
                    onClick = { currentOnly = false }, label = { Text("本书") })
                FilterChip(selected = currentOnly, enabled = !busy && !positioning && !url.isNullOrBlank(),
                    onClick = { currentOnly = true }, label = { Text("本章") })
                TextButton(onClick = { vault = true }, enabled = !busy, modifier = Modifier.testTag("vault_entry")
                    .semantics { contentDescription = "投递到 Obsidian" }) {
                    Text("Obsidian", maxLines = 1)
                }
            }
            if (api.epubExchange) TextButton(onClick = { exchanging = true }, enabled = !locked) { Text("Readest 批注交换") }
            onMindMap?.let { MindMapEntry(it, enabled = !locked) }
            onTopics?.let { TextButton(onClick = it, enabled = !locked) { Text("跨书摘录主题") } }
            if (message.isNotBlank()) {
                Text(message, color = MaterialTheme.colorScheme.error)
                TextButton(enabled = !locked, onClick = { refresh++ }) { Text("刷新笔记") }
            }
            if (locked) Text("正在读取…")
            else if (rows.isEmpty() && message.isBlank()) Text(if (currentOnly) "本章还没有笔记" else "本书还没有笔记")
            LazyColumn(Modifier.fillMaxWidth().testTag("annotation_rows")) {
                items(rows, key = { it.id }) { item ->
                    HorizontalDivider()
                    Text("${item.title} · ${item.color.label}", style = MaterialTheme.typography.labelMedium)
                    Text(item.range.quote, maxLines = 4, overflow = TextOverflow.Ellipsis)
                    if (item.note.isNotBlank()) Text(item.note)
                    if (item.topicLabels.isNotEmpty()) Text(item.topicLabels.joinToString("、"))
                    TextButton(enabled = !locked, onClick = { tagEditor = item.json.toString() },
                        modifier = Modifier.testTag("edit_tags_${item.id}")) { Text("编辑标签") }
                    Row {
                        TextButton(enabled = !locked, onClick = { perform {
                            val (chapter, target) = api.resolve(item)
                            onRead(chapter, target)
                        } }) { Text("回到原文") }
                        TextButton(enabled = !locked, onClick = { editing = item.json.toString() }) { Text("修改") }
                        TextButton(enabled = !locked, onClick = { deleting = item.json.toString() }) { Text("删除") }
                    }
                }
            }
        }
    }, dismissButton = { TextButton(enabled = !locked, onClick = { exporting = true }) { Text("导出笔记") } },
        confirmButton = { TextButton(onClick = onClose) { Text("关闭") } })
}
