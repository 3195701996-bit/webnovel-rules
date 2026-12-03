package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

@Composable
internal fun VocabularyAnki(book: String, close: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var books by remember { mutableStateOf(JSONArray()) }
    var edition by rememberSaveable { mutableStateOf("") }
    var page by rememberSaveable { mutableIntStateOf(1) }
    var refresh by remember { mutableIntStateOf(0) }
    var rows by remember(edition, page, refresh) { mutableStateOf<JSONObject?>(null) }
    var selected by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var message by remember { mutableStateOf("") }
    var menu by remember { mutableStateOf(false) }
    var help by rememberSaveable { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }

    LaunchedEffect(refresh) {
        try {
            books = vocabularyRequest(context, "anki_editions", JSONObject()).getJSONArray("items")
            val options = (0 until books.length()).map { books.getJSONObject(it) }
            if (options.none { it.getString("edition") == edition }) {
                edition = (options.firstOrNull { it.getString("book_key") == book } ?: options.firstOrNull())
                    ?.getString("edition").orEmpty()
                page = 1
            }
            if (options.isEmpty()) message = "请先在生词本收藏原句。"
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.localizedMessage ?: "无法读取作品版本" }
    }
    LaunchedEffect(edition, page, refresh) {
        if (edition.isEmpty()) return@LaunchedEffect
        try {
            rows = vocabularyRequest(context, "anki_choices", JSONObject().put("edition", edition).put("page", page))
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.localizedMessage ?: "无法读取生词" }
    }
    fun write(uri: android.net.Uri?, template: Boolean) {
        if (uri != null) {
            val ids = JSONArray(selected)
            busy = true
            scope.launch {
                try {
                    val reply = if (template) vocabularyRequest(context, "anki_type", JSONObject())
                                else vocabularyRequest(context, "anki_export", JSONObject().put("ids", ids))
                    val text = reply.getString("text")
                    withContext(Dispatchers.IO) {
                        checkNotNull(context.contentResolver.openOutputStream(uri, "wt")).use {
                            it.write(text.toByteArray(Charsets.UTF_8))
                        }
                    }
                    message = if (template) "请先在桌面 Anki 导入笔记类型文件。"
                              else "已导出 ${ids.length()} 条原句。请在 Anki 中导入文件。"
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { message = e.localizedMessage ?: "保存未完成，请重试" }
                finally { busy = false }
            }
        }
    }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/plain")) { write(it, false) }
    val saveType = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { write(it, true) }
    BackHandler { if (!busy) close() }
    Surface {
        Column(Modifier.fillMaxSize().padding(16.dp)) {
            Text("选词导入 Anki", style = MaterialTheme.typography.titleLarge)
            val options = (0 until books.length()).map { books.getJSONObject(it) }
            fun label(row: JSONObject) = row.getString("title") + " · " + row.getString("edition").take(12)
            Box {
                OutlinedButton(onClick = { menu = true }, enabled = options.isNotEmpty() && !busy) {
                    Text(options.firstOrNull { it.getString("edition") == edition }?.let(::label) ?: "选择作品版本")
                }
                DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                    options.forEach { row ->
                        DropdownMenuItem(text = { Text(label(row)) }, onClick = {
                            edition = row.getString("edition"); page = 1; menu = false
                        })
                    }
                }
            }
            LazyColumn(Modifier.weight(1f)) {
                item {
                    TextButton(onClick = { help = !help }) { Text("首次导入设置") }
                    if (help) {
                        Text("先在桌面 Anki 导入笔记类型文件一次。再导入原句文本，选择目标牌组，核对身份、词、原句、出处四个字段。重导沿用「书架生词」，按首字段匹配并更新已有笔记。")
                        TextButton(onClick = { saveType.launch("reader-notetype.anki-json") }, enabled = !busy) { Text("保存笔记类型") }
                    }
                }
                val items = rows?.getJSONArray("items")
                if (items != null) items(items.length(), key = { items.getJSONObject(it).getString("id") }) { i ->
                    val item = items.getJSONObject(i)
                    val id = item.getString("id")
                    val checked = id in selected
                    Row(Modifier.fillMaxWidth().toggleable(value = checked, role = Role.Checkbox,
                        enabled = !busy && (checked || selected.size < 500), onValueChange = { choose ->
                            selected = ArrayList(selected).apply { if (choose) add(id) else remove(id) }
                        }).padding(vertical = 8.dp)) {
                        Checkbox(checked, null)
                        Column(Modifier.padding(start = 8.dp)) {
                            Text(item.getString("word"), style = MaterialTheme.typography.titleMedium)
                            Text(item.getString("sentence"))
                            Text(item.getString("chapter"), style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
                item {
                    Row {
                        if (page > 1) TextButton(onClick = { page-- }) { Text("上一页") }
                        if (rows?.optBoolean("has_more") == true) TextButton(onClick = { page++ }) { Text("下一页") }
                    }
                }
            }
            if (message.isNotEmpty()) Text(message)
            if (rows == null && message.isNotEmpty()) TextButton(onClick = { message = ""; refresh++ }) { Text("刷新版本") }
            Button(enabled = selected.isNotEmpty() && !busy, onClick = { save.launch("reader-vocabulary.txt") }) {
                Text("保存 Anki 文本（${selected.size}）")
            }
            Row {
                TextButton(onClick = { selected = arrayListOf() }, enabled = selected.isNotEmpty() && !busy) { Text("清空选择") }
                TextButton(onClick = close, enabled = !busy) { Text("返回生词本") }
            }
        }
    }
}
