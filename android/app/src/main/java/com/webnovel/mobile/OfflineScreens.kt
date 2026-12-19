@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class, androidx.compose.ui.ExperimentalComposeUiApi::class,
    androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.rememberTransformableState
import androidx.compose.foundation.gestures.transformable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.outlined.TextFields
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.Composable
import androidx.compose.runtime.key
import androidx.compose.runtime.produceState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.launch
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalAccessibilityManager
import androidx.compose.ui.platform.LocalInputModeManager
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.zIndex
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import kotlin.math.roundToInt
import com.webnovel.mobile.OfflineStore.OfflineNovelRow
import coil.ImageLoader
import coil.compose.SubcomposeAsyncImage
import coil.compose.SubcomposeAsyncImageContent
import coil.request.ImageRequest

/**
 * 离线模式界面（方向基线 §5.4 / §6.6）：**引擎完全不可用时**也能看书架与已下载内容。
 *
 * 过去只有引擎 ready 才显示主框架，错误页却写着"已下载内容仍可离线阅读"——
 * 用户根本进不去书架，这就是"入口承诺不一致"。现在：
 *   - 主框架始终渲染，引擎异常时顶部给一条诚实的横幅（阶段 + 重试 + 诊断）；
 *   - 书架在引擎不可用时显示**本地只读索引**（已下载的小说与漫画）；
 *   - 小说正文直接读缓存文件、漫画直接读本地图片，不需要引擎与网络。
 *
 * 能力边界照实说：离线只有"已下载"的内容；未下载的章节在这里点不开，
 * 会明确提示需要引擎（不假装可用、不静默失败）。
 */
internal data class OfflineShelfData(
    val novels: List<OfflineStore.OfflineNovel>,
    val manga: List<OfflineStore.OfflineManga>,
) {
    val isEmpty: Boolean get() = novels.isEmpty() && manga.isEmpty()
    val total: Int get() = novels.size + manga.size
}

private val MangaChapter.offlineCatalogLabel: String
    get() = if (group.isBlank() || group == releaseLabel) catalogLabel else "$catalogLabel\n$group"

@Composable
internal fun <T> OfflineFileContent(identity: Any, read: () -> T, content: @Composable (T) -> Unit) {
    key(identity) {
        var attempt by remember { mutableIntStateOf(0) }
        val result by produceState<Result<T>?>(null, attempt) {
            value = null
            value = withContext(Dispatchers.IO) {
                try {
                    Result.success(read())
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: Exception) {
                    Result.failure(error)
                }
            }
        }
        val current = result
        when {
            current == null -> Box(Modifier.fillMaxSize(), Alignment.Center) { Text("正在读取本地内容…") }
            current.isFailure -> Column(Modifier.padding(WnSpace.md)) {
                Text("暂时无法读取本地内容")
                TextButton(onClick = { attempt++ }) { Text("重试") }
            }
            else -> content(current.getOrThrow())
        }
    }
}

@Composable
internal fun DiskNovelCatalogScreen(bookKey: String, localCatalog: Boolean, onBack: () -> Unit,
                                   onFull: () -> Unit, onActivity: (String) -> Unit, onReconnect: () -> Unit,
                                   onReread: (OfflineNovelRow) -> Unit, onPrivateRead: ((OfflineNovelRow, Int) -> Unit)? = null,
                                   onRead: (OfflineNovelRow, Int) -> Unit) {
    val root = OfflineStore.runtimeDir(LocalContext.current)
    var showRecap by rememberSaveable(bookKey) { mutableStateOf(false) }
    if (showRecap) NovelRecapDialog(bookKey) { showRecap = false }
    OfflineFileContent(bookKey to localCatalog, {
        val catalog = OfflineStore.novelCatalogFrom(root, bookKey)
        catalog to catalog.savedStart()
    }) { (catalog, resume) ->
        val rows = if (localCatalog) catalog.downloaded.values.toList() else catalog.recordedRows
        ReadingPageTitle(ActivityBook("novel", bookKey), catalog.title)
        DetailAccentScaffold(DetailCover.Novel(bookKey), topBar = { TopAppBar(title = { Text(catalog.title, maxLines = 1) },
            navigationIcon = { TextButton(onClick = onBack) { Text("← 返回") } }) }) { padding ->
            LazyColumn(Modifier.padding(padding).fillMaxSize().testTag("book_detail_list"),
                contentPadding = PaddingValues(WnSpace.md)) {
                item {
                    Text(if (localCatalog) "本地目录 · ${rows.size} 章" else "完整目录 · 本机记录 ${rows.size} 章")
                    if (localCatalog) TextButton(onClick = onFull) { Text("查看完整目录") }
                    else Text("引擎未连接，仅已下载章节可读。")
                    if (catalog.hasAmbiguousLegacyCache) Text(ambiguousLegacyMessage)
                    if (resume != null) Button(modifier = Modifier.testTag("disk_resume"),
                        onClick = { onRead(resume.first, resume.second) }) {
                        Text("读本地 · 第 ${resume.first.index} 章")
                    } else Text("请从本地目录选章")
                    onPrivateRead?.let { open ->
                        val start = resume ?: catalog.downloaded.values.firstOrNull()?.let { it to 0 }
                        PrivateReadingEntry(start != null) { start?.let { open(it.first, it.second) } }
                    }
                    if (catalog.hasSourceHistory) SourceHistoryEntry(bookKey, local = true)
                    NovelRecapButton { showRecap = true }
                    BookActivityEntry { onActivity(catalog.title) }
                    if (catalog.downloaded.isNotEmpty()) DiskRetentionEntry(onReconnect)
                    catalog.downloaded.values.firstOrNull()?.let { first ->
                        TextButton(onClick = { onReread(first) }) { Text("从本地首章重读") }
                    }
                    if (rows.isEmpty()) Text("没有可用的章节记录")
                }
                items(rows, key = { it.index }) { row ->
                    val readable = catalog.downloaded.containsKey(row.index)
                    TextButton(enabled = readable, modifier = Modifier.fillMaxWidth().testTag("disk_chapter_${row.index}"),
                        onClick = { onRead(row, 0) }) {
                        Text("${row.index} · ${row.title}" + if (readable) "" else " · 未下载")
                    }
                }
            }
        }
    }
}

@Composable
internal fun OfflineShelf(onOpenNovel: (String, Int) -> Unit, onOpenManga: (String, String) -> Unit,
    onMangaDetail: ((String, String) -> Unit)? = null, onStats: ((Dest) -> Unit)? = null) {
    val ctx = LocalContext.current
    OfflineFileContent(ctx, { OfflineShelfData(OfflineStore.novels(ctx), OfflineStore.manga(ctx)) }) {
        OfflineShelfContent(it, onOpenNovel, onOpenManga, onMangaDetail, onStats)
    }
}

