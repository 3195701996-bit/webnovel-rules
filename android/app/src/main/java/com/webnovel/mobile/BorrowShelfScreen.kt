package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.SecureFlagPolicy
import coil.compose.AsyncImage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

@Composable
private fun <T> loadBorrow(key: Any, read: () -> T): T? = key(key) {
    produceState<T?>(null) {
        value = withContext(Dispatchers.IO) { read() }
    }.value
}

@Composable
internal fun BorrowShelfSetting(activity: ReaderLockActivity) {
    var open by remember { mutableStateOf(false) }
    TextButton({ open = true }) { Text("临时借阅书架") }
    if (!open) return
    val choices = loadBorrow(activity) { BorrowShelf.choices(activity) }
    val selected = remember { mutableStateListOf<BorrowBook>() }
    AlertDialog(onDismissRequest = { open = false },
        properties = DialogProperties(securePolicy = SecureFlagPolicy.SecureOn),
        title = { Text("选择借出的作品") },
        text = {
            Column {
                Text("借阅者只能阅读勾选的离线内容。结束借阅时需要机主再次通过系统验证。")
                if (choices == null) Text("正在读取已下载作品…")
                else if (choices.isEmpty()) Text("还没有可借出的已下载作品。")
                LazyColumn(Modifier.weight(1f, fill = false)) {
                    items(choices.orEmpty()) { book ->
                        val checked = book in selected
                        Row(Modifier.fillMaxWidth().toggleable(checked, role = Role.Checkbox) {
                            if (it) selected.add(book) else selected.remove(book)
                        }.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Checkbox(checked, null)
                            Column(Modifier.padding(start = 8.dp)) {
                                Text(book.title)
                                Text(listOf(if (book.novel) "小说" else "漫画", book.byline, book.key)
                                    .filter(String::isNotBlank).joinToString(" · "), style = MaterialTheme.typography.bodySmall,
                                    maxLines = 2)
                            }
                        }
                    }
                }
                if (!activity.hasCredential()) Text("请先设置系统屏幕锁定，再开始借阅。")
                if (activity.message.isNotEmpty()) Text(activity.message)
            }
        },
        confirmButton = { Button({ activity.beginBorrow(selected.toList()) },
            enabled = selected.isNotEmpty() && activity.hasCredential() && !activity.checking) { Text("开始借阅") } },
        dismissButton = { TextButton({ open = false }) { Text("取消") } })
}

@Composable
internal fun BorrowReader(activity: ReaderLockActivity) {
    val books = remember { BorrowShelf.selection(activity) }
    var book by remember { mutableStateOf<BorrowBook?>(null) }
    var chapter by remember { mutableStateOf<BorrowShelf.Chapter?>(null) }
    var query by remember { mutableStateOf("") }
    var history by remember { mutableStateOf(false) }
    val visited = remember { mutableStateListOf<BorrowBook>() }
    fun back() {
        when {
            chapter != null -> chapter = null
            book != null -> book = null
            history -> history = false
            query.isNotEmpty() -> query = ""
            else -> activity.finishAndRemoveTask()
        }
    }
    BackHandler { back() }
    MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
        Surface(Modifier.fillMaxSize()) {
            Column(Modifier.safeDrawingPadding().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                val currentBook = book
                val currentChapter = chapter
                Text(currentChapter?.label ?: currentBook?.title ?: "临时借阅书架", style = MaterialTheme.typography.headlineSmall)
                if (currentBook == null) {
                    Row {
                        TextButton({ history = !history; query = "" }) { Text(if (history) "全部借阅作品" else "本次阅读记录") }
                        TextButton(activity::endBorrow, enabled = !activity.checking) { Text("机主结束借阅") }
                    }
                    if (activity.message.isNotEmpty()) Text(activity.message)
                    OutlinedTextField(query, { query = it }, label = { Text("搜索借阅作品") }, singleLine = true)
                    val rows = (if (history) visited.toList() else books).filter { it.title.contains(query.trim(), true) }
                    if (rows.isEmpty()) Text(if (history && query.isBlank()) "还没有本次阅读记录" else "没有匹配的借阅作品")
                    LazyColumn {
                        items(rows) { row ->
                            val cover = loadBorrow(row) { BorrowShelf.cover(activity, row) }
                            Row(Modifier.fillMaxWidth().clickable { book = row }.padding(vertical = 8.dp),
                                verticalAlignment = Alignment.CenterVertically) {
                                if (cover != null) AsyncImage(cover, "${row.title}封面", Modifier.size(54.dp, 72.dp), contentScale = ContentScale.Fit)
                                Text(row.title, Modifier.padding(start = 8.dp))
                            }
                        }
                    }
                } else {
                    TextButton({ back() }) { Text(if (currentChapter == null) "返回借阅书架" else "返回借阅目录") }
                    if (currentChapter == null) {
                        val chapters = loadBorrow(currentBook) { BorrowShelf.chapters(activity, currentBook) }
                        if (chapters == null) Text("正在读取目录…")
                        else if (chapters.isEmpty()) Text("这部作品的离线内容已不可用")
                        LazyColumn {
                            items(chapters.orEmpty()) { row -> TextButton({
                                chapter = row
                                visited.remove(currentBook)
                                visited.add(0, currentBook)
                            }) { Text(row.label) } }
                        }
                    } else key(currentChapter) {
                        if (currentChapter.row != null) {
                            val loaded = loadBorrow(currentChapter) {
                                runCatching { requireNotNull(BorrowShelf.text(activity, currentBook, currentChapter.row)) }
                            }
                            val body = loaded?.getOrNull()
                            if (loaded == null) Text("正在读取章节…")
                            else if (body == null) Text("章节已不可用")
                            else {
                                LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                    items(body.paragraphs) { line ->
                                        val image = body.images[line]
                                        if (image == null) Text(line)
                                        else {
                                            val file = loadBorrow(image.file) { BorrowShelf.asset(activity, currentBook, image.file) }
                                            AsyncImage(file, image.alt, Modifier.fillMaxWidth())
                                        }
                                    }
                                }
                            }
                        } else LazyColumn {
                            itemsIndexed(currentChapter.pages) { index, page ->
                                AsyncImage(page, "第 ${index + 1} 页", Modifier.fillMaxWidth())
                            }
                        }
                    }
                }
            }
        }
    }
}
