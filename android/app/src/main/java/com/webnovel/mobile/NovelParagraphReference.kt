package com.webnovel.mobile

import androidx.compose.runtime.saveable.rememberSaveable

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.cancel
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import org.json.JSONException
import org.json.JSONObject

internal data class NovelReferenceSource(
    val url: String, val revision: String, val paragraph: Int, val start: Int,
    val title: String, val preview: String, val selection: DictionarySelection? = null,
) {
    fun anchor() = JSONObject().put("url", url).put("revision", revision)
        .put("paragraph", paragraph).put("start", start)
}

internal fun ChapterContent.referenceSource(paragraph: Int, character: Int): NovelReferenceSource? {
    val line = paragraphs.getOrNull(paragraph) ?: return null
    if (!downloaded || url.isBlank() || revision.isBlank() || line.isEmpty() || line in images) return null
    // TextLayoutResult uses UTF-16 insertion offsets, including the edge after the last glyph.
    val at = character.coerceIn(0, line.lastIndex)
    val first = if (at > 0 && Character.isSurrogatePair(line[at - 1], line[at])) at - 1 else at
    val end = line.offsetByCodePoints(first, minOf(72, line.codePointCount(first, line.length)))
    return NovelReferenceSource(url, revision, paragraph, line.codePointCount(0, first), name, line.substring(first, end))
}

internal fun ChapterContent.verifiedExcerpt(paragraph: Int, start: Int, quote: String,
                                           lines: List<String> = paragraphs): NovelTextTarget? {
    val line = lines.getOrNull(paragraph) ?: return null
    if (line in images || quote.isEmpty() || start !in 0 until line.codePointCount(0, line.length)) return null
    val character = line.offsetByCodePoints(0, start)
    return if (line.startsWith(quote, character)) NovelTextTarget(paragraph, character, quote) else null
}

internal data class NovelReferenceMatch(
    val anchor: PublicationAnchor, val start: Int, val quote: String,
    val title: String, val before: String, val after: String,
) {
    fun location() = JSONObject().put("index", anchor.index).put("title", title)
        .put("url", anchor.url).put("revision", anchor.revision)
        .put("paragraph", anchor.paragraph).put("start", start).put("quote", quote)
        .put("before", before).put("after", after)

    companion object {
        fun from(data: JSONObject): NovelReferenceMatch {
            check(listOf("index", "paragraph", "start").all { data.opt(it) is Int } &&
                listOf("url", "revision", "quote", "title", "before", "after").all { data.opt(it) is String }) {
                "候选位置不完整，请刷新候选。"
            }
            val anchor = PublicationAnchor(data.getInt("index"), data.getString("url"),
                data.getString("revision"), data.getInt("paragraph"))
            val match = NovelReferenceMatch(anchor, data.getInt("start"), data.getString("quote"),
                data.getString("title"), data.getString("before"), data.getString("after"))
            check(anchor.index > 0 && anchor.url.isNotBlank() && anchor.revision.isNotBlank() &&
                anchor.paragraph >= 0 && match.start >= 0 && match.quote.isNotEmpty() && match.title.isNotBlank()) {
                "候选位置不完整，请刷新候选。"
            }
            return match
        }
    }
}

// The location resolver also supports relocating old bookmarks. An explicit source
// selection must still identify the same text, even when the chapter ordinal has moved.
internal fun NovelReferenceMatch.exactExcerpt(
    data: JSONObject, stale: String, sameOrdinal: Boolean = false,
): Pair<ChapterContent, NovelTextTarget> {
    val items = data.getJSONArray("items")
    check(data.opt("count") == 1 && items.length() == 1) { stale }
    val returned = NovelReferenceMatch.from(items.getJSONObject(0))
    val chapter = data.getJSONObject("chapter")
    check(chapter.opt("downloaded") == true && chapter.opt("content") is String &&
        chapter.opt("index") == returned.anchor.index && (!sameOrdinal || returned.anchor.index == anchor.index)) { stale }
    val fresh = EngineData.chapter(chapter.toString())
    check(fresh != null && anchor.matches(fresh) && returned.anchor == anchor.copy(index = fresh.index) &&
        returned.start == start && returned.quote == quote) { stale }
    val target = fresh.verifiedExcerpt(anchor.paragraph, start, quote) ?: error(stale)
    return fresh to target
}