/** 引擎不可用横幅：说清"现在能用什么"，并给出两个真正可达的动作 */
@Composable
internal fun EngineBanner(stage: String, detail: String, onRetry: () -> Unit,
                          onDiag: () -> Unit) {
    WnHairlineCard(modifier = Modifier.padding(horizontal = WnSpace.md, vertical = 6.dp)
        .testTag("engine_banner")) {
        Column(Modifier.padding(WnSpace.md)) {
            val stopped = stage == "stopped"
            Text(if (stopped) detail else "本机引擎未就绪", style = MaterialTheme.typography.bodyMedium,
                fontWeight = FontWeight.Medium,
                color = if (stopped) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.error)
            if (!stopped) Text("阶段：$stage", style = MaterialTheme.typography.labelSmall,
                color = WnColors.inkDim)
            if (!stopped && detail.isNotBlank()) {
                Text(detail, style = MaterialTheme.typography.labelSmall,
                    color = WnColors.inkDim, maxLines = 2,
                    overflow = TextOverflow.Ellipsis)
            }
            Spacer(Modifier.height(WnSpace.xs))
            Text("离线可查看本机目录、阅读已下载小说和漫画。搜索书源、更新目录和下载需要引擎。",
                style = MaterialTheme.typography.labelSmall,
                color = WnColors.inkDim)
            Spacer(Modifier.height(6.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                Button(onClick = onRetry, modifier = Modifier.testTag("engine_banner_retry")) {
                    Text(if (stopped) "启动引擎" else "重试")
                }
                if (!stopped) OutlinedButton(onClick = onDiag,
                    modifier = Modifier.testTag("engine_banner_diag")) { Text("诊断信息") }
            }
        }
    }
}

/** 离线书架：只列**已下载**的内容，并说明这一限制 */
@Composable
internal fun OfflineShelfContent(
    data: OfflineShelfData,
    onOpenNovel: (String, Int) -> Unit,
    onOpenManga: (String, String) -> Unit,
    onMangaDetail: ((String, String) -> Unit)? = null,
    onStats: ((Dest) -> Unit)? = null,
) {
    LazyColumn(Modifier.fillMaxSize().testTag("offline_shelf"),
        contentPadding = PaddingValues(WnSpace.md),
        verticalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
        item {
            Text("离线书架（引擎未就绪）",
                style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(2.dp))
            Text(
                "下面只列出**本机已下载**的内容（小说正文缓存、漫画图片）。" +
                    "未下载的章节需要引擎与网络，这里点不开。",
                style = MaterialTheme.typography.labelSmall,
                color = WnColors.inkDim)
            Spacer(Modifier.height(WnSpace.xs))
            Text(data.novels.size.toString() + " 本小说 · " + data.manga.size + " 部漫画",
                style = MaterialTheme.typography.labelSmall,
                color = WnColors.inkDim)
        }
        item { LicensedBookButton() }
        if (onStats != null) item {
            ReadingStatsEntries(onStats)
            OutlinedButton(onClick = { onStats(Dest.Vocabulary) }) { Text("生词本") }
        }
        if (data.isEmpty) {
            item {
                Text("本地还没有已下载的内容。等引擎恢复后可以在书架/详情页下载，之后即使引擎不可用也能在这里读。",
                    style = MaterialTheme.typography.bodySmall,
                    color = WnColors.inkDim)
            }
        }
        items(data.novels, key = { "n_" + it.key }) { n ->
            WnHairlineCard(onClick = { onOpenNovel(n.key, n.startIndex) }) {
                Column(Modifier.padding(WnSpace.md)) {
                    Text(n.name, style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium, maxLines = 1,
                        overflow = TextOverflow.Ellipsis)
                    Text(n.label, style = MaterialTheme.typography.labelSmall,
                        color = WnColors.inkDim)
                }
            }
        }
        items(data.manga, key = { "m_" + it.source + it.comicId }) { m ->
            WnHairlineCard(onClick = { onOpenManga(m.source, m.comicId) }) {
                Column(Modifier.padding(WnSpace.md)) {
                    Text(m.title, style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium, maxLines = 2,
                        overflow = TextOverflow.Ellipsis)
                    Text(m.label + " · " + (mangaCopyOrigin(m.source) ?: m.source), style = MaterialTheme.typography.labelSmall,
                        color = WnColors.inkDim)
                    onMangaDetail?.let { open ->
                        TextButton(onClick = { open(m.source, m.comicId) },
                            modifier = Modifier.testTag("disk_manga_detail:${m.source}:${m.comicId}")) { Text("作品详情") }
                    }
                }
            }
        }
    }
}

private class OfflineNovelPage(
    val snapshot: OfflineStore.OfflineNovelSnapshot,
    val position: PublicationPosition? = null,
    val alternateSlot: Boolean = false,
) {
    val viewport = PublicationViewport()
}

private const val ambiguousLegacyMessage = "多个旧章节共用同一份正文缓存，无法唯一定位。"
private val ChapterContent.diskRow get() = OfflineNovelRow(index, url, name)
private val offlineRowSaver = listSaver<OfflineNovelRow?, Any>(
    save = { row -> row?.let { listOf(it.index, it.url, it.title) }.orEmpty() },
    restore = { OfflineNovelRow(it[0] as Int, it[1] as String, it[2] as String) },
)

private class OfflineNovelJump(
    val row: OfflineNovelRow,
    val fromToc: Boolean = false,
    val historyIndex: Int = -1,
    val expected: NovelJumpPoint? = null,
    val speechPosition: PublicationPosition? = null,
    val timeline: TimelineStop? = null,
)

/** 离线小说阅读器：正文来自本地缓存文件（不经过引擎） */
@Composable
internal fun OfflineNovelReaderScreen(novelKey: String, startIndex: Int, onBack: () -> Unit,
                                     startRow: OfflineNovelRow? = null, startPct: Int = 0,
                                     restoreProgress: Boolean = false) {
    val ctx = LocalContext.current
    val root = OfflineStore.runtimeDir(ctx)
    val sessionState = rememberSaveableStateHolder()
    fun closeBook() {
        // The shelf reuses this book's navigation key. Drop its saved URL, scroll and dialogs
        // on an actual close, while keeping normal Activity state restoration during a visit.
        sessionState.removeState(novelKey)
        onBack()
    }
    BackHandler(onBack = ::closeBook)
    sessionState.SaveableStateProvider(novelKey) {
        var opened by rememberSaveable(stateSaver = offlineRowSaver) { mutableStateOf<OfflineNovelRow?>(null) }
        val readCatalog = remember(root, novelKey) { { OfflineStore.novelCatalogFrom(root, novelKey) } }
        OfflineFileContent(novelKey, {
            val catalog = readCatalog()
            val resume = if (restoreProgress) catalog.savedStart(startRow, startPct) else null
            val row = opened ?: if (restoreProgress) resume?.first else startRow ?: catalog.startRow(startIndex)
            val origin = if (restoreProgress) resume?.first else startRow
            val snapshot = row?.let(catalog::read)
            val pct = if (snapshot != null && origin != null && snapshot.chapter.diskRow == catalog.resolve(origin))
                resume?.second ?: startPct else 0
            Triple(catalog, snapshot, pct)
        }) { (initialCatalog, initialSnapshot, pct) ->
            LaunchedEffect(initialSnapshot) { if (opened == null) opened = initialSnapshot?.chapter?.diskRow }
            OfflineNovelContent(novelKey, initialCatalog, initialSnapshot, readCatalog,
                onOpened = { opened = it }, onBack = ::closeBook,
                startPct = pct)
        }
    }
}

@Composable
internal fun OfflineNovelContent(
    novelKey: String, initialCatalog: OfflineStore.OfflineNovelCatalog,
    initialSnapshot: OfflineStore.OfflineNovelSnapshot?, readCatalog: () -> OfflineStore.OfflineNovelCatalog,
    onOpened: (OfflineNovelRow) -> Unit, onBack: () -> Unit, startPct: Int = 0,
) {
    val ctx = LocalContext.current
    val prefs = remember(ctx) { ReaderPrefs.load(ctx) }
    val guide = rememberNovelGuideSettings()
    val han = rememberNovelHanSettings()
    val aliases = rememberNovelAliases(novelKey)
    val history = rememberNovelJumpHistory(novelKey)
    var catalog by remember { mutableStateOf(initialCatalog) }
    var current by remember { mutableStateOf(initialSnapshot?.let { OfflineNovelPage(it) }) }
    var request by remember { mutableStateOf<OfflineNovelJump?>(null) }
    var candidate by remember { mutableStateOf<OfflineNovelPage?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var showToc by rememberSaveable { mutableStateOf(current == null) }
    var showTimeline by rememberSaveable { mutableStateOf(false) }
    var showGuide by rememberSaveable { mutableStateOf(false) }
    var speechOpen by remember { mutableStateOf(false) }
    var showHistory by remember { mutableStateOf(false) }
    val chapter = current?.snapshot?.chapter
    ReadingPageTitle(ActivityBook("novel", novelKey), catalog.title)
    val rows = remember(catalog) { catalog.downloaded.values.toList() }
    val visibleRow = remember(catalog, chapter) { rows.indexOf(chapter?.diskRow?.let(catalog::resolve)) }

    fun clearRequest() {
        request = null
        candidate = null
        error = null
    }
    fun navigate(jump: OfflineNovelJump) {
        clearRequest()
        speechOpen = false
        request = jump
    }
    fun fail(message: String) {
        clearRequest()
        error = message
    }
    LaunchedEffect(showToc) {
        if (!showToc) return@LaunchedEffect
        val before = catalog
        val fresh = withContext(Dispatchers.IO) { readCatalog() }
        if (showToc && request == null && catalog === before) catalog = fresh
    }
    LaunchedEffect(request) {
        val jump = request ?: return@LaunchedEffect
        val bookmark = jump.timeline?.mark?.excerpt
        val (fresh, target, marked) = withContext(Dispatchers.IO) {
            val latest = readCatalog()
            val snapshot = latest.read(jump.row)
            Triple(latest, snapshot, snapshot?.chapter?.let { bookmark?.position(it) })
        }
        if (request !== jump) return@LaunchedEffect
        catalog = fresh
        if (target == null) {
            fail("该章节缓存已失效或目录无法唯一定位，请重新选择。")
            return@LaunchedEffect
        }
        val dest = target.chapter
        val saved = jump.speechPosition ?: jump.expected?.position ?: marked
        if (bookmark != null && saved == null) {
            fail("书签原文或版本已变化，请核对。")
            return@LaunchedEffect
        }
        if (saved != null && (saved.anchor.url != dest.url || saved.anchor.revision != dest.revision)) {
            fail("章节内容已变更，无法返回这处位置。")
            return@LaunchedEffect
        }
        if (jump.timeline == null && jump.fromToc && chapter != null && chapter.revision == dest.revision &&
            fresh.resolve(chapter.diskRow) == dest.diskRow) {
            clearRequest()
            showToc = false
            return@LaunchedEffect
        }
        candidate = OfflineNovelPage(target, saved?.copy(anchor = saved.anchor.copy(index = dest.index)),
            alternateSlot = current?.let { it.snapshot.chapter.url == dest.url && !it.alternateSlot } == true)
    }
    fun finish(jump: OfflineNovelJump, page: OfflineNovelPage, reached: PublicationPosition?) {
        if (request !== jump || candidate !== page) return
        if (reached == null) {
            fail("无法准确定位到这处正文，请重新选择。")
            return
        }
        val source = current
        val stablePair = source != null && source.snapshot.chapter.url.isNotEmpty() &&
            page.snapshot.chapter.url.isNotEmpty()
        if (jump.expected != null || (jump.fromToc && stablePair)) {
            val dest = page.snapshot.chapter.jumpPoint(reached)
            // A history visit from an unaddressed chapter keeps the last addressable departure point.
            val origin = if (stablePair) {
                source.viewport.capture?.invoke()?.let { source.snapshot.chapter.jumpPoint(it) }
            } else history.entries.getOrNull(history.cursor)
            if (origin == null) {
                fail("当前阅读位置尚未就绪，请重试。")
                return
            }
            if (jump.expected != null) {
                if (!history.move(jump.historyIndex, jump.expected, origin, dest)) {
                    fail("这条跳转记录已失效，请重新选择。")
                    return
                }
            } else history.record(origin, dest)
        }
        current = page
        onOpened(page.snapshot.chapter.diskRow)
        clearRequest()
        showToc = false
        showHistory = false
    }

    fun visit(index: Int, point: NovelJumpPoint) {
        val anchor = point.position.anchor
        navigate(OfflineNovelJump(OfflineNovelRow(anchor.index, anchor.url, point.title),
            historyIndex = index, expected = point))
    }
    Scaffold(topBar = {
        TopAppBar(
            title = { Text(chapter?.let { han.label(it.name, aliases.value.active).ifBlank { "第 ${it.index} 章" } } ?: "选择已下载章节",
                modifier = Modifier.testTag("novel_reader_title"), maxLines = 1, overflow = TextOverflow.Ellipsis) },
            navigationIcon = {
                IconButton(onClick = { clearRequest(); onBack() }) {
                    Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "返回")
                }
            },
            actions = {
                NovelJumpHistoryButton { clearRequest(); showHistory = true }
                TextButton(onClick = { clearRequest(); showToc = true },
                    modifier = Modifier.testTag("offline_toc")) { Text("目录") }
                OfflineNovelSettingsButton { clearRequest(); showGuide = true }
            },
        )
    }) { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            if (chapter != null) {
                val index = rows.getOrNull(visibleRow)?.index
                Text("离线阅读（引擎未就绪）：正文来自本机缓存，${index ?: "—"} / ${catalog.total}",
                    style = MaterialTheme.typography.labelSmall, color = WnColors.inkDim,
                    modifier = Modifier.padding(horizontal = WnSpace.md, vertical = WnSpace.xs))
            }
            if (!showGuide) NovelHanFailure(han)
            Box(Modifier.weight(1f)) {
                if (current == null) {
                    val message = when {
                        catalog.hasAmbiguousLegacyCache -> ambiguousLegacyMessage
                        rows.isEmpty() -> "本机没有可读的已下载章节。等引擎恢复后可以补下载。"
                        else -> "原章节无法唯一定位，请打开目录选择要读的章节。"
                    }
                    Text(message, Modifier.padding(WnSpace.lg))
                }
                // Measure the destination beneath the current page. Cancelling an IO read
                // or layout leaves the original scroll state, content and cursor intact.
                for (page in listOfNotNull(current, candidate)) key(page.snapshot.chapter.url, page.alternateSlot) {
                    val staging = page === candidate
                    val jump = request
                    val layer = if (staging) Modifier.graphicsLayer { alpha = 0f }.clearAndSetSemantics { }
                                else Modifier.zIndex(1f)
                    Box(layer.fillMaxSize()) {
                        OfflineNovelChapterBody(novelKey, page.snapshot.chapter, prefs, guide.value, han, aliases.value.active,
                            visible = !showTimeline && !staging && request == null && !showToc && !showGuide && !showHistory && !speechOpen,
                            speech = if (staging || !speechOpen) null else SpeechNavigation(::diskSpeechSource,
                                jump = { fresh, paragraph ->
                                    val anchor = PublicationAnchor(fresh.index, fresh.url, fresh.revision, paragraph)
                                    navigate(OfflineNovelJump(fresh.diskRow, fromToc = true, speechPosition = PublicationPosition(anchor)))
                                }, close = { speechOpen = false }),
                            onMenu = { clearRequest(); showToc = true },
                            onChapter = { step ->
                                if (visibleRow >= 0) rows.getOrNull(visibleRow + step)?.let { navigate(OfflineNovelJump(it)) }
                            },
                            onBack = {
                                val row = history.cursor - 1
                                val point = history.entries.getOrNull(row)
                                if (point != null) visit(row, point) else onBack()
                            },
                            markers = page.snapshot.imageMarkers, viewport = page.viewport, position = page.position,
                            startPct = if (page.snapshot === initialSnapshot) startPct else 0,
                            onPositioned = if (staging && jump != null) { reached -> finish(jump, page, reached) } else null)
                    }
                }
            }
            if (!showToc && !showHistory) error?.let { Text(it, Modifier.padding(horizontal = WnSpace.md)) }
            if (chapter != null) {
                val prev = rows.getOrNull(visibleRow - 1)
                val next = if (visibleRow < 0) null else rows.getOrNull(visibleRow + 1)
                Row(Modifier.fillMaxWidth().padding(WnSpace.md),
                    horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                    OutlinedButton(onClick = { prev?.let { navigate(OfflineNovelJump(it)) } }, enabled = prev != null,
                        modifier = Modifier.weight(1f)) { Text("上一章") }
                    TimelineButton { showTimeline = true }
                    SpeechButton { speechOpen = true }
                    OutlinedButton(onClick = { next?.let { navigate(OfflineNovelJump(it)) } }, enabled = next != null,
                        modifier = Modifier.weight(1f)) { Text("下一章") }
                }
            }
        }
    }
    if (showTimeline && chapter != null) {
        ReadingTimelineDialog(chapter.url, (current?.viewport?.capture?.invoke()?.anchor?.paragraph ?: 0) + 1,
            load = { diskNovelTimeline(OfflineStore.runtimeDir(ctx), novelKey, rows, chapter) },
            close = { showTimeline = false }) { stop ->
            val row = rows.single { it.url == stop.chapter.id }
            showTimeline = false
            navigate(OfflineNovelJump(row, fromToc = true, timeline = stop))
        }
    }
    if (showGuide) OfflineNovelSettingsDialog(guide, han, aliases) { showGuide = false }
    if (showHistory) {
        NovelJumpHistoryDialog(history, onPick = ::visit,
            onDismiss = { clearRequest(); showHistory = false }, busy = request != null, error = error)
    }
    if (showToc) {
        val close = { clearRequest(); showToc = false }
        AlertDialog(onDismissRequest = close,
            title = { Text("已下载章节（${catalog.total} 章中 ${catalog.downloaded.size} 章）") },
            text = {
                Column {
                    error?.let { Text(it) }
                    if (catalog.hasAmbiguousLegacyCache) {
                        Text(ambiguousLegacyMessage)
                    }
                    LazyColumn(Modifier.height(320.dp).testTag("offline_toc_list")) {
                        items(rows, key = { if (it.url.isEmpty()) it.index else it.url }) { row ->
                            val ordinal = "第 ${row.index} 章"
                            val title = han.label(row.title, aliases.value.active)
                            TextButton(onClick = { navigate(OfflineNovelJump(row, fromToc = true)) }) {
                                Column(Modifier.fillMaxWidth()) {
                                    Text(ordinal, maxLines = 1)
                                    if (title.isNotBlank() && title != ordinal)
                                        Text(title, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                }
                            }
                        }
                    }
                }
            },
            confirmButton = { TextButton(onClick = close) { Text("关闭") } })
    }
}

@Composable
private fun OfflineNovelSettingsButton(onClick: () -> Unit) {
    IconButton(onClick = onClick) { Icon(Icons.Outlined.TextFields, contentDescription = "阅读辅助") }
}

@Composable
private fun OfflineNovelSettingsDialog(guide: NovelGuideSettings, han: NovelHanSettings, aliases: NovelAliasSettings, onClose: () -> Unit) {
    AlertDialog(onDismissRequest = onClose,
        text = { Column(Modifier.verticalScroll(rememberScrollState())) {
            ReaderPagesEntry(onClose)
            NovelHanControls(han)
            NovelAliasEditor(aliases)
            NovelGuideControls(guide)
        } },
        confirmButton = { TextButton(onClick = onClose) { Text("关闭") } })
}

@Composable
internal fun OfflineShortChapterReader(novelKey: String, chapter: ChapterContent, onBack: () -> Unit) {
    val ctx = LocalContext.current
    val prefs = remember(ctx) { ReaderPrefs.load(ctx) }
    val guide = rememberNovelGuideSettings()
    val han = rememberNovelHanSettings()
    val aliases = rememberNovelAliases(novelKey)
    var settingsOpen by rememberSaveable { mutableStateOf(false) }
    var speechOpen by remember { mutableStateOf(false) }
    Scaffold(topBar = {
        TopAppBar(title = { Text(han.label(chapter.name, aliases.value.active),
            modifier = Modifier.testTag("novel_reader_title"), maxLines = 1, overflow = TextOverflow.Ellipsis) },
            navigationIcon = {
                IconButton(onClick = onBack) {
                    Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "返回")
                }
            }, actions = { SpeechButton { speechOpen = true }; OfflineNovelSettingsButton { settingsOpen = true } })
    }) { pad ->
        Column(Modifier.padding(pad)) {
            if (!settingsOpen) NovelHanFailure(han)
            key(novelKey, chapter.url, chapter.revision, chapter.index) {
                OfflineNovelChapterBody(novelKey, chapter, prefs, guide.value, han, aliases.value.active, visible = !settingsOpen && !speechOpen,
                    speech = if (speechOpen) SpeechNavigation(::diskSpeechSource, null) { speechOpen = false } else null)
            }
        }
    }
    if (settingsOpen) OfflineNovelSettingsDialog(guide, han, aliases) { settingsOpen = false }
}

