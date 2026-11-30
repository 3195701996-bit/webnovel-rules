package com.webnovel.mobile

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import kotlinx.coroutines.CancellationException

internal data class ShortChapterItem(
    val bookKey: String,
    val bookTitle: String,
    val chapterIndex: Int,
    val chapterTitle: String,
    val chapterId: String,
    val seconds: Int,
)

internal data class ShortChapterPage(
    val items: List<ShortChapterItem>,
    val total: Int,
    val page: Int,
    val limit: Int,
) {
    val lastPage: Int get() = 1 + (total - 1).coerceAtLeast(0) / limit
}

private const val PAGE_SIZE = 30
private val presetMinutes = listOf(2, 5, 20)

private suspend fun engineShortChapters(
    gateway: EngineGateway, ep: EngineEndpoint, minutes: Int, pace: NovelReadingPace, page: Int,
): ShortChapterPage {
    val path = "/api/reading/short-chapters?minutes=$minutes&cjk_cpm=${pace.cjkCpm}" +
        "&wpm=${pace.wpm}&page=$page&limit=$PAGE_SIZE"
    val json = gateway.httpText(ep.port, path).shelfResponse("筛选短章")
    val rows = json.getJSONArray("items").shelfObjects().map { row ->
        ShortChapterItem(row.getString("book_key"), row.getString("book_title"),
            row.getInt("chapter_index"), row.getString("chapter_title"),
            row.getString("chapter_id"), row.getInt("seconds")).also {
            require(it.bookKey.isNotBlank() && it.chapterIndex > 0 && !row.isNull("chapter_id") &&
                it.chapterId.isNotBlank() && it.seconds in 1..minutes * 60) { "短章结果缺少有效的章节信息" }
        }
    }
    return ShortChapterPage(rows, json.getInt("total"), json.getInt("page"), json.getInt("limit")).also {
        require(it.total >= rows.size && it.page >= 1 && it.limit in 1..100 && rows.size <= it.limit) {
            "短章分页信息无效"
        }
    }
}

