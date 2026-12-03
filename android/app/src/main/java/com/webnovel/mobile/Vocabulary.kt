package com.webnovel.mobile

import android.content.Context
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.Serializable
import java.text.DateFormat
import java.util.Date
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

/** Only the bounded dictionary window is retained across activity recreation. */
internal class VocabularySource(
    val book: String, val url: String, val revision: String, val paragraph: Int,
    val raw: String, val prefix: Int, val boundaries: IntArray,
) : Serializable {
    fun anchor(start: Int, end: Int): JSONObject? {
        val first = boundaries.getOrNull(start) ?: return null
        val last = boundaries.getOrNull(end) ?: return null
        if (first < 0 || last <= first || raw.codePointCount(first, last) > 255) return null
        return JSONObject().put("url", url).put("revision", revision).put("paragraph", paragraph)
            .put("start", prefix + raw.codePointCount(0, first)).put("quote", raw.substring(first, last))
    }
}

internal fun DictionarySelection.withSource(
    book: String, chapter: ChapterContent, index: Int, shown: NovelDisplayParagraph,
): DictionarySelection {
    if (!chapter.downloaded || chapter.revision.isBlank() || chapter.url.isBlank() ||
        !shown.text.startsWith(text, windowStart)) return this
    val address = chapter.recapAddress ?: return this
    val paragraph = index + address.paragraphShift
    if (paragraph < 0) return this
    val left = shown.sourceOffset(windowStart)
    val right = shown.sourceOffset(windowStart + text.length, end = true)
    val boundaries = IntArray(text.length + 1) { i ->
        val at = windowStart + i
        val raw = shown.sourceOffset(at)
        if (shown.displayOffset(raw) == at) raw - left else -1
    }
    return copy(source = VocabularySource(book, chapter.url, address.revision, paragraph,
        shown.source.substring(left, right), shown.source.codePointCount(0, left), boundaries))
}

internal suspend fun vocabularyRequest(context: Context, action: String, data: JSONObject): JSONObject =
    withContext(Dispatchers.IO) {
        synchronized(Python::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
        }
        val reply = Python.getInstance().getModule("android_vocabulary")
            .callAttr("perform", OfflineStore.runtimeDir(context).path, action, data.toString())
        JSONObject(reply.toString())
    }

@Composable
internal fun VocabularyActions(seed: DictionarySelection, anchor: Int, focus: Int, word: String, review: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var feedback by remember(seed, word, anchor, focus) { mutableStateOf("") }
    var saving by remember { mutableStateOf(false) }
    val point = remember(seed, anchor, focus, word) {
        val left = minOf(anchor, focus)
        val selected = seed.text.substring(left, maxOf(anchor, focus))
        val trimmed = selected.trim()
        if (trimmed != word || trimmed.isEmpty()) null else {
            val first = left + selected.indexOf(trimmed)
            seed.source?.anchor(first, first + trimmed.length)
        }
    }
    Row {
        if (point != null) TextButton(enabled = !saving, onClick = {
            saving = true
            scope.launch {
                try {
                    val reply = vocabularyRequest(context, "save",
                        JSONObject().put("book", seed.source!!.book).put("anchor", point))
                    feedback = if (reply.getBoolean("created")) "已收藏这个词和原句。" else "这处原句已在生词本中。"
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { feedback = e.localizedMessage ?: "保存失败，请重试。" }
                finally { saving = false }
            }
        }) { Text("收藏选词和原句") }
        TextButton(onClick = review) { Text("打开生词本") }
    }
    if (feedback.isNotBlank()) Text(feedback)
}

private fun reviewTime(seconds: Long): String = DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT)
    .format(Date(seconds * 1000))