@Composable
private fun OfflineNovelChapterBody(
    novelKey: String, chapter: ChapterContent, prefs: ReaderPrefs, guide: NovelGuidePrefs, han: NovelHanSettings,
    rules: List<NovelAlias>, visible: Boolean, speech: SpeechNavigation? = null,
    onChapter: ((Int) -> Unit)? = null, onMenu: (() -> Unit)? = null, onBack: (() -> Unit)? = null,
    markers: Set<String> = chapter.imageMarkers,
    viewport: PublicationViewport? = null, position: PublicationPosition? = null,
    onPositioned: ((PublicationPosition?) -> Unit)? = null, startPct: Int = 0,
) {
    val paragraphs = remember(chapter) { NovelReadingTime.bodyParagraphs(chapter.content, chapter.name) }
    val reportPosition = rememberSpokenPosition(novelKey, chapter)
    val percentIndex = (startPct.coerceIn(0, 100).toLong() * paragraphs.size / 100).toInt()
    val target = (position?.anchor?.paragraph ?: percentIndex.coerceAtMost(paragraphs.lastIndex)).coerceAtLeast(0)
    val listState = rememberPageList(novelKey, chapter, 0, target, canRestore = position == null, visible = visible)
    var lookupSelection by rememberSaveable(novelKey, chapter.url) { mutableStateOf<DictionarySelection?>(null) }
    val readingVisible = visible && lookupSelection == null
    if (readingVisible && listState.layoutInfo.visibleItemsInfo.isNotEmpty()) {
        val pct = if (paragraphs.isEmpty()) 0 else (100L * listState.firstVisibleItemIndex / paragraphs.size).toInt()
        ReportNovelPage(novelKey, chapter.index, chapter.url, pct, chapter.name)
    }
    if (readingVisible) RememberOfflineWidgetPosition(novelKey, false, chapter.url, chapter.name, listState, paragraphs.size)
    lookupSelection?.let { ReaderDictionaryDialog(it,null) { lookupSelection = null } }
    val layouts = remember(chapter) { mutableStateMapOf<Int, TextLayoutResult>() }
    val display by rememberUpdatedState(rememberHanParagraphs(paragraphs, chapter.images.keys, han, rules,
        list = listState.takeIf { onPositioned == null }, layouts = layouts))
    if (speech != null) NovelSpeechPanel(novelKey, chapter, paragraphs, display, markers, listState, layouts, 0, speech, han, rules)
    val ink = LocalContentColor.current
    val paper = MaterialTheme.colorScheme.background
    var extraEndPx by remember { mutableIntStateOf(0) }
    val extraEnd = with(LocalDensity.current) { extraEndPx.toDp() }
    DisposableEffect(viewport, chapter) {
        viewport?.capture = capture@{
            val item = listState.firstVisibleItemIndex
            val offset = listState.firstVisibleItemScrollOffset
            val anchor = PublicationAnchor(chapter.index, chapter.url, chapter.revision,
                if (paragraphs.isEmpty()) -1 else item)
            if (paragraphs.isEmpty()) return@capture PublicationPosition(anchor)
            if (item !in paragraphs.indices || listState.layoutInfo.visibleItemsInfo.none { it.index == item }) {
                return@capture null
            }
            if (offset == 0 || paragraphs[item] in chapter.images) {
                PublicationPosition(anchor, offsetPx = offset)
            } else {
                val layout = layouts[item] ?: return@capture null
                val line = layout.getLineForVerticalPosition(offset.toFloat())
                val paragraph = display.paragraphs[item]
                if (layout.layoutInput.text.text != paragraph.text) return@capture null
                val character = paragraph.sourceOffset(layout.getLineStart(line))
                PublicationPosition(anchor, character, offset - layout.getLineTop(line).roundToInt())
            }
        }
        onDispose { viewport?.capture = null }
    }
    LaunchedEffect(viewport) {
        val ready = onPositioned ?: return@LaunchedEffect
        if (paragraphs.isNotEmpty()) {
            snapshotFlow { listState.layoutInfo.visibleItemsInfo }.first { it.isNotEmpty() }
        }
        if (position == null) {
            ready(viewport?.capture?.invoke())
            return@LaunchedEffect
        }
        if (paragraphs.isEmpty() && position.anchor.paragraph == -1) {
            ready(position)
            return@LaunchedEffect
        }
        val text = paragraphs.getOrNull(position.anchor.paragraph)
        if (text == null || position.character !in 0..text.length) {
            ready(null)
            return@LaunchedEffect
        }
        snapshotFlow { display.ready }.first { it }
        listState.scrollToItem(target)
        val offset = when {
            position.character == 0 && position.offsetPx == 0 -> 0
            text in chapter.images -> position.offsetPx
            else -> {
                val layout = snapshotFlow {
                    layouts[target]?.takeIf { it.layoutInput.text.text == display.paragraphs[target].text }
                }.filterNotNull().first()
                position.scrollOffset(layout, display.paragraphs[target])
            }
        }
        listState.scrollToItem(target, offset)
        val info = listState.layoutInfo
        val item = info.visibleItemsInfo.firstOrNull { it.index == target }
        val shortfall = (item?.offset ?: 0) + offset
        if (!listState.canScrollForward && item != null && shortfall > 0) {
            val required = info.afterContentPadding + shortfall
            extraEndPx = shortfall
            snapshotFlow { listState.layoutInfo.afterContentPadding }.first { it >= required }
            listState.scrollToItem(target, offset)
        }
        ready(position.takeIf { listState.firstVisibleItemIndex == target && listState.firstVisibleItemScrollOffset == offset })
    }
    // The offline chapter title lives in the app bar. Body item zero is the first paragraph.
    val shownImages = remember(chapter) { mutableStateMapOf<Int, Boolean>() }
    NovelTimedGuidedViewport(guide, chapter.name, paragraphs, chapter.images.keys, listState, layouts,
        firstParagraphItem = 0, recap = RecapPage(novelKey, chapter), display = display, visible = readingVisible, ink = ink, shownImages = shownImages, countMarkers = markers, positioned = position != null) { selection ->
        LazyColumn(Modifier.fillMaxSize().testTag("offline_novel_body")
            .scrollingReaderController(listState, readingVisible, onChapter, onMenu, onBack), state = listState,
            contentPadding = PaddingValues(start = prefs.marginDp.dp, end = prefs.marginDp.dp,
                top = WnSpace.lg, bottom = WnSpace.lg + extraEnd)) {
            itemsIndexed(paragraphs) { index, paragraph ->
                val picture = chapter.images[paragraph]
                if (picture != null) NovelIllustrationView(novelKey, picture, han, rules) {
                    MarkDecodedPage(index, shownImages)
                } else {
                    DisposableEffect(layouts, index) { onDispose { layouts.remove(index) } }
                    Text(display.paragraphs[index].text, style = prefs.novelTextStyle(), color = selection.textColor(index, ink, paper),
                        onTextLayout = { layouts[index] = it },
                        modifier = Modifier.fillMaxWidth().padding(bottom = prefs.paragraphGap)
                            .novelGuideMark(index, selection, ink)
                            .dictionarySelection(display.paragraphs[index].text, { layouts[index] }, { word ->
                                lookupSelection = word.withSource(novelKey, chapter, index, display.paragraphs[index])
                            }, reportPosition = { reportPosition(index) }))
                }
            }
        }
    }
}