@Composable
internal fun NovelParagraphReferenceDialog(
    gateway: EngineGateway, ep: EngineEndpoint, bookKey: String, source: NovelReferenceSource?,
    positioning: Boolean, onAnnotate: (NovelReferenceSource) -> Unit, onRead: (ChapterContent, NovelTextTarget) -> Unit, onClose: () -> Unit,
) {
    val context = LocalContext.current
    var lookup by rememberSaveable { mutableStateOf(false) }
    if (lookup && source?.selection != null) {
        ReaderDictionaryDialog(source.selection, ep, onClose)
        return
    }
    val clipboard = remember(context) { context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager }
    val scope = rememberCoroutineScope()
    var input by remember { mutableStateOf("") }
    var rows by remember { mutableStateOf<List<NovelReferenceMatch>?>(null) }
    var cursor by remember { mutableStateOf("") }
    var missing by remember { mutableIntStateOf(0) }
    var originalQuote by remember { mutableStateOf("") }
    var confirmedEdition by remember { mutableStateOf(false) }
    var confirmationCursor by remember { mutableStateOf<String?>(null) }
    var requesting by remember { mutableStateOf(false) }
    val busy = requesting || positioning
    var message by remember { mutableStateOf("") }

    fun clearResults() {
        rows = null
        cursor = ""
        missing = 0
        originalQuote = ""
        confirmedEdition = false
        confirmationCursor = null
        message = ""
    }

    fun perform(work: suspend () -> Unit) {
        if (requesting || positioning) return
        requesting = true
        message = ""
        scope.launch {
            try { work() }
            catch (e: CancellationException) { throw e }
            catch (_: JSONException) { message = "引用响应不完整，请重新查找。" }
            catch (_: SecurityException) { message = "系统剪贴板暂不可用，请重试或在输入框中粘贴。" }
            catch (e: Exception) { message = e.message ?: "操作失败，请重试。" }
            finally { requesting = false }
        }
    }

    fun close() {
        scope.cancel()
        onClose()
    }

    suspend fun read(match: NovelReferenceMatch) {
        val body = JSONObject().put("anchor", match.location()).put("read", true)
        val response = gateway.httpPost(ep.port, bookPath(bookKey, "/locations/resolve"), body.toString())
        val stale = "候选正文已变化，请重新打开引用或刷新候选。"
        if (response.code in listOf(400, 404, 409)) error(stale)
        val (chapter, target) = withContext(Dispatchers.Default) {
            match.exactExcerpt(response.parsed(), stale)
        }
        currentCoroutineContext().ensureActive()
        onRead(chapter, target)
    }

    suspend fun resolve(page: String, confirmed: Boolean) {
        val body = JSONObject().put("reference", input.trim()).put("cursor", page)
            .put("confirm_other_edition", confirmed)
        val response = gateway.httpPost(ep.port, bookPath(bookKey, "/references/resolve"), body.toString())
        currentCoroutineContext().ensureActive()
        if (!confirmed && response.code == 409) {
            val conflict = JSONObject(response.body)
            if (conflict.optString("code") == "other_edition") {
                originalQuote = conflict.getString("quote")
                confirmationCursor = page
                return
            }
        }
        val data = response.parsed()
        originalQuote = data.getString("quote")
        val items = data.getJSONArray("items")
        val batch = List(items.length()) { NovelReferenceMatch.from(items.getJSONObject(it)) }
        val next = data.getString("next")
        val skipped = data.getInt("missing")
        when (data.getString("mode")) {
            "exact" -> {
                check(page.isEmpty() && !confirmed && batch.size == 1 && next.isEmpty()) {
                    "无法确认唯一的原文位置，请重新打开引用。"
                }
                read(batch.single())
            }
            "matches" -> {
                check(next.isEmpty() || next != page) { "候选页未更新，请刷新候选。" }
                rows = rows.orEmpty() + batch
                missing += skipped
                cursor = next
                confirmedEdition = confirmed
            }
            else -> error("无法识别引用结果，请重新查找。")
        }
    }

    val pending = confirmationCursor
    if (pending != null) {
        AlertDialog(onDismissRequest = { confirmationCursor = null },
            title = { Text("在当前书中查找？") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    OriginalReferenceQuote(originalQuote)
                    Text("引用来自另一本书或另一个版本。可以在当前书已下载的正文中查找相同摘录。")
                }
            },
            confirmButton = { TextButton(onClick = {
                confirmationCursor = null
                perform { resolve(pending, true) }
            }) { Text("在当前书中查找") } },
            dismissButton = { TextButton(onClick = { confirmationCursor = null }) { Text("取消") } })
        return
    }

    val choices = rows
    AlertDialog(onDismissRequest = ::close, title = { Text(if (choices == null) "段落引用" else "选择引用位置") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (busy || message.isNotBlank()) Text(if (busy) "正在读取…" else message,
                    style = MaterialTheme.typography.bodySmall)
                LazyColumn(Modifier.fillMaxWidth().testTag("novel_reference_rows"),
                    verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (choices == null) {
                        if (source != null) item {
                            Text("${source.title} · 第 ${source.paragraph + 1} 段", style = MaterialTheme.typography.titleSmall)
                            source.selection?.let { selection ->
                                TextButton(onClick = { lookup = true }, enabled = !busy,
                                    modifier = Modifier.testTag("word_lookup")) { Text("查词 · ${selection.word}") }
                            }
                            Text(source.preview)
                            TextButton(enabled = !busy, onClick = { onAnnotate(source) }) { Text("划线并批注") }
                            TextButton(enabled = !busy, onClick = { perform {
                                val body = JSONObject().put("anchor", source.anchor())
                                val reply = gateway.httpPost(ep.port, bookPath(bookKey, "/references"), body.toString()).parsed()
                                currentCoroutineContext().ensureActive()
                                val token = reply.getString("reference")
                                val title = reply.getString("title")
                                val quote = reply.getString("quote")
                                check(token.startsWith("wnref:1:") && title.isNotBlank() && quote.isNotEmpty() &&
                                    source.preview.startsWith(quote) && reply.getInt("paragraph") == source.paragraph) {
                                    "段落引用与所选原文不符，请重新选择。"
                                }
                                val label = "${title} · 第 ${source.paragraph + 1} 段"
                                clipboard.setPrimaryClip(ClipData.newPlainText(label, token))
                                message = "已复制引用 · $label"
                            } }) { Text("复制段落引用") }
                        }
                        item {
                            OutlinedTextField(value = input, onValueChange = { input = it; message = "" },
                                enabled = !busy, singleLine = true, label = { Text("要打开的段落引用") },
                                modifier = Modifier.fillMaxWidth())
                            Row {
                                TextButton(enabled = !busy, onClick = { perform {
                                    val clip = clipboard.primaryClip
                                    val text = clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.text?.toString()?.trim()
                                    if (text.isNullOrBlank()) message = "剪贴板中没有可粘贴的文本。"
                                    else input = text
                                } }) { Text("粘贴") }
                                TextButton(enabled = !busy && input.isNotBlank(), onClick = { perform { resolve("", false) } }) {
                                    Text("打开引用")
                                }
                            }
                        }
                    } else {
                        item {
                            if (choices.isEmpty()) OriginalReferenceQuote(originalQuote)
                            Text(when {
                                choices.isNotEmpty() -> "已列出 ${choices.size} 处，请核对章名和上下文。"
                                cursor.isNotEmpty() -> "本页没有匹配的摘录，后面还有待查章节。"
                                else -> "已下载正文中没有找到这段摘录。"
                            })
                            if (missing > 0) Text("其中 $missing 章缺少本地正文。")
                        }
                        items(choices) { match ->
                            val anchor = match.anchor
                            HorizontalDivider()
                            Text("${match.title} · 第 ${anchor.paragraph + 1} 段", style = MaterialTheme.typography.titleSmall)
                            Text(buildAnnotatedString {
                                append(match.before)
                                withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append(match.quote) }
                                append(match.after)
                            })
                            TextButton(enabled = !busy, onClick = { perform { read(match) } },
                                modifier = Modifier.testTag("read_reference_${anchor.index}_${anchor.paragraph}_${match.start}")) {
                                Text("从这里阅读")
                            }
                        }
                        if (cursor.isNotEmpty()) item {
                            OutlinedButton(enabled = !busy, onClick = { perform { resolve(cursor, confirmedEdition) } }) {
                                Text("更多候选位置")
                            }
                        }
                    }
                }
            }
        },
        dismissButton = {
            if (choices != null) TextButton(enabled = !busy, onClick = {
                val confirmed = confirmedEdition
                clearResults()
                perform { resolve("", confirmed) }
            }) { Text("刷新候选") }
        },
        confirmButton = { TextButton(onClick = ::close) { Text("关闭") } })
}

@Composable
private fun OriginalReferenceQuote(quote: String) {
    Column {
        Text("原引用", style = MaterialTheme.typography.labelMedium)
        SelectionContainer { Text(quote) }
    }
}