@Composable
internal fun VocabularyReview(book: String, standalone: Boolean = false, close: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var dueOnly by rememberSaveable { mutableStateOf(true) }
    var allBooks by rememberSaveable(book) { mutableStateOf(book.isEmpty()) }
    var page by rememberSaveable { mutableIntStateOf(1) }
    var revision by remember { mutableIntStateOf(0) }
    var data by remember(dueOnly, allBooks, page) { mutableStateOf<JSONObject?>(null) }
    var message by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(true) }
    var removing by remember { mutableStateOf<JSONObject?>(null) }
    LaunchedEffect(book, dueOnly, allBooks, page, revision) {
        loading = true
        try {
            val reply = vocabularyRequest(context, "list", JSONObject().put("page", page)
                .put("due", dueOnly).put("book", if (allBooks) "" else book))
            if (page > 1 && reply.getJSONArray("items").length() == 0) page-- else data = reply
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.localizedMessage ?: "无法读取生词本。"; data = null }
        finally { loading = false }
    }
    var exporting by rememberSaveable { mutableStateOf(false) }
    if (exporting) {
        val back = { exporting = false }
        if (standalone) VocabularyAnki(book, back) else Dialog(onDismissRequest = back) { VocabularyAnki(book, back) }
        return
    }
    val content: @Composable () -> Unit = {
        Surface(shape = MaterialTheme.shapes.large) {
            Column(Modifier.fillMaxWidth().then(if (standalone) Modifier.fillMaxHeight() else Modifier.fillMaxHeight(.86f)).padding(16.dp)) {
                Text("生词本", style = MaterialTheme.typography.titleLarge)
                Row {
                    FilterChip(dueOnly, { dueOnly = !dueOnly; page = 1 }, { Text(if (dueOnly) "待复习" else "全部生词") })
                    if (book.isNotEmpty()) TextButton(onClick = { allBooks = !allBooks; page = 1 }) {
                        Text(if (allBooks) "只看本书" else "查看所有书")
                    }
                }
                TextButton(onClick = { exporting = true }) { Text("选词导入 Anki") }
                data?.let { Text("待复习 ${it.getInt("due")} 条，共 ${it.getInt("total")} 条。") }
                if (message.isNotBlank()) Text(message)
                if (loading) LinearProgressIndicator(Modifier.fillMaxWidth())
                val rows = data?.getJSONArray("items")
                LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (rows != null && rows.length() == 0) item { Text(if (dueOnly) "当前没有到期的生词。" else "在正文中长按选词，即可收藏原句。") }
                    if (rows != null) items(rows.length(), key = { rows.getJSONObject(it).getString("id") }) { i ->
                        val item = rows.getJSONObject(i)
                        val id = item.getString("id")
                        var original by remember(item) { mutableStateOf("") }
                        Text(item.getString("word"), style = MaterialTheme.typography.titleMedium)
                        Text(item.getString("book_title") + " · " + item.getJSONObject("anchor").getString("title"))
                        Text(item.getString("sentence"))
                        Text("复习时间 " + reviewTime(item.getLong("due_at")))
                        Row {
                            TextButton(enabled = !busy, onClick = {
                                busy = true
                                scope.launch {
                                    try {
                                        val p = vocabularyRequest(context, "original", JSONObject().put("id", id))
                                        original = "第 ${p.getJSONObject("anchor").getInt("paragraph") + 1} 段 · " + p.getString("sentence")
                                    } catch (e: CancellationException) { throw e }
                                    catch (e: Exception) { original = e.localizedMessage ?: "无法定位原句。" }
                                    finally { busy = false }
                                }
                            }) { Text("回看原句") }
                            for ((label, result) in listOf("忘了" to "forgot", "记得" to "remembered")) {
                                TextButton(enabled = !busy && !loading, onClick = {
                                    busy = true
                                    scope.launch {
                                        try {
                                            val p = vocabularyRequest(context, "review", JSONObject().put("id", id)
                                                .put("version", item.getInt("version")).put("result", result))
                                            message = "下次复习 " + reviewTime(p.getLong("due_at"))
                                        } catch (e: CancellationException) { throw e }
                                        catch (e: Exception) { message = e.localizedMessage ?: "复习结果未保存。" }
                                        finally { busy = false; revision++ }
                                    }
                                }) { Text(label) }
                            }
                        }
                        if (original.isNotEmpty()) Text(original)
                        TextButton(enabled = !busy, onClick = { removing = item }) { Text("移出生词本") }
                        HorizontalDivider()
                    }
                }
                Row {
                    if (page > 1) TextButton(onClick = { page-- }) { Text("上一页") }
                    if (data?.optBoolean("has_more") == true) TextButton(onClick = { page++ }) { Text("下一页") }
                    if (!loading && data == null) TextButton(onClick = { revision++ }) { Text("重试") }
                    TextButton(onClick = close) { Text(if (standalone) "返回书架" else "返回查词") }
                }
            }
        }
    }
    if (standalone) content() else Dialog(onDismissRequest = close, content = content)
    removing?.let { item ->
        AlertDialog(onDismissRequest = { removing = null }, title = { Text("移除这条生词？") },
            text = { Text(item.getString("sentence")) }, dismissButton = {
                TextButton(onClick = { removing = null }) { Text("取消") }
            }, confirmButton = {
                TextButton(onClick = {
                    removing = null
                    busy = true
                    scope.launch {
                        try {
                            vocabularyRequest(context, "remove", JSONObject().put("id", item.getString("id"))
                                .put("version", item.getInt("version")))
                            message = "已移除。"
                        } catch (e: CancellationException) { throw e }
                        catch (e: Exception) { message = e.localizedMessage ?: "移除失败。" }
                        finally { busy = false; revision++ }
                    }
                }) { Text("确认移除") }
            })
    }
}