/** 离线漫画阅读器：图片直接来自本地文件（file:// 由 Coil 读取） */
@Composable
internal fun OfflineMangaReaderScreen(
    source: String,
    comicId: String,
    loader: ImageLoader,
    startChapterId: String? = null,
    startPage: Int = 1,
    panelEndpoint: EngineEndpoint? = null,
    onBack: () -> Unit,
) {
    val ctx = LocalContext.current
    val root = OfflineStore.runtimeDir(ctx)
    OfflineFileContent(source to comicId, { OfflineStore.mangaFileCatalog(root, source, comicId) }) { catalog ->
        var attempt by remember { mutableIntStateOf(0) }
        val history by produceState<Result<Set<String>>?>(null, catalog, attempt) {
            value = null
            value = withContext(Dispatchers.IO) {
                try {
                    Result.success(OfflineStore.mangaFileReadIds(root, source, comicId, catalog))
                } catch (cancelled: CancellationException) {
                    throw cancelled
                } catch (error: Exception) {
                    Result.failure(error)
                }
            }
        }
        OfflineMangaContent(source, comicId, catalog, history, loader, startChapterId, startPage, panelEndpoint, onRetryHistory = { attempt++ }, onBack = onBack)
    }
}

@Composable
@android.annotation.SuppressLint("UnusedMaterial3ScaffoldPaddingParameter")
private fun OfflineMangaContent(source: String, comicId: String, catalog: OfflineStore.MangaFileCatalog, history: Result<Set<String>>?,
                                loader: ImageLoader, startChapterId: String?, startPage: Int,
                                panelEndpoint: EngineEndpoint?, onRetryHistory: () -> Unit, onBack: () -> Unit) {
    val ctx = LocalContext.current
    val chapters = catalog.readingChapters
    var chapterId by rememberSaveable { mutableStateOf(startChapterId) }
    var entryPage by rememberSaveable { mutableIntStateOf(startPage) }
    var visited by rememberSaveable { mutableStateOf(emptySet<String>()) }
    val chapterIdx = remember(chapterId, chapters) { if (chapterId == null) 0 else chapters.indexOfFirst { it.id == chapterId } }
    val current = chapters.getOrNull(chapterIdx)
    val originals = catalog.chapters.getOrNull(chapterIdx)?.second.orEmpty()
    if (chapterId != null && (current == null || entryPage !in 1..originals.size)) {
        Column(Modifier.fillMaxSize().padding(WnSpace.lg), verticalArrangement = Arrangement.Center) {
            Text("上次阅读的章节或页图已移除。")
            TextButton(onClick = onBack) { Text("返回书架") }
        }
        return
    }
    var magnifierEnabled by rememberSaveable(source, comicId) { mutableStateOf(false) }
    val imageControls = rememberMangaImageControls(source, comicId)
    val handsFree = rememberMangaHandsFree(catalog, current?.id)
    val handPrefs = rememberMangaHandPreferences()
    val turnPrefs = rememberMangaTurnPreferences()
    val turnSettings = turnPrefs.settings
    var turnDialog by rememberSaveable { mutableStateOf(false) }
    var toolsOpen by remember { mutableStateOf(false) }
    var controlsVisible by remember { mutableStateOf(false) }
    var controllerControls by remember { mutableStateOf(false) }
    var progressDragging by remember { mutableStateOf(false) }
    val accessibility = LocalAccessibilityManager.current
    val inputMode = LocalInputModeManager.current
    var tocOpen by remember { mutableStateOf(false) }
    var timelineOpen by rememberSaveable { mutableStateOf(false) }
    val nextUnread = remember(history, chapterIdx, visited, chapters) {
        history?.getOrNull()?.let { nextUnreadMangaChapter(chapters, chapterIdx, it + visited) }
    }
    fun openChapter(index: Int) {
        val target = chapters.getOrNull(index) ?: return
        tocOpen = false
        toolsOpen = false
        controlsVisible = false
        handsFree.stop()
        entryPage = 1
        chapterId = target.id
    }
    var gapPrompt by remember(chapterIdx, catalog) { mutableStateOf<MangaGapPrompt?>(null) }
    var recordedOpen by remember { mutableStateOf(false) }
    fun requestChapter(index: Int) {
        val target = chapters.getOrNull(index) ?: return
        if (gapPrompt != null) return
        val gap = mangaChapterGap(chapters, chapterIdx, index)
        if (gap == null) openChapter(index) else {
            handsFree.stop()
            toolsOpen = false
            gapPrompt = MangaGapPrompt(gap, target.label) { openChapter(index) }
        }
    }
    gapPrompt?.let {
        MangaGapDialog(it, local = true, incomplete = false, dismiss = { gapPrompt = null },
            catalog = { recordedOpen = true })
    }
    if (recordedOpen) {
        val readable = remember(chapters) { chapters.mapTo(HashSet()) { it.id } }
        AlertDialog(onDismissRequest = { recordedOpen = false }, title = { Text("完整目录 · 本机记录") },
            text = { LazyColumn {
                items(catalog.recordedChapters.size) { i ->
                    val row = catalog.recordedChapters[i]
                    Text(row.offlineCatalogLabel + if (row.id in readable) " · 本地可读" else " · 未下载")
                }
            } }, confirmButton = { TextButton(onClick = { recordedOpen = false }) { Text("关闭") } })
    }
    fun leaveReader() {
        // The shell retains saveable destination state on pop. End this session on either back action.
        handsFree.stop()
        chapterId = null
        entryPage = 1
        visited = emptySet()
        onBack()
    }
    BackHandler(onBack = ::leaveReader)
    BackHandler(enabled = controlsVisible) { controlsVisible = false }
    // Title, visible pages and navigation controls must switch chapters together.
    var joinRevision by rememberSaveable(current?.id) { mutableIntStateOf(0) }
    var pendingOriginal by rememberSaveable(current?.id) { mutableStateOf<Int?>(null) }
    val leaves = if (source == "local_cbz") {
        val result by key(current?.id, joinRevision, originals) {
            produceState<Result<List<DiskSpread>>?>(null) {
                value = withContext(Dispatchers.IO) { runCatching { diskSpreads(originals) } }
            }
        }
        if (result == null) { Text("正在读取本地页序…"); return }
        if (result!!.isFailure) { Text("无法读取本地拼接记录"); return }
        result!!.getOrThrow()
    } else remember(originals) { originals.mapIndexed { i, f -> DiskSpread(f, i + 1) } }
    key(current?.id, joinRevision) {
        val images = remember(leaves) { leaves.map { it.file } }
        fun scanSlot(page: Int): Int {
            val base = leaves.indexOfFirst { it.includes(page) }
            if (base < 0 || leaves[base].scanSide.isEmpty()) return base
            val side = scanAnchor(ctx, comicId, current?.id.orEmpty(), page)
            return if (leaves.getOrNull(base + 1)?.let { it.first == page && it.scanSide == side } == true) base + 1 else base
        }
        val initialSlot = scanSlot(entryPage).coerceAtLeast(0)
        var anchor by rememberSaveable { mutableIntStateOf(entryPage) }
        fun originalAt(slot: Int): Int = leaves.getOrNull(slot)?.let { if (it.includes(anchor)) anchor else it.first } ?: slot + 1
        var halfOpen by rememberSaveable { mutableStateOf(false) }
        val turnScope = rememberCoroutineScope()
        val listState = rememberLazyListState(initialFirstVisibleItemIndex = initialSlot)
        val guide = remember(images) { MangaPanelGuide() }
        val rtl = remember(source, comicId, catalog) {
            when (ReaderPrefs.bookDirection(ctx, source, comicId)) {
                "rtl" -> true
                "ltr" -> false
                else -> catalog.rightToLeft
            }
        }
        var soughtSlot by remember { mutableIntStateOf(0) }
        var seekViewport by remember { mutableStateOf<Pair<Int, Int>?>(null) }
        val anchoredSlot by remember(listState) {
            derivedStateOf {
                soughtSlot.takeIf {
                    val anchor = seekViewport
                    anchor != null && listState.firstVisibleItemIndex == anchor.first &&
                        listState.firstVisibleItemScrollOffset == anchor.second
                }
            }
        }
        // A saved LazyListState can predate the edit and describe a different set of screens.
        LaunchedEffect(pendingOriginal, leaves) {
            val target = pendingOriginal ?: return@LaunchedEffect
            val slot = scanSlot(target)
            if (slot >= 0) {
                listState.scrollToItem(slot)
                anchor = target
                soughtSlot = slot
                seekViewport = listState.firstVisibleItemIndex to listState.firstVisibleItemScrollOffset
            }
            pendingOriginal = null
        }
        val currentSlot = anchoredSlot ?: listState.mangaProgressSlot(images.size)
        LaunchedEffect(controlsVisible, controllerControls, currentSlot, current?.id, progressDragging,
            toolsOpen, turnDialog, tocOpen, timelineOpen, handsFree.menu, imageControls.open, accessibility) {
            if (!controlsVisible || controllerControls || progressDragging || toolsOpen || turnDialog ||
                tocOpen || timelineOpen || handsFree.menu || imageControls.open) return@LaunchedEffect
            kotlinx.coroutines.delay(accessibility?.calculateRecommendedTimeoutMillis(READER_CONTROLS_IDLE_HIDE_MS,
                containsIcons = true, containsText = true, containsControls = true) ?: READER_CONTROLS_IDLE_HIDE_MS)
            controlsVisible = false
        }
        LaunchedEffect(current?.id, currentSlot, leaves, pendingOriginal) {
            if (pendingOriginal == null) leaves.getOrNull(currentSlot)?.takeIf { it.scanSide.isNotEmpty() }?.let {
                setScanAnchor(ctx, comicId, current?.id.orEmpty(), it.first, it.scanSide)
            }
        }
        if (current != null && pendingOriginal == null && currentSlot in images.indices) {
            ReportMangaPage(source, comicId, chapterIdx, current.id, current.label, originalAt(currentSlot))
        }
        fun seekSlot(target: Int) {
            if (target !in images.indices) return
            handsFree.stop()
            turnScope.launch {
                listState.scrollToItem(target)
                // The last short page can be visible without reaching the top of the viewport.
                soughtSlot = target
                seekViewport = listState.firstVisibleItemIndex to listState.firstVisibleItemScrollOffset
            }
        }
        val publisher = remember(source, originals) {
            lazy { if (source == "local_cbz") PublisherBook.fromDisk(originals.firstOrNull()?.parentFile) else null }
        }
        MangaPanelDialog(guide, images.size, ::originalAt, panelEndpoint, rtl, imageControls.filter, imageControls.pigment,
            imageControls.refresh, current?.id.orEmpty(), publisher = { slot ->
                val number = originalAt(slot)
                val partial = leaves[slot].side.isNotEmpty() || leaves[slot].scanSide.isNotEmpty()
                withContext(Dispatchers.IO) { publisher.value?.page(number, partial) }
            }, seek = ::seekSlot)
        val scan = remember(images) { ScanDisplay() }
        DisposableEffect(scan) { onDispose { scan.apply(null) } }
        if (scan.slot >= 0) MangaScanComparison(scan, images.size,
            number = ::originalAt, loader = loader,
            read = { i, out -> copyOfflineScan(images[i], out) },
            enhance = { enhanceOfflineScan(ctx, it) },
            onApply = { i -> turnScope.launch { listState.scrollToItem(i) } })
        // 缩放（与在线阅读器同一交互）：双指 1x–5x + 双击放大/复位；换话复位
        var zoom by remember { mutableStateOf(1f) }
        var panOffset by remember { mutableStateOf(Offset.Zero) }
        val transformState = rememberTransformableState { zoomChange, panChange, _ ->
            val next = (zoom * zoomChange).coerceIn(1f, 5f)
            zoom = next
            panOffset = if (next > 1f) panOffset + panChange else Offset.Zero
        }

        val chapterButtons: @Composable () -> Unit = {
            FlowRow(Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(WnSpace.sm),
                verticalArrangement = Arrangement.spacedBy(WnSpace.xs)) {
                OutlinedButton(onClick = { openChapter(chapterIdx - 1) }, enabled = chapterIdx > 0) { Text("上一话", maxLines = 1) }
                OutlinedButton(onClick = { requestChapter(chapterIdx + 1) },
                    enabled = chapterIdx < chapters.size - 1) { Text("下一话", maxLines = 1) }
                TextButton(onClick = { nextUnread?.let(::requestChapter) }, enabled = nextUnread != null,
                    modifier = Modifier.testTag("offline_manga_next_unread")) {
                    Text(if (history?.isSuccess == true && nextUnread == null) "后续无未读" else "下一条未读", maxLines = 1)
                }
            }
        }
        val decoded = remember { mutableStateMapOf<Int, Boolean>() }
        val imageInView by remember(listState, images) {
            derivedStateOf { listState.layoutInfo.visibleMangaSlots(images.size, zoom, panOffset).any { decoded[it] == true } }
        }
        val readingVisible = gapPrompt == null && !recordedOpen && (if (guide.slot >= 0) guide.displayed[guide.slot] != null else imageInView) && scan.slot < 0 && !halfOpen && !timelineOpen && !tocOpen && !toolsOpen && !turnDialog && !imageControls.open && !handsFree.menu
        var saveFailed by remember { mutableStateOf(false) }
        var saveAttempt by remember { mutableIntStateOf(0) }
        val canRecord = readingVisible && current != null && pendingOriginal == null
        LaunchedEffect(canRecord, current?.id) {
            if (canRecord && current != null) visited = visited + current.id
        }
        RememberOfflineWidgetPosition("$source:$comicId", true, current?.id.orEmpty(), current?.label.orEmpty(),
            listState, images.size, chapterIdx, ::originalAt, bookTitle = catalog.bookTitle,
            retry = saveAttempt, onSaveFailure = { saveFailed = it }, decodedSlot = {
                canRecord && (decoded[it] == true || (guide.slot == it && guide.displayed[it] != null))
            }) {
            if (guide.slot < 0) anchoredSlot
            else if (guide.displayed[guide.slot] != null) guide.slot else -1
        }
        VisibleReading("manga", readingVisible)
        if (readingVisible && current != null && guide.slot < 0 && pendingOriginal == null &&
            !listState.isScrollInProgress && decoded[currentSlot] == true &&
            currentSlot in listState.layoutInfo.visibleMangaSlots(images.size, zoom, panOffset)) {
            EinkPageDisplayed(imageControls.refresh, current.id, originalAt(currentSlot))
        }
        MangaHandsFreeMotion(handsFree, listState)
        fun revealControls() {
            handsFree.stop()
            controllerControls = true
            controlsVisible = true
        }
        val imageScanAction: (() -> Unit)? = if (images.isEmpty()) null else ({
            handsFree.stop()
            toolsOpen = false
            scan.slot = listState.firstVisibleItemIndex.coerceIn(images.indices)
        })
        val imageTools: @Composable () -> Unit = {
            MangaImageSettingsButton(imageControls, onScan = imageScanAction, showDialog = false) {
                handsFree.stop(); toolsOpen = false
            }
        }
        val slider: @Composable () -> Unit = {
            MangaToolbarSlider(currentSlot + 1, images.size, seek = {
                progressDragging = true
                seekSlot(it - 1)
            }, finished = { progressDragging = false })
        }
        Scaffold(modifier = Modifier.interruptMangaHandsFree(handsFree), topBar = {
            Column {
            if (controlsVisible) {
            TopAppBar(
                title = {
                    Column {
                        Text(current?.let { "${it.label} · ${chapterIdx + 1}/${chapters.size}" } ?: "离线阅读",
                            maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                },
                navigationIcon = {
                    IconButton(onClick = ::leaveReader) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "返回")
                    }
                },
                actions = {
                    if (handPrefs.hand == MangaToolbarHand.Default) {
                        TextButton(onClick = { handsFree.stop(); tocOpen = true },
                            modifier = Modifier.readerInitialFocus(controllerControls)) { Text("目录") }
                    }
                },
            )
            }
            if (saveFailed || history?.isFailure == true) {
                // The retry action must stay below the toolbar, even while the
                // image canvas remains unchanged underneath the reader chrome.
                val inset = if (controlsVisible) Modifier else Modifier.windowInsetsPadding(
                    WindowInsets.safeDrawing.only(WindowInsetsSides.Top + WindowInsetsSides.Horizontal))
                Surface(modifier = inset.fillMaxWidth(), color = WnColors.surface) {
                    Column {
                        if (saveFailed) {
                            TextButton(onClick = { saveAttempt++ }) { Text("本地阅读进度保存失败 · 重试") }
                        }
                        if (history?.isFailure == true) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Text("本地阅读历史无法读取，仍可逐话阅读。", color = WnColors.danger,
                                    style = MaterialTheme.typography.bodySmall,
                                    modifier = Modifier.weight(1f).padding(start = WnSpace.md))
                                TextButton(onClick = { handsFree.stop(); onRetryHistory() }) { Text("重试读取历史") }
                            }
                        }
                    }
                }
            }
            }
        }, bottomBar = {
            if (controlsVisible && handPrefs.hand != MangaToolbarHand.Default) {
                val toolbarPage = currentSlot + 1
                fun seekPage(target: Int) = seekSlot(target - 1)
                MangaHandToolbar(handPrefs, toolbarPage, images.size, controllerControls,
                    { handsFree.stop(); tocOpen = true }, ::seekPage, { handsFree.stop(); toolsOpen = true },
                    openTimeline = { handsFree.stop(); timelineOpen = true }) {
                    slider()
                }
            } else if (controlsVisible) {
                MangaDefaultToolbar(openTools = { handsFree.stop(); toolsOpen = true }, chapters = {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        TextButton(onClick = { openChapter(chapterIdx - 1) }, enabled = chapterIdx > 0) { Text("上一话") }
                        Text("${currentSlot + 1}/${images.size}页", Modifier.weight(1f).testTag("reader_progress_label"),
                            style = MaterialTheme.typography.labelMedium, textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                        TimelineButton { handsFree.stop(); timelineOpen = true }
                        TextButton(onClick = { requestChapter(chapterIdx + 1) }, enabled = chapterIdx < chapters.size - 1) { Text("下一话") }
                    }
                }, slider = slider, positionText = "${currentSlot + 1}/${images.size}页",
                    openTimeline = { handsFree.stop(); timelineOpen = true })
            }
        }) { _ ->
            // Match the normal reader: controls overlay a stable image viewport.
            Box(Modifier.safeDrawingPadding().fillMaxSize().testTag("offline_manga_chapter:${current?.id}")) {
                Column(Modifier.fillMaxSize()) {
                    MangaMagnifierViewport(magnifierEnabled, loader, Modifier.weight(1f),
                        imageFilter = imageControls.filter, pigment = imageControls.pigment,
                        contentModifier = Modifier.fillMaxSize()
                            .semantics {
                                if (!controlsVisible) customActions = listOf(CustomAccessibilityAction("显示阅读工具") {
                                    revealControls(); true
                                })
                            }
                            .scrollingReaderController(listState, guide.slot < 0 && !handsFree.menu && !imageControls.open && !turnDialog &&
                                !timelineOpen && !toolsOpen && !tocOpen && !recordedOpen && gapPrompt == null && images.isNotEmpty(), shortcuts = turnSettings,
                                onChapter = { requestChapter(chapterIdx + it) },
                                onMenu = {
                                    inputMode.requestInputMode(InputMode.Keyboard)
                                    revealControls()
                                }, onTurn = handsFree::stop, requestFocus = !controlsVisible)
                            .graphicsLayer {
                                scaleX = zoom; scaleY = zoom
                                translationX = panOffset.x; translationY = panOffset.y
                            }
                            // 只有放大状态才接管手势，否则让 LazyColumn 正常滚动
                            .transformable(state = transformState, enabled = zoom > 1f),
                    ) { lensPages ->
                        LazyColumn(Modifier.fillMaxSize().testTag("offline_manga_pages")
                            .continuousReaderTaps(current?.id, onTap = { point ->
                                    val action = turnSettings.tap(point.x, point.y, size.width.toFloat(),
                                        size.height.toFloat(), density, paged = false, rtl = false)
                                    when (action) {
                                        ReaderKeyAction.MENU -> {
                                            handsFree.stop()
                                            controllerControls = false
                                            controlsVisible = !controlsVisible
                                        }
                                        ReaderKeyAction.NEXT_PAGE, ReaderKeyAction.PREVIOUS_PAGE -> if (zoom == 1f) {
                                            handsFree.stop()
                                            turnScope.launch { listState.scrollReaderPage(if (action == ReaderKeyAction.NEXT_PAGE) 1 else -1) }
                                        }
                                        else -> Unit
                                    }
                                }, onDoubleTap = {
                                    if (zoom > 1f) { zoom = 1f; panOffset = Offset.Zero } else zoom = 2f
                                }),
                            state = listState,
                            verticalArrangement = Arrangement.spacedBy(WnSpace.xs)) {
                            itemsIndexed(images) { index, f ->
                                // 与在线阅读器同一排版：按图片原始比例，不写死宽高比
                                // （此前固定 0.7f，长条漫在离线模式被裁掉一截）
                                SubcomposeAsyncImage(
                                    model = scan.applied?.takeIf { it.slot == index }?.let {
                                        ImageRequest.Builder(ctx).data(it.enhanced).allowHardware(false).memoryCachePolicy(coil.request.CachePolicy.DISABLED).build()
                                    } ?: ImageRequest.Builder(ctx).data(f).allowHardware(false).build(),
                                    imageLoader = loader,
                                    contentDescription = f.name,
                                    contentScale = ContentScale.FillWidth,
                                    modifier = Modifier.fillMaxWidth().background(WnColors.bg),
                                    success = { state ->
                                        guide.Track(index, state.result)
                                        MarkDecodedPage(index, decoded)
                                        SubcomposeAsyncImageContent(Modifier.fillMaxWidth()
                                            .mangaLensPage(lensPages, state.result, fit = false),
                                            painter = pigmentPagePainter(state, imageControls.pigment), colorFilter = imageControls.filter)
                                    },
                                    loading = {
                                        // Keep the requested page at the top while decoding. Backfilling
                                        // a shorter placeholder with the preceding long strip changes the anchor.
                                        val placeholder = if (initialSlot > 0 && index == initialSlot)
                                            Modifier.fillMaxWidth().fillParentMaxHeight()
                                        else Modifier.fillMaxWidth().aspectRatio(0.7f)
                                        Box(placeholder, Alignment.Center) {
                                            androidx.compose.material3.CircularProgressIndicator(
                                                strokeWidth = 2.dp)
                                        }
                                    },
                                    error = {
                                        Box(Modifier.fillMaxWidth().aspectRatio(0.7f),
                                            Alignment.Center) {
                                            Text("图片读取失败", color = WnColors.danger,
                                                style = MaterialTheme.typography.labelSmall)
                                        }
                                    },
                                )
                            }
                        }
                    }
                }
                if (handsFree.running) {
                    Surface(Modifier.align(Alignment.BottomCenter).padding(WnSpace.md),
                        color = WnColors.surface, shape = MaterialTheme.shapes.medium) {
                        TextButton(onClick = { handsFree.stop() }) { Text("停止免手持") }
                    }
                } else if (handsFree.atEnd) {
                    Text("已到本地可读末页", Modifier.align(Alignment.BottomCenter)
                        .background(WnColors.surface).padding(WnSpace.sm),
                        style = MaterialTheme.typography.labelSmall, color = WnColors.ink)
                }
            }
        }
        if (timelineOpen && current != null) {
            ReadingTimelineDialog(current.id, originalAt(currentSlot),
                load = { diskMangaTimeline(OfflineStore.runtimeDir(ctx), source, comicId, catalog) },
                close = { timelineOpen = false }) { stop ->
                val target = checkNotNull(chapters.indexOfFirst { it.id == stop.chapter.id }.takeIf { it >= 0 }) { "目标章节已移除。" }
                val files = catalog.chapters[target].second
                val page = stop.mark?.unit ?: 1
                val file = files.getOrNull(page - 1)
                check(file != null && OfflineStore.pageIndex(file.name) == page - 1 &&
                    withContext(Dispatchers.IO) { OfflineStore.isReadableImage(file) }) { "目标原页已不可读，已保留当前位置。" }
                if (target == chapterIdx) {
                    anchor = page
                    seekSlot(leaves.indexOfFirst { it.includes(page) })
                }
                else {
                    openChapter(target)
                    entryPage = page
                }
                timelineOpen = false
            }
        }
        var panelsOpen by rememberSaveable { mutableStateOf(false) }
        var splitOpen by rememberSaveable { mutableStateOf(false) }
        if (panelsOpen && current != null && originals.isNotEmpty())
            MangaPanelEdits(requireNotNull(originals.first().parentFile), originalAt(currentSlot), rtl, loader) { panelsOpen = false }
        if (splitOpen && current != null && originals.isNotEmpty()) {
            MangaScanHalves(requireNotNull(originals.first().parentFile), originalAt(currentSlot), leaves.getOrNull(currentSlot)?.scanSide.orEmpty(), rtl, loader,
                close = { splitOpen = false }) { page, side ->
                splitOpen = false
                setScanAnchor(ctx, comicId, current.id, page, side)
                MangaReadCache.invalidate(source, comicId)
                entryPage = page
                pendingOriginal = page
                joinRevision++
            }
        }
        if (halfOpen) MangaHalfSpreads(originalAt(currentSlot), originals.size,
            leaves.filter { it.side.isNotEmpty() }.associate { it.first to it.side }, rtl, loader,
            image = { n -> originals[n - 1] }, close = { halfOpen = false }) { first, side, previous ->
            val original = originalAt(currentSlot)
            editDiskSpread(ctx, originals, first, side, previous)
            MangaReadCache.invalidate(source, comicId)
            entryPage = original
            pendingOriginal = original
            joinRevision++
        }
        MangaImageSettingsDialog(imageControls, imageScanAction)
        MangaHandsFreeDialog(handsFree, paged = false,
            enabled = images.isNotEmpty() && zoom == 1f && !listState.isScrollInProgress) {
            controlsVisible = false
            handsFree.start()
        }
        if (toolsOpen) MangaToolbarDialog(handPrefs, dismiss = { toolsOpen = false },
            onTurnSettings = { toolsOpen = false; turnDialog = true }, layoutActions = {
            if (source == "local_cbz") TextButton(onClick = { toolsOpen = false; handsFree.stop(); splitOpen = true }) { Text("扫描跨页分半") }
            if (source == "local_cbz") TextButton(onClick = { toolsOpen = false; handsFree.stop(); panelsOpen = true }) { Text("校正本页分镜") }
            if (source == "local_cbz") TextButton(onClick = { toolsOpen = false; handsFree.stop(); halfOpen = true }) {
                Text("拼接相邻半页")
            }
            PanelGuideButton(guide, currentSlot.coerceAtMost(images.lastIndex)) {
                handsFree.stop()
                toolsOpen = false
            }
        }) {
            chapterButtons()
            imageTools()
            MangaMagnifierToggle(magnifierEnabled) {
                magnifierEnabled = !magnifierEnabled
                toolsOpen = false
                controlsVisible = false
            }
            MangaHandsFreeMenu(handsFree, paged = false,
                enabled = images.isNotEmpty() && zoom == 1f && !listState.isScrollInProgress,
                showDialog = false, onOpen = { toolsOpen = false },
                onStart = { toolsOpen = false; controlsVisible = false; handsFree.start() })
        }
        if (turnDialog) MangaTurnDialog(turnPrefs) { turnDialog = false }
        if (tocOpen) {
            AlertDialog(onDismissRequest = { tocOpen = false }, title = { Text("本地目录") },
                text = {
                    LazyColumn(state = rememberLazyListState(chapterIdx.coerceAtLeast(0))) {
                        itemsIndexed(chapters) { index, chapter ->
                            TextButton(onClick = { openChapter(index) }, modifier = Modifier.fillMaxWidth()
                                .testTag("offline_manga_toc:${chapter.id}")) {
                                Text(chapter.offlineCatalogLabel)
                            }
                        }
                    }
                },
                confirmButton = { TextButton(onClick = { tocOpen = false }) { Text("关闭") } })
        }
    }
}