@Composable
internal fun ShortChapterEntry(onClick: () -> Unit) {
    TextButton(onClick = onClick, modifier = Modifier.testTag("open_short_chapters")) { Text("按时长选章") }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun ShortChapterScreen(
    gateway: EngineGateway, ep: EngineEndpoint?, onBack: () -> Unit, onRead: (ShortChapterItem, Int) -> Unit,
) {
    val ctx = LocalContext.current
    var pace by remember(ctx) { mutableStateOf(NovelReadingPace.load(ctx)) }
    var minutes by rememberSaveable { mutableIntStateOf(5) }
    var page by rememberSaveable { mutableIntStateOf(1) }
    var retry by remember { mutableIntStateOf(0) }
    var custom by rememberSaveable { mutableStateOf(false) }
    var editPace by rememberSaveable { mutableStateOf(false) }
    var result by remember(ep, minutes, pace, page, retry) { mutableStateOf<ShortChapterPage?>(null) }
    var error by remember(ep, minutes, pace, page, retry) { mutableStateOf<String?>(null) }
    val list = rememberLazyListState()

    fun changeFilter(next: Int) {
        minutes = next
        page = 1
        list.requestScrollToItem(0)
    }

    LaunchedEffect(ep, minutes, pace, page, retry) {
        try {
            val found = if (ep == null) ShortChapterDisk.page(ctx, minutes, pace, page, PAGE_SIZE)
                        else engineShortChapters(gateway, ep, minutes, pace, page)
            if (page > found.lastPage) {
                page = found.lastPage
                list.requestScrollToItem(0)
            } else {
                result = found
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failure: Exception) {
            error = failure.message ?: "短章读取失败"
        }
    }
    Scaffold(topBar = {
        TopAppBar(title = { Text("按时长选章") },
            navigationIcon = {
                IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "返回") }
            },
            actions = { TextButton(onClick = { editPace = true }) { Text("阅读速度") } })
    }) { padding ->
        Column(Modifier.padding(padding).fillMaxSize().padding(horizontal = WnSpace.md)) {
            Row(Modifier.horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                presetMinutes.forEach { value ->
                    FilterChip(selected = minutes == value, onClick = { changeFilter(value) },
                        label = { Text("$value 分钟") })
                }
                FilterChip(selected = minutes !in presetMinutes, onClick = { custom = true },
                    label = { Text(if (minutes in presetMinutes) "自定时长" else "自定 · $minutes 分钟") })
            }
            val current = result
            when {
                error != null -> Column(Modifier.padding(WnSpace.md)) {
                    Text(error.orEmpty(), color = MaterialTheme.colorScheme.error)
                    TextButton(onClick = { retry++ }) { Text("重新筛选") }
                }
                current == null -> Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() }
                current.total == 0 -> Text("本机没有预计 $minutes 分钟内可读完的章节",
                    modifier = Modifier.padding(vertical = WnSpace.lg))
                else -> {
                    Text("预计 $minutes 分钟内 · 共 ${current.total} 章",
                        style = MaterialTheme.typography.labelMedium, modifier = Modifier.padding(vertical = WnSpace.xs))
                    LazyColumn(Modifier.weight(1f).testTag("short_chapter_results"), state = list,
                        verticalArrangement = Arrangement.spacedBy(WnSpace.sm),
                        contentPadding = PaddingValues(vertical = WnSpace.xs)) {
                        items(current.items, key = { "${it.bookKey.length}:${it.bookKey}${it.chapterId}" }) { row ->
                            WnHairlineCard(onClick = { onRead(row, minutes) }) {
                                Column(Modifier.padding(WnSpace.md)) {
                                    Text(row.chapterTitle, style = MaterialTheme.typography.titleSmall,
                                        maxLines = 2, overflow = TextOverflow.Ellipsis)
                                    Text("${row.bookTitle} · 第 ${row.chapterIndex} 章 · 约 ${1 + (row.seconds - 1) / 60} 分钟",
                                        style = MaterialTheme.typography.bodySmall)
                                }
                            }
                        }
                    }
                    if (current.lastPage > 1) {
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically) {
                            TextButton(enabled = page > 1, onClick = {
                                page--
                                list.requestScrollToItem(0)
                            }) { Text("上一页") }
                            Text("第 $page / ${current.lastPage} 页")
                            TextButton(enabled = page < current.lastPage, onClick = {
                                page++
                                list.requestScrollToItem(0)
                            }) { Text("下一页") }
                        }
                    }
                }
            }
        }
    }

    if (custom) {
        var draft by rememberSaveable { mutableStateOf(minutes.toString()) }
        val value = draft.toIntOrNull()?.takeIf { it in 1..1440 }
        AlertDialog(onDismissRequest = { custom = false }, title = { Text("自定时长") },
            text = {
                OutlinedTextField(value = draft, onValueChange = { draft = it },
                    label = { Text("可用分钟数（1–1440）") }, singleLine = true, isError = value == null,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                    modifier = Modifier.testTag("short_chapter_minutes"))
            },
            confirmButton = { TextButton(enabled = value != null, onClick = {
                value?.let(::changeFilter)
                custom = false
            }) { Text("应用") } },
            dismissButton = { TextButton(onClick = { custom = false }) { Text("取消") } })
    }
    if (editPace) {
        AlertDialog(onDismissRequest = { editPace = false }, title = { Text("阅读速度") },
            text = {
                Column(Modifier.verticalScroll(rememberScrollState())) {
                    NovelReadingPaceEditor(pace) { next ->
                        next.save(ctx)
                        pace = next
                        changeFilter(minutes)
                        editPace = false
                    }
                }
            },
            confirmButton = { TextButton(onClick = { editPace = false }) { Text("关闭") } })
    }
}

@Composable
internal fun ShortChapterFromDisk(target: Dest.ShortChapter, onBack: () -> Unit) {
    val ctx = LocalContext.current
    var chapter by remember(target) { mutableStateOf<ChapterContent?>(null) }
    var missing by remember(target) { mutableStateOf(false) }
    LaunchedEffect(ctx, target) {
        try {
            chapter = ShortChapterDisk.read(ctx, target.key, target.url, target.minutes, NovelReadingPace.load(ctx))
                ?.takeIf { it.url == target.url && it.downloaded && it.content.isNotBlank() }
            missing = chapter == null
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            missing = true
        }
    }
    val current = chapter
    when {
        current != null -> OfflineShortChapterReader(target.key, current, onBack)
        missing -> Column(Modifier.fillMaxSize().safeDrawingPadding().padding(WnSpace.lg), Arrangement.Center) {
            Text("原章节已变化、超出所选时长或本机正文已移除，请重新筛选。")
            TextButton(onClick = onBack) { Text("返回筛选") }
        }
        else -> Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() }
    }
}