/**
 * 离线设置：只保留**不依赖引擎**的部分。
 *
 * 引擎起不来时，用户仍然需要能改阅读排版、能看到"装的是哪个包"、
 * 能看到本地诊断——这些都不需要引擎。其余设置（书源管理、备份恢复、
 * 任务恢复）如实标注需要引擎，而不是留一个点了报错的入口。
 */
@Composable
internal fun OfflineSettingsScreen(onOpenReaderPrefs: () -> Unit) {
    var showDiag by remember { mutableStateOf(false) }
    LazyColumn(Modifier.fillMaxSize().testTag("offline_settings"),
        contentPadding = PaddingValues(WnSpace.md),
        verticalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
        item {
            Text("设置（离线可用部分）", style = MaterialTheme.typography.titleSmall,
                fontWeight = FontWeight.SemiBold)
            Spacer(Modifier.height(WnSpace.xs))
            Text("阅读排版、产物信息与本地诊断不依赖引擎；书源管理、备份恢复、" +
                "任务恢复需要引擎就绪。",
                style = MaterialTheme.typography.labelSmall,
                color = WnColors.inkDim)
        }
        item { AppLockSettings() }
        item { DetailAccentEntry() }
        item {
            WnHairlineCard(modifier = Modifier.testTag("offline_reader_prefs"),
                onClick = { onOpenReaderPrefs() }) {
                Column(Modifier.padding(WnSpace.md)) {
                    Text("阅读设置", style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium)
                    Text("字号 / 行距 / 主题；漫画纵向连续或横向翻页",
                        style = MaterialTheme.typography.labelSmall,
                        color = WnColors.inkDim)
                }
            }
        }
        item {
            WnHairlineCard(modifier = Modifier.testTag("offline_build_info"),
                onClick = { showDiag = !showDiag }) {
                Column(Modifier.padding(WnSpace.md)) {
                    Text("产物信息", style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.Medium)
                    Text(BuildInfo.summary, style = MaterialTheme.typography.labelSmall,
                        color = WnColors.inkDim)
                }
            }
        }
        if (showDiag) {
            item {
                Text(
                    "本机 android 信息：\n" +
                        "系统 Android ${android.os.Build.VERSION.RELEASE}" +
                        "（API ${android.os.Build.VERSION.SDK_INT}）\n" +
                        "ABI ${android.os.Build.SUPPORTED_ABIS.joinToString(",")}\n" +
                        "设备 ${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL}\n" +
                        "引擎：未就绪（离线模式）",
                    style = MaterialTheme.typography.labelSmall,
                    color = WnColors.inkDim,
                    modifier = Modifier.testTag("offline_diag_text"))
            }
        }
    }
}
