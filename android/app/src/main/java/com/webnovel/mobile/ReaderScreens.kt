@file:OptIn(ExperimentalMaterial3Api::class)

package com.webnovel.mobile

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.outlined.TextFields
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.key
import android.util.LruCache
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.flow.first
import kotlin.math.roundToInt
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import org.json.JSONObject

// ── 主题配色：正文与纸张成对定义 ──────────────────────────────

internal data class ReaderColors(val bg: Color, val fg: Color, val dim: Color, val bar: Color)

internal fun colorsFor(t: ReaderTheme): ReaderColors = when (t) {
    ReaderTheme.Light -> ReaderColors(Color(0xFFFFFFFF), Color(0xFF1A1A1A), Color(0xFF8A8A8A), Color(0xFFF2F2F2))
    ReaderTheme.Paper -> ReaderColors(Color(0xFFF5EFE0), Color(0xFF3A3325), Color(0xFF8C8271), Color(0xFFEAE2CF))
    ReaderTheme.Dark -> ReaderColors(Color(0xFF23221F), Color(0xFFE8E6DD), Color(0xFF8A8A80), Color(0xFF2C2B27))
}

/** 书籍相关路径统一编码：书籍 key 是中文目录名，必须转义后才能进 URL */
internal fun bookPath(key: String, suffix: String = ""): String =
    "/api/books/${Uri.encode(key)}$suffix"

// ── 详情页（原生，替代 WebView 过渡）────────────────────────

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun BookDetailScreen(
    gateway: EngineGateway,
    ep: EngineEndpoint,
    bookKey: String,
    onBack: () -> Unit,
    onRead: (Int, Int, String) -> Unit,
    onShelves: ((String) -> Unit)? = null,
    onReadingStatus: ((String) -> Unit)? = null,
    onRelated: ((RelatedWork) -> Unit)? = null,
    onEditions: ((String) -> Unit)? = null,
    localCatalog: Boolean = false,
    onFullCatalog: () -> Unit = {},
    onActivity: ((String) -> Unit)? = null,
    onReread: ((ChapterItem) -> Unit)? = null,
    onPrivateRead: ((Int, Int, String) -> Unit)? = null,
    onMindMap: (() -> Unit)? = null,
) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    var detail by remember(bookKey) { mutableStateOf<BookDetail?>(null) }
    // 阅读位置来自全局进度端点（详情里的 progress 是抓取任务进度，不是阅读位置）
    var progress by remember { mutableStateOf<ReadProgress?>(null) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var introExpanded by rememberSaveable(bookKey) { mutableStateOf(false) }
    var exportMsg by remember { mutableStateOf<String?>(null) }
    var exporting by remember { mutableStateOf(false) }
    var checkMsg by remember { mutableStateOf<String?>(null) }
    var checking by remember { mutableStateOf(false) }
    // 净化预检结果（dry-run）：确认前不写盘
    var cleaning by remember { mutableStateOf(false) }
    var repeatedFooters by rememberSaveable(bookKey) { mutableStateOf(false) }
    var initialBatch by rememberSaveable(bookKey) { mutableStateOf("") }
    var batchHistory by rememberSaveable(bookKey) { mutableStateOf(false) }
    var cleanPreview by remember { mutableStateOf<org.json.JSONObject?>(null) }
    var showReplacementRules by rememberSaveable(bookKey) { mutableStateOf(false) }
    var showReadingPosition by rememberSaveable(bookKey) { mutableStateOf(false) }
    var showRetention by rememberSaveable(bookKey) { mutableStateOf(false) }
    var showOriginalRecovery by rememberSaveable(bookKey) { mutableStateOf(false) }
    var showRecap by rememberSaveable(bookKey) { mutableStateOf(false) }
    var exportNotes by rememberSaveable(bookKey) { mutableStateOf(false) }
    var showReaderEdition by rememberSaveable(bookKey) { mutableStateOf(false) }
    var showCatalogMatch by rememberSaveable { mutableStateOf(false) }
    var showMetadata by rememberSaveable(bookKey) { mutableStateOf(false) }
    var showTxtChapters by rememberSaveable(bookKey) { mutableStateOf(false) }
    var toolsExpanded by rememberSaveable(bookKey) { mutableStateOf(false) }
    var exportPath by rememberSaveable(bookKey) { mutableStateOf(bookPath(bookKey, "/txt")) }
    var missingCount by remember { mutableIntStateOf(0) }
    var confirmDelete by remember { mutableStateOf(false) }
    var chapterQuery by rememberSaveable(bookKey) { mutableStateOf("") }
    var chapterMode by rememberSaveable(bookKey) { mutableStateOf("all") }
    val toolsListState = rememberLazyListState()
    val detailStates = androidx.compose.runtime.saveable.rememberSaveableStateHolder()
    val catalog = remember(detail, localCatalog) {
        val all = detail?.chapters.orEmpty()
        if (localCatalog) all.localNovelRows() else all
    }
    val visibleChapters = remember(catalog, chapterQuery, chapterMode) {
        filterNovelChapters(catalog, chapterQuery, chapterMode)
    }
    val scope = rememberCoroutineScope()

    // 通过系统文件选择器（SAF）导出全文：内容由本机引擎提供，流式写入选定位置
    fun saveExport(uri: android.net.Uri?) {
        if (uri == null) {
            exportMsg = "已取消导出"
            return
        }
        val selectedExportPath = exportPath
        scope.launch {
            exporting = true; exportMsg = "正在导出…"
            exportMsg = try {
                val r = Export.streamToUri(ctx, ep.port, ep.token, selectedExportPath, uri)
                "已导出 ${Export.human(r.bytes)}" + (r.warning?.let { "（$it）" } ?: "")
            } catch (t: kotlinx.coroutines.CancellationException) {
                throw t
            } catch (t: Throwable) {
                "导出失败：${t.message ?: t.javaClass.simpleName}"
            }
            exporting = false
        }
    }
    val exportLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/plain"), ::saveExport)
    val epubLauncher = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/epub+zip"), ::saveExport)

    fun reload() {
        scope.launch {
            loading = true; error = null
            val r = gateway.httpText(ep.port, bookPath(bookKey))
            val d = if (r.ok) EngineData.bookDetail(r.body) else null
            if (d == null) {
                error = "读取目录失败：HTTP ${r.code}${if (r.body.isNotBlank()) " · ${r.body.take(120)}" else ""}"
            } else {
                detail = d
                val pr = gateway.httpText(ep.port, bookPath(bookKey, "/progress"))
                progress = (if (pr.ok) EngineData.readProgress(pr.body) else null)
                    ?: ReadProgress(0, 0, "", note = "暂时无法读取进度，可重试或从目录选章")
            }
            loading = false
        }
    }
    LaunchedEffect(bookKey) { reload() }

    fun previewCleaning() {
        scope.launch {
            cleaning = true; checkMsg = "正在统计需要净化的章节…"
            val r = gateway.httpPost(
                ep.port, bookPath(bookKey, "/reclean?dry_run=1"))
            val o = runCatching {
                org.json.JSONObject(r.body)
            }.getOrNull()
            cleaning = false
            if (!r.ok || o == null || o.optJSONArray("candidates") == null || o.optString("revision").isBlank()) {
                checkMsg = "净化预检失败：HTTP ${r.code}"
            } else {
                cleanPreview = o
                val ch = o.optInt("changed")
                val lines = o.optInt("removed_lines")
                val chars = o.optInt("removed_chars")
                checkMsg = if (ch == 0 && o.optInt("kept_count") > 0) {
                    "本次无需净化，已保留 ${o.optInt("kept_count")} 章原文"
                } else if (ch == 0) {
                    "已下载正文没有需要应用的变更"
                } else {
                    "预计变更 $ch 章，减少 $lines 行、约 $chars 字。请核对逐章差异。"
                }
            }
        }
    }

    if (showReadingPosition) ReadingPositionDialog(gateway, ep, PositionWork("novel", bookKey), detail?.name.orEmpty()) { changed ->
        showReadingPosition = false
        if (changed) reload()
    }
    if (showRetention) WorkRetentionDialog(gateway, ep, bookKey, null, detail?.name.orEmpty()) { changed ->
        showRetention = false
        if (changed) reload()
    }
    if (showOriginalRecovery) {
        NovelRecoveryScreen(bookKey, ep.port, gateway, onClose = { showOriginalRecovery = false },
            onChanged = { reload() })
        return
    }

    if (showReplacementRules) {
        NovelReplacementRulesScreen(bookKey, ep.port, gateway,
            onClose = { showReplacementRules = false },
            onPreview = { showReplacementRules = false; previewCleaning() },
            onRecovery = { showOriginalRecovery = true })
        return
    }

    fun checkForUpdates() {
        scope.launch {
            checking = true
            checkMsg = "正在检查更新…"
            // 检查是**异步**的：先 202，再轮询 check-status（与网页端一致）
            val start = gateway.httpPost(
                ep.port, bookPath(bookKey, "/check-update"))
            if (!start.ok && start.code != 202) {
                checkMsg = "检查更新失败：HTTP ${start.code}"
            } else {
                // 检查更新本身**不建任务**（只有"下载缺失章节"才建），
                // 所以超时不能说"可在下载页看任务"——那是另一件事。
                // 实测慢源（分页目录 60+ 页）单次检查可到 20s 左右。
                var msg = "检查仍在进行（源站较慢），稍后再点一次「检查更新」查看结果"
                for (i in 0 until 20) {
                    delay(1500)
                    val st = gateway.httpText(
                        ep.port, bookPath(bookKey, "/check-status"))
                    // 文案与缺失数口径的唯一来源是
                    // EngineData.novelUpdateCheck（可被用例钉住）：
                    //  · 缺失数用服务端的 missing_count；
                    //  · "目录未取全/源站不可达"如实透出；
                    //  · 老服务端缺字段时回退 new+failed。
                    val chk = EngineData.novelUpdateCheck(st.body)
                    // 仍在检查就继续轮询（慢源目录 60+ 页，实测可到 20s）
                    if (chk.status == "checking") continue
                    missingCount = chk.missingCount
                    msg = chk.label
                    break
                }
                checkMsg = msg
            }
            checking = false
        }
    }

    fun downloadMissing() {
        scope.launch {
            // 缺失章节由服务端登记，这里只提交"按缺失清单增量下载"
            val r = gateway.httpPost(
                ep.port, bookPath(bookKey, "/download-missing"))
            checkMsg = if (r.ok) {
                "已创建增量下载任务（见下载页）"
            } else {
                "创建失败：HTTP ${r.code} ${r.body.take(80)}"
            }
        }
    }

    BackHandler(enabled = toolsExpanded) { toolsExpanded = false }
    DetailAccentScaffold(DetailCover.Novel(bookKey), revision = showReaderEdition to detail?.coverAsset) { pad ->
        val d = detail
        if (d != null) ReadingPageTitle(ActivityBook("novel", bookKey), d.name)
        val record = progress
        val localStart = if (localCatalog) catalog.localResume(record) else null
        val resume = if (localCatalog) localStart?.index else d?.resumeIndex(record)?.takeIf { catalog.isNotEmpty() }
        fun start(open: (Int, Int, String) -> Unit) {
            if (resume != null) open(resume, record?.pct ?: 0, localStart?.url
                ?: record?.url?.ifBlank { null } ?: catalog.firstOrNull { it.index == resume }?.url.orEmpty())
        }
        Box(Modifier.fillMaxSize().padding(pad)) {
            when {
                loading || d == null || error != null -> Column(Modifier.padding(WnSpace.lg)) {
                    TextButton(onClick = onBack) { Text("← 返回") }
                    if (loading) CircularProgressIndicator()
                    else {
                        Text(error ?: "书籍不存在", color = MaterialTheme.colorScheme.error)
                        Button(onClick = ::reload) { Text("重试") }
                    }
                }
                toolsExpanded -> {
                    LazyColumn(Modifier.align(Alignment.TopCenter).widthIn(max = 840.dp).fillMaxSize().testTag("novel_detail_tools"),
                        state = toolsListState, contentPadding = PaddingValues(bottom = WnSpace.xl)) {
                        item {
                            Column(Modifier.padding(horizontal = WnSpace.lg)) {
                                TextButton(onClick = { toolsExpanded = false }, modifier = Modifier.heightIn(min = 48.dp).testTag("novel_tools_toggle")) { Text("← 返回") }
                                Text("更多工具 · ${d.name}", Modifier.semantics { heading() }, style = MaterialTheme.typography.titleLarge)
                                Text(if (localCatalog) "本地目录 ${catalog.size} 章" else "完整目录 ${d.total} 章 · 已下载 ${d.done} 章",
                                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                        item {
                            NovelToolGroup("阅读与书架") {
                                onPrivateRead?.let { open ->
                                    PrivateReadingEntry(resume != null && record?.note.isNullOrBlank()) { start(open) }
                                }
                                WorkTagButton(gateway, ep, ActivityBook("novel", bookKey))
                                onReadingStatus?.let { edit ->
                                    TextButton(onClick = { edit(shelfNovel(d.name, key = bookKey, author = d.author, tags = d.tags)) }) { Text("阅读状态") }
                                }
                                onShelves?.let { open ->
                                    TextButton(onClick = { open(shelfNovel(d.name, key = bookKey, author = d.author, tags = d.tags)) }) { Text("书架分组") }
                                }
                                onEditions?.let { open ->
                                    TextButton(onClick = { open(d.editionRef(bookKey).json().toString()) },
                                        modifier = Modifier.testTag("edition_entry")) { Text("作品版本") }
                                }
                                onRelated?.let { RelatedWorksButton(gateway, ep, "novel", key = bookKey, open = it) }
                            }
                        }
                        item {
                            NovelToolGroup("导出与转移") {
                                TextButton(onClick = { exportNotes = true }, modifier = Modifier.testTag("detail_note_export")) { Text("导出阅读笔记") }
                                TextButton(onClick = {
                                    exportPath = bookPath(bookKey, "/txt")
                                    exportLauncher.launch(Export.safeFileName(d.name, "book") + ".txt")
                                }, enabled = !exporting) { Text(if (exporting) "导出中…" else "导出 TXT") }
                                TextButton(onClick = { showReaderEdition = true }, enabled = !exporting && !cleaning,
                                    modifier = Modifier.testTag("reader_edition_button")) { Text("导出电子书") }
                                d.originalFormat?.let { format ->
                                    TextButton(onClick = {
                                        exportPath = bookPath(bookKey, "/original")
                                        val launcher = if (format == "epub") epubLauncher else exportLauncher
                                        launcher.launch(Export.safeFileName(d.name, "book") + "." + format)
                                    }, enabled = !exporting) { Text("保存导入原文件") }
                                }
                                TextButton(onClick = { ctx.startActivity(VolumeExportActivity.novel(ctx, bookKey, d.name)) },
                                    enabled = !exporting && !cleaning) { Text("按卷与格式导出") }
                                BookTransferButton(gateway, ep, "novel", bookKey)
                            }
                            exportMsg?.let { Text(it, Modifier.padding(horizontal = WnSpace.lg), color = MaterialTheme.colorScheme.primary) }
                        }
                        item {
                            NovelToolGroup("正文与书库维护") {
                                ReadingPositionEntry { showReadingPosition = true }
                                if (d.chapters.any { it.downloaded }) RetentionEntry { showRetention = true }
                                TextButton(onClick = { showCatalogMatch = true }) { Text("匹配外部书目") }
                                if (!d.localImport) SourceHistoryEntry(bookKey, localCatalog, gateway, ep.port)
                                if (!localCatalog && !d.localImport) {
                                    TextButton(onClick = ::checkForUpdates, enabled = !checking) { Text(if (checking) "检查中…" else "检查更新") }
                                    if (d.bookUrl.isNotBlank() && d.done > 0) NovelIllustrationRepair(gateway, ep, bookKey, d.chapters)
                                    if (d.bookUrl.isNotBlank()) RecentChaptersEntry(gateway, ep, bookKey)
                                    if (missingCount > 0) TextButton(onClick = ::downloadMissing) { Text("下载缺失章节（$missingCount）") }
                                    TextButton(onClick = { showMetadata = true }, enabled = !checking && !cleaning,
                                        modifier = Modifier.testTag("novel_metadata_button")) { Text("刷新书名与作者") }
                                }
                                TextButton(onClick = ::previewCleaning, enabled = !cleaning && !checking,
                                    modifier = Modifier.testTag("reclean_button")) { Text(if (cleaning) "统计中…" else "净化正文") }
                                TextButton({ repeatedFooters = true }, enabled = !cleaning && !checking,
                                    modifier = Modifier.testTag("repeated_footers")) { Text("查找重复页脚") }
                                TextButton({ initialBatch = ""; batchHistory = true }, enabled = !cleaning,
                                    modifier = Modifier.testTag("reclean_history")) { Text("历次清洗") }
                                TextButton(onClick = { showReplacementRules = true }, enabled = !cleaning,
                                    modifier = Modifier.testTag("novel_replacement_rules")) { Text("正文替换规则") }
                                TextButton(onClick = { showOriginalRecovery = true }, enabled = !cleaning && !checking,
                                    modifier = Modifier.testTag("novel_recovery_button")) { Text("恢复清洗前原文") }
                                if (d.canAdjustTxtChapters) TextButton(onClick = { showTxtChapters = true }, enabled = !cleaning,
                                    modifier = Modifier.testTag("novel_txt_chapters_button")) { Text("调整分章") }
                                TextButton(onClick = { confirmDelete = true }) { Text("从书架删除", color = MaterialTheme.colorScheme.error) }
                            }
                            checkMsg?.let { Text(it, Modifier.padding(horizontal = WnSpace.lg), color = MaterialTheme.colorScheme.onSurfaceVariant) }
                        }
                    }
                }
                else -> detailStates.SaveableStateProvider("overview") {
                    val current = if (record?.started == true && record.note.isBlank()) {
                        if (record.url.isNotBlank()) catalog.singleOrNull { it.url == record.url }
                        else catalog.firstOrNull { it.index == record.idx }
                    } else null
                    NovelDetailPanes(information = { openCatalog ->
                        Column(Modifier.fillMaxWidth().padding(horizontal = WnSpace.lg, vertical = WnSpace.sm)) {
                            TextButton(onClick = onBack) { Text("← 返回") }
                            d.coverAsset?.let { asset ->
                                coil.compose.AsyncImage(java.io.File(OfflineStore.runtimeDir(ctx), "books/$bookKey/assets/$asset"),
                                    "本地版本封面", Modifier.size(64.dp, 88.dp))
                            }
                            NovelSummary(d, record, if (localCatalog) catalog.size else null, introExpanded) { introExpanded = !introExpanded }
                            Spacer(Modifier.height(WnSpace.sm))
                            if (!record?.note.isNullOrBlank()) Text(record?.note.orEmpty(), color = MaterialTheme.colorScheme.onSurfaceVariant)
                            Button(onClick = {
                                if (!record?.note.isNullOrBlank()) reload()
                                else start(onRead)
                            }, enabled = resume != null || !record?.note.isNullOrBlank(), shape = WnPillShape,
                                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("novel_detail_read")) {
                                Text(when {
                                    !record?.note.isNullOrBlank() -> "重新检查进度"
                                    resume == null -> if (localCatalog) "请从本地目录选章" else "暂无章节"
                                    record?.started == true -> "继续阅读 第 $resume 章"
                                    else -> "开始阅读"
                                })
                            }
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                                OutlinedButton(onClick = openCatalog, modifier = Modifier.heightIn(min = 48.dp)) { Text("查看目录") }
                                NovelRecapButton { showRecap = true }
                                onMindMap?.let { MindMapEntry(it) }
                                BookActivityEntry(onActivity?.let { open -> { open(d.name) } })
                                val first = catalog.firstOrNull()
                                if (record?.started == true && first?.downloaded == true && onReread != null) {
                                    TextButton(onClick = { onReread(first) }) { Text(if (localCatalog) "从本地首章重读" else "从头重读") }
                                }
                                TextButton(onClick = { toolsExpanded = true }, modifier = Modifier.heightIn(min = 48.dp).testTag("novel_tools_toggle")) { Text("更多工具") }
                            }
                            AdvisoryDetail(gateway, ep, d.advisoryWork())
                            PublisherDetails(d)
                        }
                    }) { heading, locate ->
                        item(key = "chapter_filters") {
                            Column(Modifier.fillMaxWidth().padding(horizontal = WnSpace.lg, vertical = WnSpace.sm)) {
                                Text(if (localCatalog) "本地目录 · ${catalog.size} 章" else "完整目录 ${d.total} 章",
                                    heading.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
                                if (!localCatalog) Text(buildString {
                                    append("已下载 ${d.done} 章")
                                    if (d.failedCount > 0) append(" · 失败 ${d.failedCount} 章")
                                    if (d.crawlStatus == "running") append(" · 抓取中 ${d.crawlCompleted}/${d.crawlTotal}")
                                }, style = MaterialTheme.typography.bodySmall)
                                FlowRow(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                                    if (localCatalog) TextButton(onClick = onFullCatalog) { Text("查看完整目录") }
                                    if (current != null) TextButton(onClick = {
                                        chapterQuery = ""
                                        chapterMode = "all"
                                        locate(catalog.indexOf(current))
                                    }) { Text("定位在读") }
                                }
                                OutlinedTextField(value = chapterQuery, onValueChange = { chapterQuery = it },
                                    label = { Text("查找章节（章名或目录序号）") }, singleLine = true,
                                    modifier = Modifier.fillMaxWidth().testTag("novel_chapter_query"))
                                if (!localCatalog) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    for ((mode, label) in listOf("all" to "全部", "downloaded" to "已下载", "missing" to "待下载")) {
                                        FilterChip(selected = chapterMode == mode, onClick = { chapterMode = mode },
                                            label = { Text(label) }, modifier = Modifier.testTag("novel_chapter_filter_$mode"))
                                    }
                                }
                                Text("显示 ${visibleChapters.size} / ${catalog.size} 章 · 纯数字按目录序号定位",
                                    style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.testTag("novel_chapter_filter_summary"))
                                if (chapterQuery.isNotEmpty() || chapterMode != "all") {
                                    TextButton(onClick = { chapterQuery = ""; chapterMode = "all" },
                                        modifier = Modifier.testTag("novel_chapter_filter_reset")) { Text("清除章节筛选") }
                                }
                                if (visibleChapters.isEmpty()) Text(when {
                                    catalog.isNotEmpty() -> "没有匹配的章节，可更换关键词或筛选条件。"
                                    localCatalog -> "本机还没有可读章节。"
                                    else -> "本书暂无章节。"
                                },
                                    style = MaterialTheme.typography.bodyMedium,
                                    modifier = Modifier.padding(vertical = WnSpace.md))
                            }
                        }
                        items(visibleChapters, key = { it.index }) { c ->
                            ChapterRow(c, isCurrent = c == current, beforeCurrent = current != null && c.index < current.index) {
                                onRead(c.index, if (c == current) record?.pct ?: 0 else 0, c.url)
                            }
                        }
                    }
                }
            }
        }
    }
    detail?.takeIf { showTxtChapters && it.canAdjustTxtChapters }?.let { book ->
        key(bookKey, ep) {
            NovelTxtChapterDialog(book.txtChapterRule, gateway, ep.port, bookKey,
                onClose = { showTxtChapters = false },
                onApplied = { showTxtChapters = false; reload() })
        }
    }
    if (showCatalogMatch) CatalogMatchDialog(gateway, ep, bookKey, null, { showCatalogMatch = false }) { reload() }
    if (showMetadata) {
        NovelMetadataDialog(bookKey, ep.port, gateway, onClose = { showMetadata = false }, onChanged = { reload() })
    }
    if (showReaderEdition) {
        key(bookKey, ep) {
            ReaderEditionDialog(bookKey,
                get = { gateway.httpText(ep.port, it) },
                fetchEpubCover = if (localCatalog) null else { -> gateway.httpPost(ep.port, bookPath(bookKey, "/epub/cover")) },
                checkEpub = { options, revision ->
                    gateway.httpPost(ep.port, bookPath(bookKey, "/epub/check?$options&revision=$revision"))
                },
                onClose = { showReaderEdition = false },
                onOpenChapter = { index, url ->
                    showReaderEdition = false
                    onRead(index, 0, url)
                },
                onExport = { path, format ->
                    exportPath = path
                    showReaderEdition = false
                    val launcher = if (format == "epub") epubLauncher else exportLauncher
                    launcher.launch(Export.safeFileName(detail?.name ?: "book", "book") + "-阅读版.$format")
                })
        }
    }
    if (showRecap) NovelRecapDialog(bookKey, gateway, ep.port) { showRecap = false }
    if (exportNotes) {
        val api = remember(gateway, ep.port, bookKey) { AnnotationApi(gateway, ep.port, bookKey) }
        NoteExportDialog(api) { exportNotes = false }
    }
    if (repeatedFooters) RepeatedFootersDialog(gateway, ep.port, bookKey,
        onClose = { repeatedFooters = false },
        onBatches = { id -> repeatedFooters = false; initialBatch = id; batchHistory = true },
        onExport = { repeatedFooters = false; showReaderEdition = true })
    if (batchHistory) CleaningBatchesDialog(gateway, ep.port, bookKey, initialBatch = initialBatch,
        onChanged = { reload() }, close = { batchHistory = false })
    cleanPreview?.let { o ->
        NovelCleaningDialog(o, bookKey, ep.port, gateway, onDismiss = { cleanPreview = null }) { keep ->
            cleanPreview = null
            scope.launch {
                cleaning = true; checkMsg = "正在净化已下载正文…"
                val body = org.json.JSONObject().put("dry_run", false).put("revision", o.getString("revision"))
                    .put("keep", org.json.JSONArray(keep))
                val r = gateway.httpPost(ep.port,
                    bookPath(bookKey, "/reclean"), body.toString())
                val res = runCatching { org.json.JSONObject(r.body) }.getOrNull()
                cleaning = false
                checkMsg = if (r.code == 409) {
                    (res?.optString("error")?.takeIf { it.isNotBlank() } ?: "净化预览已过期") + "。请重新预览并核对差异。"
                } else if (!r.ok || res == null) {
                    "净化失败：HTTP ${r.code} ${r.body.take(80)}"
                } else {
                    "已净化 ${res.optInt("changed")} 章（删除 " +
                        "${res.optInt("removed_lines")} 行 / ${res.optInt("removed_chars")} 字）" +
                        (if (res.optInt("kept_count") > 0) "；已保留 ${res.optInt("kept_count")} 章原文" else "") +
                        (if (res.optBoolean("txt_rebuilt")) "；全文导出已重建" else "") +
                        (if (res.optJSONArray("failed")?.length() ?: 0 > 0) {
                            val failures = res.optJSONArray("failed")!!
                            "；${failures.length()} 项失败：" +
                                (0 until minOf(3, failures.length())).joinToString("；") { i ->
                                    failures.optJSONObject(i)?.optString("reason")?.take(100)
                                        ?: "未知错误"
                                }
                        } else "")
                }
                reload()
            }
        }
    }
    if (confirmDelete) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("从书架删除？") },
            text = {
                Text(
                    "书目录会被移入本机 data/trash（可人工恢复），阅读进度与已下载章节缓存都不再出现在书架里。" +
                        "此操作不会联网。"
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    confirmDelete = false
                    scope.launch {
                        val r = gateway.httpDelete(ep.port, bookPath(bookKey))
                        exportMsg = if (r.ok) "已从书架删除：${detail?.name ?: bookKey}"
                                    else "删除失败：HTTP ${r.code} ${r.body.take(80)}"
                        if (r.ok) onBack()
                    }
                }) { Text("删除") }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("取消") } },
        )
    }
}

@Composable
private fun PublisherDetails(d: BookDetail) {
    Text("无障碍信息（出版者声明）", modifier = Modifier.semantics { heading() },
        style = MaterialTheme.typography.titleSmall)
    val publisher = d.publisherAccessibility
    if (publisher.summary.isNotBlank()) Text(publisher.summary, style = MaterialTheme.typography.bodyMedium)
    if (publisher.features.isNotEmpty()) {
        Text("声明特性：" + publisher.features.joinToString("、"), style = MaterialTheme.typography.bodyMedium)
    }
    val status = when {
        publisher.unavailable -> "无法从导入原文件读取声明"
        publisher.summary.isBlank() && publisher.features.isEmpty() -> "未提供信息"
        else -> "本机尚未验证这些声明。"
    }
    Text(status, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)

}

@Composable
private fun ChapterRow(c: ChapterItem, isCurrent: Boolean, beforeCurrent: Boolean, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable { onClick() }
            .padding(horizontal = WnSpace.lg, vertical = WnSpace.md),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            "${c.index}",
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.padding(end = WnSpace.sm),
        )
        Text(
            c.label,
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurface,
            maxLines = 2,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.weight(1f),
        )
        Column(horizontalAlignment = Alignment.End, modifier = Modifier.padding(start = WnSpace.sm)) {
            if (isCurrent) Text("在读", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.primary)
            else if (beforeCurrent) Text("进度之前", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(when {
                c.failed -> "失败"
                c.downloaded -> "已下载"
                else -> "未下载"
            }, style = MaterialTheme.typography.labelSmall, color = if (c.failed) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
    HorizontalDivider(color = MaterialTheme.colorScheme.outline)
}

// ── 原生小说阅读器 ───────────────────────────────────────────

private data class ReaderChapter(
    val content: ChapterContent,
    val units: NovelReadingUnits? = null,
    val markers: Set<String> = content.imageMarkers,
)

private data class NovelReaderPage(
    val layoutId: Int,
    val chapter: ReaderChapter,
    val restorePct: Int = 0,
    val position: PublicationPosition? = null,
    val text: NovelTextTarget? = null,
    val viewport: PublicationViewport = PublicationViewport(),
) {
    var displayedHanMode by mutableStateOf(NovelHanMode.Original)
}

private data class HistorySelection(val index: Int, val expected: NovelJumpPoint)

private data class ReaderJumpRequest(
    val index: Int, val url: String,
    val position: PublicationPosition? = null,
    val selection: HistorySelection? = null,
    val allowMissing: Boolean = false,
    val bookmark: TimelineExcerpt? = null,
)

// A verified chapter is laid out behind the dialog. The current page stays mounted
// until scrollToItem has placed the requested text and the history move is accepted.
private data class ReaderLanding(
    val page: NovelReaderPage, val destination: NovelJumpPoint, val selection: HistorySelection?,
)

private fun chapterPath(bookKey: String, index: Int, url: String) =
    bookPath(bookKey, "/chapter/$index?chapter_url=${Uri.encode(url)}")

private suspend fun readerChapter(body: String): ReaderChapter? = withContext(Dispatchers.Default) {
    val content = EngineData.chapter(body) ?: return@withContext null
    val json = JSONObject(body)
    val counts = json.optJSONObject("reading_units")
    val cjk = counts?.optInt("cjk_chars", -1) ?: -1
    val words = counts?.optInt("words", -1) ?: -1
    val units = if (cjk >= 0 && words >= 0) NovelReadingUnits(cjk, words) else null
    ReaderChapter(content, units)
}

@Composable
fun NovelReaderScreen(
    gateway: EngineGateway,
    ep: EngineEndpoint,
    bookKey: String,
    startIndex: Int,
    startPct: Int,
    onBack: () -> Unit,
    startUrl: String = "",
    cachedOnly: Boolean = false,
    timeBudgetMinutes: Int? = null,
    localCatalog: Boolean = false,
    onTopics: (() -> Unit)? = null,
    onMindMap: (() -> Unit)? = null,
) = key(bookKey, startIndex, cachedOnly) {
    ReadingScreenAwake()
    val ctx = androidx.compose.ui.platform.LocalContext.current
    var prefs by remember { mutableStateOf(ReaderPrefs.load(ctx)) }
    val guide = rememberNovelGuideSettings()
    val han = rememberNovelHanSettings()
    val aliases = rememberNovelAliases(bookKey)
    var index by rememberSaveable(bookKey) { mutableIntStateOf(startIndex.coerceAtLeast(1)) }
    var liveUrl by rememberSaveable(bookKey) { mutableStateOf(startUrl) }
    var activeLayoutId by rememberSaveable { mutableIntStateOf(0) }
    var nextLayoutId by remember { mutableIntStateOf(activeLayoutId) }
    var page by remember { mutableStateOf<NovelReaderPage?>(null) }
    val privateReading = LocalPrivateReading.current
    val reminder = LocalReminderTarget.current
    var reminderOpened by rememberSaveable { mutableStateOf(false) }
    val openingReminder = reminder != null && !reminderOpened
    var reminderAttempt by remember { mutableIntStateOf(0) }
    var reminderProblem by remember { mutableStateOf<Int?>(null) }
    var reminderMeasured by remember { mutableStateOf<CompletableDeferred<Int?>?>(null) }
    val chapter = page?.chapter?.content
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var crawling by remember { mutableStateOf(false) }
    var crawlMsg by remember { mutableStateOf<String?>(null) }
    var showToc by remember { mutableStateOf(false) }
    var audioPairUrl by rememberSaveable(bookKey) { mutableStateOf<String?>(null) }
    var publisherChapter by rememberSaveable(bookKey) { mutableStateOf<String?>(null) }
    var publisherNarration by rememberSaveable(bookKey) { mutableStateOf(false) }
    var showPrefs by remember { mutableStateOf(false) }
    var showLocations by rememberSaveable(bookKey) { mutableStateOf(false) }
    val annotationApi = remember(gateway, ep.port, bookKey) { AnnotationApi(gateway, ep.port, bookKey) }
    var showTimeline by rememberSaveable(bookKey) { mutableStateOf(false) }
    var translationEntry by rememberSaveable(bookKey) { mutableStateOf<String?>(null) }
    var parallelEntry by rememberSaveable(bookKey) { mutableStateOf<String?>(null) }
    var noteVersion by remember { mutableIntStateOf(0) }
    var showSpeech by remember { mutableStateOf(false) }
    var showNotes by rememberSaveable(bookKey) { mutableStateOf(false) }
    var draftUrl by rememberSaveable(bookKey) { mutableStateOf<String?>(null) }
    var draftRevision by rememberSaveable { mutableStateOf("") }
    var draftStart by rememberSaveable { mutableIntStateOf(0) }
    var showReferences by remember { mutableStateOf(false) }
    var showDailyPlan by rememberSaveable(bookKey) { mutableStateOf(false) }
    var referenceSource by remember { mutableStateOf<NovelReferenceSource?>(null) }
    var visibleParagraph by remember { mutableIntStateOf(-1) }
    val history = rememberNovelJumpHistory(bookKey)
    var lastReadable by remember { mutableStateOf<NovelJumpPoint?>(null) }
    var showHistory by remember { mutableStateOf(false) }
    var pendingJump by remember { mutableStateOf<ReaderJumpRequest?>(null) }
    var navigationSession by remember { mutableIntStateOf(0) }
    var jumpAttempt by remember { mutableIntStateOf(0) }
    var jumpError by remember { mutableStateOf<String?>(null) }
    var landing by remember { mutableStateOf<ReaderLanding?>(null) }
    var preview by rememberSaveable(bookKey) { mutableStateOf<Pair<Int, String>?>(null) }
    var posPct by rememberSaveable(bookKey) { mutableIntStateOf(startPct) }
    val cache = remember(bookKey) { LruCache<Int, ReaderChapter>(6) }
    var loadGeneration by remember(bookKey) { mutableIntStateOf(0) }
    val scope = rememberCoroutineScope()
    val bg = colorsFor(prefs.theme)

    var retryIndex by remember { mutableIntStateOf(startIndex) }
    var retryUrl by remember { mutableStateOf(startUrl) }
    var retryPct by remember { mutableIntStateOf(startPct) }

    fun cancelJump() {
        pendingJump = null
        landing = null
        jumpError = null
    }

    fun closeNavigation() {
        navigationSession++
        cancelJump()
        showToc = false
        showLocations = false
        showTimeline = false
        showNotes = false
        showSpeech = false
        draftUrl = null
        showReferences = false
        showDailyPlan = false
        referenceSource = null
        showHistory = false
        showPrefs = false
        preview = null
    }

    fun openReferences(source: NovelReferenceSource?) {
        closeNavigation()
        referenceSource = source
        showReferences = true
    }

    fun currentPoint(): NovelJumpPoint? {
        if (loading || error != null) return null
        val current = page ?: return null
        val position = current.viewport.capture?.invoke() ?: return null
        return current.chapter.content.jumpPoint(position)
    }

    var localRows by remember(bookKey) { mutableStateOf(emptyList<ChapterItem>()) }

    fun requestJump(request: ReaderJumpRequest) {
        cancelJump()
        if (request.url.isBlank()) {
            jumpError = "原章节缺少稳定标识，请重新选择。"
            return
        }
        if (localCatalog && localRows.none { it.url == request.url }) {
            jumpError = "原章节不在本地目录，请重新选择。"
            return
        }
        pendingJump = request
        jumpAttempt++
    }

    fun visit(row: Int, point: NovelJumpPoint) {
        val anchor = point.position.anchor
        requestJump(ReaderJumpRequest(anchor.index, anchor.url, point.position, HistorySelection(row, point)))
    }

    /** 读一章：先用内存缓存，未命中再请求；正文只有 downloaded=true 才作数 */
    suspend fun load(idx: Int, restore: Int = 0, expected: String = "", reopening: Boolean = false) {
        if (!reopening) {
            currentPoint()?.let { lastReadable = it }
            closeNavigation()
        }
        retryIndex = idx; retryUrl = expected; retryPct = restore
        visibleParagraph = -1
        val generation = ++loadGeneration
        loading = true; error = null; crawlMsg = null; crawling = false
        if (cachedOnly && (startUrl.isBlank() || timeBudgetMinutes !in 1..1440)) {
            error = "筛选条件或原章节标识已失效，请返回重新选择"
            loading = false
            return
        }
        if (localCatalog) {
            val response = gateway.httpText(ep.port, bookPath(bookKey))
            val rows = if (response.ok) EngineData.bookDetail(response.body)?.chapters?.localNovelRows() else null
            if (generation != loadGeneration) return
            localRows = rows.orEmpty()
            val exists = localRows.any { if (expected.isEmpty()) it.index == idx && it.url.isEmpty() else it.url == expected }
            if (!exists) {
                error = if (rows == null) "本地目录读取失败" else "该章已不在本地目录，请返回选章"
                loading = false
                return
            }
        }
        val layoutId = if (reopening) activeLayoutId else ++nextLayoutId
        val hit = cache[idx]?.takeIf { !cachedOnly && !localCatalog && (expected.isEmpty() || it.content.url == expected) }
        if (hit != null) {
            posPct = restore
            activeLayoutId = layoutId
            page = NovelReaderPage(layoutId, hit, restore); index = idx; liveUrl = hit.content.url; loading = false
            return
        }
        val pace = if (cachedOnly) NovelReadingPace.load(ctx) else null
        val query = when {
            pace != null -> "?chapter_url=${Uri.encode(startUrl)}&time_budget=$timeBudgetMinutes" +
                "&cjk_cpm=${pace.cjkCpm}&wpm=${pace.wpm}"
            expected.isNotEmpty() -> "?chapter_url=${Uri.encode(expected)}"
            else -> ""
        }
        val r = gateway.httpText(ep.port, bookPath(bookKey, "/chapter/$idx") + query)
        val result = if (r.ok) readerChapter(r.body) else null
        val c = result?.content
        val seconds = if (pace != null && result != null && c != null) {
            val units = result.units ?: withContext(Dispatchers.Default) {
                NovelReadingTime.units(c.paragraphs, result.markers)
            }
            units.estimatedSeconds(pace)
        } else null
        if (generation != loadGeneration) return
        if (cachedOnly && (c?.url != startUrl || c.downloaded != true || seconds == null ||
            seconds !in 1L..(timeBudgetMinutes ?: 0) * 60L)) {
            error = when {
                r.code == 409 -> runCatching { JSONObject(r.body).optString("error") }.getOrNull()
                    ?.takeIf { it.isNotBlank() } ?: "这章的缓存或预计用时已变化，请重新选择"
                seconds != null && seconds > (timeBudgetMinutes ?: 0) * 60L -> "更新后的章节已超出所选时长"
                else -> "原章节的本地正文已不可用，请返回重新选择"
            }
        } else if (localCatalog && (c?.downloaded != true || c.url != expected)) {
            error = "该章本地正文已失效，请返回目录重新选章"
        } else if (c == null) {
            error = "加载失败：HTTP ${r.code}" + if (r.body.isNotBlank()) " · ${r.body.take(120)}" else ""
        } else {
            if (c.index != idx) cache.evictAll()
            activeLayoutId = layoutId
            page = NovelReaderPage(layoutId, result, restore); index = c.index; liveUrl = c.url
            posPct = restore
            if (c.downloaded) cache.put(c.index, result)
        }
        loading = false
    }

    fun openLegacyChapter(ordinal: Int) {
        scope.launch {
            // The selected row has no URL to check against a previously prefetched ordinal.
            cache.remove(ordinal)
            load(ordinal)
        }
    }

    fun prepareLanding(
        result: ReaderChapter, position: PublicationPosition, selection: HistorySelection?, text: NovelTextTarget? = null,
    ) {
        val fresh = result.content
        val resolved = position.copy(anchor = position.anchor.copy(index = fresh.index))
        val destination = fresh.jumpPoint(resolved)
        landing = ReaderLanding(NovelReaderPage(++nextLayoutId, result, position = resolved, text = text), destination, selection)
    }

    fun openExcerpt(fresh: ChapterContent, target: NovelTextTarget) {
        if (localCatalog && (!fresh.downloaded || localRows.none { it.url == fresh.url && it.url.isNotEmpty() })) {
            jumpError = "目标章节不在本地目录，请重新选择。"
            return
        }
        val anchor = PublicationAnchor(fresh.index, fresh.url, fresh.revision, target.paragraph)
        prepareLanding(ReaderChapter(fresh), PublicationPosition(anchor, target.character), null, target)
    }

    fun finishLanding(candidate: ReaderLanding, percent: Int?) {
        if (landing !== candidate) return
        if (percent == null) {
            landing = null
            jumpError = "章节排版已变化，无法定位到原阅读位置。"
            return
        }
        val current = page?.chapter?.content
        val canCaptureOrigin = !loading && error == null && current?.downloaded == true && current.url.isNotBlank()
        val origin = if (canCaptureOrigin) currentPoint() else lastReadable
        val selection = candidate.selection
        if (origin == null && (canCaptureOrigin || selection != null)) {
            landing = null
            jumpError = "无法记录当前阅读位置，请重新选择。"
            return
        }
        if (origin != null) {
            if (selection == null) history.record(origin, candidate.destination)
            else if (!history.move(selection.index, selection.expected, origin, candidate.destination)) {
                landing = null
                jumpError = "跳转记录已变化，请重新选择。"
                return
            }
        }
        val next = candidate.page
        val fresh = next.chapter.content
        loadGeneration++
        crawling = false
        cache.evictAll()
        cache.put(fresh.index, next.chapter)
        activeLayoutId = next.layoutId
        page = next
        posPct = percent
        liveUrl = fresh.url
        index = fresh.index
        visibleParagraph = -1
        loading = false
        error = null
        closeNavigation()
    }

    // Guard every explicit jump with its URL, including the first directory selection
    // and preview confirmation. A prefetch keyed by the old TOC index cannot verify it.
    LaunchedEffect(pendingJump, jumpAttempt) {
        val request = pendingJump ?: return@LaunchedEffect
        val generation = loadGeneration
        val r = gateway.httpText(ep.port, chapterPath(bookKey, request.index, request.url))
        val result = if (r.ok) readerChapter(r.body) else null
        if (pendingJump !== request || loadGeneration != generation) return@LaunchedEffect
        val fresh = result?.content
        val position = request.position ?: fresh?.let { request.bookmark?.position(it) }
        when {
            r.code == 409 || r.code == 404 -> jumpError = "原章节已移除或无法唯一定位，请重新选择。"
            result == null || fresh == null -> jumpError = "章节加载失败（HTTP ${r.code}）"
            fresh.url != request.url || fresh.index < 1 -> jumpError = "章节内容或位置已变化，请重新选择。"
            request.bookmark != null && position == null -> jumpError = "书签原文或版本已变化，请在书签列表核对。"
            !localCatalog && request.allowMissing && !fresh.downloaded -> {
                currentPoint()?.let { lastReadable = it }
                loadGeneration++
                cache.evictAll()
                crawling = false
                activeLayoutId = ++nextLayoutId
                page = NovelReaderPage(activeLayoutId, result)
                index = fresh.index
                liveUrl = fresh.url
                posPct = 0
                loading = false
                error = null
                crawlMsg = null
                closeNavigation()
            }
            !fresh.downloaded || fresh.revision.isBlank() ||
                position != null && !position.matchesText(fresh) ->
                jumpError = "章节内容或位置已变化，请重新选择。"
            else -> prepareLanding(result, position ?: PublicationPosition(
                PublicationAnchor(fresh.index, fresh.url, fresh.revision, -1)), request.selection)
        }
    }

    // Location resolution includes the verified text but may omit reading-time metadata.
    val displayed = page
    LaunchedEffect(displayed?.viewport) {
        if (displayed?.text == null || displayed.chapter.units != null) return@LaunchedEffect
        val generation = loadGeneration
        val fresh = displayed.chapter.content
        val r = gateway.httpText(ep.port, chapterPath(bookKey, fresh.index, fresh.url))
        val measured = if (r.ok) readerChapter(r.body) else null
        if (generation == loadGeneration && page === displayed && measured?.content == fresh) {
            cache.put(fresh.index, measured)
            page = displayed.copy(chapter = measured)
        }
    }

    /** 预取相邻章（只读缓存，不触发抓取）：切章秒开，失败静默不影响当前阅读 */
    suspend fun prefetch(idx: Int?) {
        if (idx == null || idx < 1 || cache[idx] != null) return
        val generation = loadGeneration
        val r = gateway.httpText(ep.port, bookPath(bookKey, "/chapter/$idx"))
        val result = if (r.ok) readerChapter(r.body) else null
        if (generation == loadGeneration && result?.content?.downloaded == true) cache.put(result.content.index, result)
    }

    /** 保存进度：服务端要求 idx>=1，pct 取章内百分比 */
    suspend fun saveProgress(idx: Int, pct: Int, name: String): Boolean {
        if (privateReading || translationEntry != null || publisherChapter != null) return false
        val current = page?.chapter?.content
        if (reminder != null && !reminderOpened || parallelEntry != null || showReferences || showNotes || draftUrl != null || showDailyPlan || loading || error != null || idx < 1 || current?.index != idx || !current.downloaded) return false
        val body = JSONObject().put("idx", idx).put("pct", pct.coerceIn(0, 100))
            .put("name", name.take(100)).put("chapter_url", current.url).toString()
        val r = gateway.httpPost(ep.port, bookPath(bookKey, "/progress"), body)
        return r.ok && !r.body.contains("\"ok\": false") && !r.body.contains("\"ok\":false")
    }

    val lifecycleOwner = androidx.lifecycle.compose.LocalLifecycleOwner.current
    val excerpt = LocalTopicPassage.current
    var excerptOpened by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(bookKey, startIndex, reminder, reminderAttempt) {
        if (excerpt != null && !excerptOpened) {
            excerptOpened = true
            openExcerpt(excerpt.chapter, excerpt.target)
            return@LaunchedEffect
        }
        if (reminder == null || reminderOpened) {
            load(index, posPct, liveUrl, reopening = true)
            return@LaunchedEffect
        }
        lifecycleOwner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            if (reminderOpened) return@repeatOnLifecycle
            reminderProblem = null
            val measured = CompletableDeferred<Int?>()
            reminderMeasured = measured
            try {
                val api = DailyScheduleApi(ReminderGateway(gateway), ep.port, bookPath(bookKey), reminder.day)
                var percent: Int? = null
                resolveReminder(api, reminder, {
                    DailyReminders.enabled(ctx, bookKey) && dailyPlanDay() == reminder.day
                }) { fresh, target ->
                    openExcerpt(fresh, target)
                    percent = checkNotNull(kotlinx.coroutines.withTimeoutOrNull(15_000) { measured.await() })
                }
                finishLanding(checkNotNull(landing), percent)
                reminderOpened = true
            } catch (e: CancellationException) {
                throw e
            } catch (_: ScheduleChanged) {
                reminderProblem = R.string.reminder_expired
            } catch (_: Exception) {
                reminderProblem = R.string.reminder_unavailable
            } finally {
                landing = null
                reminderMeasured = null
            }
        }
    }
    LaunchedEffect(page?.viewport) {
        val c = chapter ?: return@LaunchedEffect
        if (c.downloaded && c.index == index) {
            saveProgress(index, posPct, c.name)
            if (!cachedOnly && !localCatalog) prefetch(c.next)
        }
    }

    val localPosition = remember(localRows, liveUrl, index) {
        localRows.indexOfFirst { if (liveUrl.isNotEmpty()) it.url == liveUrl else it.index == index && it.url.isEmpty() }
    }
    val previousLocal = if (localPosition >= 0) localRows.getOrNull(localPosition - 1) else null
    val nextLocal = if (localPosition >= 0) localRows.getOrNull(localPosition + 1) else null
    val hasPreviousChapter = if (localCatalog) previousLocal != null else index > 1
    val hasNextChapter = if (localCatalog) nextLocal != null else chapter?.next != null || index < (chapter?.total ?: 0)
    fun stepChapter(direction: Int) {
        if (cachedOnly || loading || (if (direction > 0) !hasNextChapter else !hasPreviousChapter)) return
        val target = if (direction > 0) nextLocal else previousLocal
        scope.launch { load(target?.index ?: index + direction, expected = target?.url.orEmpty()) }
    }

    // 系统返回（手势/返回键）必须与顶栏「← 返回」一样**先保存再走**：小说侧此前只有顶栏按钮
    // 保存，而"滚动静止 1.2s"的防抖写在 ChapterBody 里 —— 连续滚动会不断取消那次写入，
    // 此时用手势退出就把最后读到的位置丢了（退出再进回到很早的位置）。
    // 漫画阅读器 2026-09-17 修过同一处（MangaScreens.kt），小说侧当时没对齐。
    var leaving by remember { mutableStateOf(false) }
    fun leaveReader() {
        if (leaving) return
        leaving = true
        closeNavigation()
        // 保存限时等待 1.5s：引擎线程被占满时无界等待会把退出冻住
        // （与漫画阅读器同一修复）；实时记录几乎总已落盘，不丢进度
        scope.launch {
            kotlinx.coroutines.withTimeoutOrNull(1500) {
                saveProgress(index, posPct, chapter?.name ?: "")
            }
            onBack()
        }
    }
    BackHandler(onBack = ::leaveReader)
    BackHandler(enabled = showToc || showPrefs) {
        closeNavigation()
    }
    // 切后台/锁屏也要保存：Android 可能在之后随时冻结进程，那时协程不会再跑
    DisposableEffect(lifecycleOwner) {
        val obs = androidx.lifecycle.LifecycleEventObserver { _, ev ->
            if (ev == androidx.lifecycle.Lifecycle.Event.ON_STOP) {
                scope.launch { saveProgress(index, posPct, page?.chapter?.content?.name.orEmpty()) }
            }
        }
        lifecycleOwner.lifecycle.addObserver(obs)
        onDispose { lifecycleOwner.lifecycle.removeObserver(obs) }
    }

    PublisherReaderScaffold(gateway, ep, bookKey, publisherChapter, { publisherChapter = null; publisherNarration = false },
        startNarration = publisherNarration,
        topBar = {
            Column {
                TopAppBar(
                    title = {
                        Text(
                            chapter?.let { han.label(it.name, aliases.value.active) } ?: if (openingReminder) "每日阅读提醒" else "第 $index 章",
                            modifier = Modifier.testTag("novel_reader_title"),
                            maxLines = 1, overflow = TextOverflow.Ellipsis,
                            fontSize = 16.sp,
                        )
                    },
                    navigationIcon = {
                        // 与系统返回手势同一语义：先保存进度再退出（限时 1.5s，不冻退出）
                        IconButton(onClick = ::leaveReader) {
                            Icon(
                                Icons.AutoMirrored.Filled.ArrowBack,
                                contentDescription = "返回",
                                tint = WnColors.ink,
                            )
                        }
                    },
                    actions = {
                        if (!cachedOnly && !loading) {
                            NovelJumpHistoryButton(onClick = { closeNavigation(); showHistory = true })
                            TextButton(onClick = { closeNavigation(); showLocations = true }) { Text("书签/查找") }
                            TextButton(onClick = { closeNavigation(); showToc = true }) { Text("目录") }
                        }
                        IconButton(enabled = !openingReminder, onClick = { closeNavigation(); showPrefs = true }) {
                            Icon(
                                Icons.Outlined.TextFields,
                                contentDescription = "阅读设置",
                                tint = WnColors.inkDim,
                            )
                        }
                    },
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = WnColors.surface,
                        titleContentColor = WnColors.ink,
                    ),
                )
                if (!showPrefs) NovelHanFailure(han)
                HorizontalDivider(color = WnColors.line)
            }
        },
        bottomBar = {
            if (!cachedOnly || !loading && error == null && chapter?.downloaded == true) Surface(color = WnColors.surface) {
                Column {
                    HorizontalDivider(color = WnColors.line)
                    val separateProgress = !cachedOnly && LocalConfiguration.current.screenWidthDp <
                        440 * LocalDensity.current.fontScale.coerceAtLeast(1f)
                    val progressControls: @Composable RowScope.() -> Unit = {
                        val progress = if (openingReminder) "" else "$index / ${chapter?.total ?: 0}" + if (posPct > 0) " · $posPct%" else ""
                        if (!privateReading && !cachedOnly && !loading && chapter?.downloaded == true) {
                            TextButton(onClick = {
                                page?.viewport?.parallel?.invoke()?.let {
                                    closeNavigation()
                                    parallelEntry = it.json().toString()
                                }
                            }, modifier = Modifier.testTag("parallel_entry")) { Text("对读") }
                        }
                        if (!cachedOnly && !loading && chapter?.downloaded == true) TimelineButton {
                            closeNavigation()
                            showTimeline = true
                        }
                        if (cachedOnly || history.cursor <= 0) {
                            Text(progress, style = MaterialTheme.typography.labelMedium, color = WnColors.inkDim,
                                textAlign = TextAlign.Center, modifier = Modifier.weight(1f))
                        } else {
                            TextButton(enabled = !loading, modifier = Modifier.weight(1f), contentPadding = PaddingValues(0.dp),
                                onClick = {
                                    val row = history.cursor - 1
                                    history.entries.getOrNull(row)?.let { visit(row, it) }
                                }) {
                                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                    Text(progress, style = MaterialTheme.typography.labelMedium, color = WnColors.inkDim)
                                    Text("返回原阅读位置")
                                }
                            }
                        }
                    }
                    if (separateProgress) Row(Modifier.fillMaxWidth().padding(horizontal = WnSpace.sm),
                        verticalAlignment = Alignment.CenterVertically, content = progressControls)
                    Row(Modifier.fillMaxWidth().padding(horizontal = WnSpace.sm, vertical = WnSpace.xs),
                        horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                        if (!cachedOnly) TextButton(onClick = { stepChapter(-1) }, enabled = !loading && hasPreviousChapter) {
                            Text("上一章")
                        }
                        SpeechButton(enabled = !loading && chapter?.downloaded == true) { closeNavigation(); showSpeech = true }
                        if (!separateProgress) progressControls()
                        if (!cachedOnly) TextButton(
                            onClick = { stepChapter(1) }, enabled = !loading && hasNextChapter,
                        ) { Text("下一章") }
                    }
                }
            }
        },
    ) { pad ->
        Box(Modifier.padding(pad).fillMaxSize().background(bg.bg)) {
            val c = chapter
            when {
                openingReminder -> Box(Modifier.fillMaxSize(), Alignment.Center) {
                    ReminderStatus(reminderProblem, { reminderAttempt++ }, onBack)
                }
                loading -> Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() }
                cachedOnly && (error != null || c?.downloaded != true) ->
                    Column(Modifier.fillMaxSize().padding(WnSpace.xl).testTag("short_chapter_unavailable"), Arrangement.Center) {
                        Text(error ?: "这章的本地缓存已不可用，请返回重新选择")
                        TextButton(onClick = onBack) { Text("返回筛选结果") }
                    }
                error != null -> Column(Modifier.fillMaxSize().padding(WnSpace.xl), Arrangement.Center) {
                    Text(error!!, color = MaterialTheme.colorScheme.error)
                    Spacer(Modifier.height(WnSpace.md))
                    Row(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                        Button(onClick = { scope.launch { load(retryIndex, retryPct, retryUrl) } }) { Text("重试") }
                        if (!localCatalog) OutlinedButton(onClick = { scope.launch { load(index + 1) } }) { Text("下一章") }
                    }
                }
                c == null || !c.downloaded -> NotDownloadedPanel(
                    index = index, crawling = crawling, message = crawlMsg, colors = bg,
                    // 服务端给出的原因（缓存丢失 vs 尚未下载）优先于通用文案
                    reason = c?.reason.orEmpty(),
                    onFetch = {
                        scope.launch {
                            val generation = loadGeneration
                            crawling = true; crawlMsg = null
                            // 与桌面端同一语义：POST 会真的去抓这一章（可能失败，不假装成功）
                            val r = gateway.httpPost(ep.port, bookPath(bookKey, "/chapter/$index"))
                            if (generation != loadGeneration) return@launch
                            val ok = r.ok && EngineData.recoveredContent(r.body) != null
                            crawling = false
                            if (ok) { cache.remove(index); load(index, posPct, liveUrl) }
                            else crawlMsg = "在线获取失败：HTTP ${r.code}" +
                                if (r.body.isNotBlank()) " · ${r.body.take(120)}" else ""
                        }
                    },
                    onRetry = { scope.launch { load(index, posPct, liveUrl) } },
                )
            }

            // Keep the old list and its measured viewport until the new list is positioned.
            // The candidate keeps its Compose key on promotion, including its exact scroll.
            val current = page
            val candidate = landing
            val pages = listOfNotNull(current?.takeIf { !loading && error == null && it.chapter.content.downloaded },
                candidate?.page)
            for (item in pages) key(item.layoutId) {
                val preparing = item === candidate?.page
                val veil = if (preparing) Modifier.alpha(0f).clearAndSetSemantics {} else Modifier
                Box(veil.fillMaxSize()) {
                    ChapterBody(
                        bookKey = bookKey, c = item.chapter.content, prefs = prefs, colors = bg, guide = guide.value, han = han,
                        rules = aliases.value.active, restorePct = item.restorePct, targetText = item.text, viewport = item.viewport,
                        position = item.position, allowNext = !cachedOnly && (!localCatalog || hasNextChapter),
                        reported = item.chapter.units, markers = item.chapter.markers,
                        recap = RecapPage(bookKey, item.chapter.content, gateway, ep.port),
                        annotationApi = annotationApi, noteVersion = noteVersion,
                        speech = if (!showSpeech || preparing) null else SpeechNavigation(
                            narration = { closeNavigation(); publisherNarration = true; publisherChapter = item.chapter.content.url },
                            segments = { ch ->
                                val query = "chapter_url=${Uri.encode(ch.url)}&revision=${Uri.encode(ch.revision)}"
                                gateway.httpText(ep.port, bookPath(bookKey, "/speech-segments?$query")).parsed()
                            },
                            read = { _, row ->
                                val reply = gateway.httpText(ep.port, chapterPath(bookKey, row.index, row.url))
                                if (!reply.ok) null else EngineData.chapter(reply.body)?.takeIf { it.downloaded }?.let {
                                    SpeechSource(it, it.paragraphs, it.imageMarkers)
                                }
                            }, jump = if (cachedOnly) null else { fresh, paragraph ->
                                val anchor = PublicationAnchor(fresh.index, fresh.url, fresh.revision, paragraph)
                                requestJump(ReaderJumpRequest(fresh.index, fresh.url, PublicationPosition(anchor)))
                            }, close = { showSpeech = false }),
                        onDisplayMode = { item.displayedHanMode = it },
                        dictionaryEndpoint = ep, onReference = if (cachedOnly || preparing || item.chapter.content.url.isBlank() ||
                            item.chapter.content.revision.isBlank()) null else { paragraph, character, selection ->
                            item.chapter.content.referenceSource(paragraph, character)?.copy(selection = selection)?.let(::openReferences)
                        },
                        onControllerMenu = { closeNavigation(); if (cachedOnly) showPrefs = true else showToc = true },
                        onControllerChapter = ::stepChapter,
                        onControllerBack = {
                            val row = history.cursor - 1
                            val point = history.entries.getOrNull(row)
                            if (!cachedOnly && point != null) visit(row, point) else leaveReader()
                        },
                        readingVisible = translationEntry == null && audioPairUrl == null && parallelEntry == null && publisherChapter == null && !showTimeline && landing == null && !preparing && !showSpeech && !showReferences && !showNotes && draftUrl == null && !showDailyPlan && !showToc && !showPrefs && !showLocations && !showHistory &&
                            preview == null && pendingJump == null && jumpError == null,
                        onPositioned = { percent ->
                            if (candidate != null && landing === candidate && candidate.page === item) {
                                val measured = reminderMeasured
                                if (measured != null) measured.complete(percent) else finishLanding(candidate, percent)
                            }
                        },
                        onVisible = { if (page?.viewport === item.viewport) visibleParagraph = it },
                        onPos = { if (page?.viewport === item.viewport) posPct = it },
                        onDebouncedSave = { pct -> page?.viewport === item.viewport &&
                            saveProgress(item.chapter.content.index, pct, item.chapter.content.name) },
                        onNext = {
                            if (localCatalog) stepChapter(1)
                            else item.chapter.content.next?.let { n -> scope.launch { load(n) } }
                        },
                    )
                }
            }

            if (showToc) {
                TocOverlay(
                    gateway = gateway, ep = ep, bookKey = bookKey,
                    localCatalog = localCatalog, onRows = { localRows = it },
                    current = index, han = han, rules = aliases.value.active, onClose = { closeNavigation() },
                    onPick = { item ->
                        if (item.url.isBlank()) openLegacyChapter(item.index)
                        else requestJump(ReaderJumpRequest(item.index, item.url, allowMissing = !item.downloaded))
                    },
                    onPreview = { item -> showToc = false; preview = item.index to item.url },
                    onDailyPlan = { closeNavigation(); showDailyPlan = true },
                    onTranslation = c?.takeIf { it.downloaded && it.url.isNotBlank() && it.revision.isNotBlank() }?.let { source ->
                        {
                            val paragraph = page?.viewport?.parallel?.invoke()?.paragraph ?: visibleParagraph
                            closeNavigation()
                            translationEntry = translationFragment(bookKey, source, paragraph, privateReading)
                        }
                    },
                    onAudioPair = c?.takeIf { it.downloaded && it.url.isNotBlank() && !privateReading }?.let { currentChapter ->
                        { closeNavigation(); audioPairUrl = currentChapter.url }
                    },
                    onPublisherLayout = c?.url?.takeIf { it.isNotBlank() }?.let { url ->
                        { closeNavigation(); publisherChapter = url }
                    },
                    onPublicationPick = { target ->
                        if (currentPoint() == null) jumpError = "请先打开可读章节，再使用原书导航。"
                        else requestJump(ReaderJumpRequest(target.index, target.url, PublicationPosition(target)))
                    },
                )
            }
            translationEntry?.let { fragment ->
                NovelTranslation(gateway, ep, fragment) { translationEntry = null }
            }
            audioPairUrl?.let { NovelAudioPair(gateway, ep, bookKey, it, c?.revision.orEmpty()) { audioPairUrl = null } }
            parallelEntry?.let { encoded ->
                ParallelReadingDialog(ep, bookKey, remember(encoded) { ParallelCursor.parse(JSONObject(encoded)) }, prefs) {
                    parallelEntry = null
                }
            }
            if (showTimeline && c != null && !loading) {
                ReadingTimelineDialog(c.url, visibleParagraph + 1, load = {
                    engineNovelTimeline(gateway, ep.port, bookKey, c, localCatalog)
                }, close = ::closeNavigation) { stop ->
                    showTimeline = false
                    requestJump(ReaderJumpRequest(stop.chapter.ordinal, stop.chapter.id, bookmark = stop.mark?.excerpt))
                }
            }
            if (showLocations && !loading) key(navigationSession) {
                val session = navigationSession
                val point = currentPoint()?.position
                val character = point?.takeIf { it.anchor.paragraph == visibleParagraph }?.character ?: 0
                val visibleSource = c?.referenceSource(visibleParagraph, character)
                val generation = loadGeneration
                val mode = when {
                    han.request.failed -> NovelHanMode.Original
                    current?.chapter?.content?.downloaded == true -> current.displayedHanMode
                    han.request.convert != null -> han.request.mode
                    else -> NovelHanMode.Original
                }
                NovelLocationsDialog(gateway, ep, bookKey, visibleSource?.anchor(), mode, aliases.value,
                    onNotes = { closeNavigation(); showNotes = true }, onReferences = {
                    openReferences(visibleSource)
                }, onRead = { fresh, target ->
                    if (showLocations && session == navigationSession && generation == loadGeneration) {
                        openExcerpt(fresh, target)
                    }
                }, onClose = { closeNavigation() })
            }
            if (showNotes && !loading) {
                BookNotesDialog(annotationApi, c?.url, landing != null, onChanged = { noteVersion++ },
                    onRead = ::openExcerpt, onTopics = onTopics, onMindMap = onMindMap, onClose = { noteVersion++; closeNavigation() })
            }
            if (draftUrl != null && !loading) {
                if (c != null && c.url == draftUrl && c.revision == draftRevision) {
                    AnnotationEditor(annotationApi, c, draftStart, null,
                        onSaved = { noteVersion++; closeNavigation() },
                        onReview = { closeNavigation(); showNotes = true }, onClose = ::closeNavigation)
                } else {
                    AlertDialog(onDismissRequest = ::closeNavigation, text = { Text("正文已变化，请重新选择划线原文。") },
                        confirmButton = { TextButton(onClick = ::closeNavigation) { Text("关闭") } })
                }
            }
            if (showDailyPlan && !loading) key(navigationSession) {
                val session = navigationSession
                val generation = loadGeneration
                NovelDailyPlanDialog(gateway, ep, bookKey, landing != null, onDayChange = ::cancelJump,
                    onRead = { fresh, target ->
                        if (showDailyPlan && session == navigationSession && generation == loadGeneration) {
                            openExcerpt(fresh, target.copy(followReflow = true))
                        }
                    }, onClose = ::closeNavigation)
            }
            if (showReferences) key(navigationSession) {
                val session = navigationSession
                val generation = loadGeneration
                NovelParagraphReferenceDialog(gateway, ep, bookKey, referenceSource, landing != null,
                    onAnnotate = { source ->
                        if (c != null && c.url == source.url && c.revision == source.revision) {
                            val at = AnnotationText(c).absolute(NoteEdge(source.paragraph, source.start))
                            if (at != null) {
                                closeNavigation()
                                draftStart = at
                                draftRevision = c.revision
                                draftUrl = c.url
                            }
                        }
                    }, onRead = { fresh, target ->
                    if (showReferences && session == navigationSession && generation == loadGeneration) {
                        openExcerpt(fresh, target)
                    }
                }, onClose = ::closeNavigation)
            }
            preview?.takeUnless { loading }?.let { (ordinal, url) ->
                ChapterPreviewDialog(
                    gateway, ep, bookKey, ordinal, url, prefs, bg, han, aliases.value.active, onClose = { closeNavigation() },
                    onRead = { selected ->
                        if (url.isBlank()) openLegacyChapter(ordinal)
                        else {
                            val anchor = PublicationAnchor(selected.index, selected.url, selected.revision, -1)
                            requestJump(ReaderJumpRequest(selected.index, selected.url, PublicationPosition(anchor)))
                        }
                    },
                )
            }
            if (showHistory) {
                NovelJumpHistoryDialog(history, ::visit, onDismiss = { closeNavigation() },
                    busy = pendingJump != null && jumpError == null, error = jumpError)
            } else if (pendingJump != null || jumpError != null) {
                PublicationJumpDialog(jumpError, canRetry = pendingJump != null,
                    onRetry = { jumpError = null; jumpAttempt++ }, onDismiss = ::cancelJump)
            }
            if (showPrefs) {
                PrefsOverlay(
                    guide = guide, han = han, aliases = aliases,
                    prefs = prefs,
                    onChange = { p -> prefs = p; ReaderPrefs.save(ctx, p) },
                    onClose = { showPrefs = false },
                )
            }
        }
    }
    // Keep conditional page reporting after the remembered reader state. Loading the first
    // chapter must retain the local catalogue that supplies the previous and next buttons.
    if (!loading && chapter?.downloaded == true) ReportNovelPage(bookKey, chapter.index, chapter.url, posPct, chapter.name)
}

@Composable
private fun ChapterPreviewDialog(
    gateway: EngineGateway, ep: EngineEndpoint, bookKey: String, index: Int, url: String,
    prefs: ReaderPrefs, colors: ReaderColors, han: NovelHanSettings, rules: List<NovelAlias>,
    onClose: () -> Unit, onRead: (ChapterContent) -> Unit,
) {
    var current by remember(index, url) { mutableStateOf<ChapterContent?>(null) }
    var error by remember(index, url) { mutableStateOf<String?>(null) }
    LaunchedEffect(bookKey, index, url) {
        val path = if (url.isBlank()) bookPath(bookKey, "/chapter/$index") else chapterPath(bookKey, index, url)
        val r = gateway.httpText(ep.port, path)
        val result = if (r.ok) readerChapter(r.body)?.content else null
        val matches = result != null && if (url.isBlank()) result.index == index && result.url.isBlank()
            else result.index > 0 && result.url == url
        if (!matches) error = "读取失败，可返回目录重试"
        else current = result
    }
    val content = current
    AlertDialog(
        onDismissRequest = onClose,
        containerColor = colors.bg,
        title = { Text(content?.let { han.label(it.name, rules) } ?: "临时翻阅", color = colors.fg) },
        text = {
            when {
                content?.downloaded == true -> {
                    val paragraphs = remember(content) { content.paragraphs }
                    val shown = rememberHanParagraphs(paragraphs, content.images.keys, han, rules).paragraphs
                    LazyColumn(Modifier.heightIn(max = 460.dp),
                        contentPadding = PaddingValues(horizontal = prefs.marginDp.dp),
                        verticalArrangement = Arrangement.spacedBy(prefs.paragraphGap)) {
                        itemsIndexed(paragraphs) { index, text ->
                            val picture = content.images[text]
                            if (picture != null) NovelIllustrationView(bookKey, picture, han, rules)
                            else Text(shown[index].text, color = colors.fg, style = prefs.novelTextStyle(),
                                modifier = Modifier.fillMaxWidth())
                        }
                    }
                }
                content != null -> Text(content.reason.ifBlank { "本章尚未下载" }, color = colors.dim)
                error != null -> Text(error!!, color = colors.dim)
                else -> CircularProgressIndicator()
            }
        },
        dismissButton = { TextButton(onClick = onClose) { Text("回到原处", color = colors.fg) } },
        confirmButton = {
            Button(onClick = { content?.let(onRead) }, enabled = content?.downloaded == true) {
                Text("从这章开始读")
            }
        },
    )
}

/** 正文：按段落渲染，滚动静止 1.2s 后保存一次进度（防抖，避免每滚一屏都写盘） */
@Composable
private fun ChapterBody(
    bookKey: String,
    c: ChapterContent,
    prefs: ReaderPrefs,
    colors: ReaderColors,
    guide: NovelGuidePrefs, han: NovelHanSettings, rules: List<NovelAlias>,
    restorePct: Int,
    targetText: NovelTextTarget?, onPositioned: (Int?) -> Unit, onVisible: (Int) -> Unit,
    viewport: PublicationViewport, position: PublicationPosition?, allowNext: Boolean, readingVisible: Boolean,
    reported: NovelReadingUnits?, markers: Set<String>,
    onControllerChapter: (Int) -> Unit, onControllerMenu: () -> Unit, onControllerBack: () -> Unit,
    recap: RecapPage, annotationApi: AnnotationApi, noteVersion: Int, speech: SpeechNavigation?,
    onDisplayMode: (NovelHanMode) -> Unit, dictionaryEndpoint: EngineEndpoint, onReference: ((Int, Int, DictionarySelection) -> Unit)?,
    onPos: (Int) -> Unit,
    onDebouncedSave: suspend (Int) -> Boolean,
    onNext: () -> Unit,
) {
    val selectReference by rememberUpdatedState(onReference)
    val reportPosition = rememberSpokenPosition(bookKey, c)
    var lookupSelection by rememberSaveable(c.url, c.index) { mutableStateOf<DictionarySelection?>(null) }
    lookupSelection?.let { ReaderDictionaryDialog(it,dictionaryEndpoint) { lookupSelection = null } }
    val paras = remember(c) { c.paragraphs }
    key(bookKey, c.url, c.revision, c.index) {
        val highlights by produceState(emptyMap<Int, List<AnnotationSpan>>(), annotationApi, c, noteVersion) {
            value = try {
                if (c.url.isBlank() || c.revision.isBlank()) emptyMap() else annotationApi.highlights(c)
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { emptyMap() } // The notes dialog offers an explicit retry.
        }
        // LazyColumn item 0 is the title; items 1..size are body paragraphs.
        val units = restorePct.coerceIn(0, 100).toLong() * paras.size
        val target = position?.anchor?.paragraph?.plus(1)
            ?: if (restorePct > 0) 1 + (units / 100).toInt() else 0
        val listState = rememberPageList(bookKey, c, 1, target, canRestore = position == null, visible = readingVisible)
        val layouts = remember { mutableStateMapOf<Int, TextLayoutResult>() }
        var positioned by remember { mutableStateOf(position == null) }
        val display by rememberUpdatedState(rememberHanParagraphs(paras, c.images.keys, han, rules,
            list = listState.takeIf { positioned }, layouts = layouts, firstParagraph = 1))
        if (speech != null) NovelSpeechPanel(bookKey, c, paras, display, markers, listState, layouts, 1, speech, han, rules)
        val title by rememberUpdatedState(rememberHanParagraphs(remember(c.name) { listOf(c.name) },
            emptySet(), han, rules, list = listState.takeIf { positioned }, layouts = layouts))
        SideEffect { onDisplayMode(display.mode) }
        DisposableEffect(c, viewport) {
            viewport.capture = capture@{
                val item = listState.firstVisibleItemIndex
                val anchor = PublicationAnchor(c.index, c.url, c.revision, item - 1)
                if (item !in 0..paras.size || c.url.isBlank() || c.revision.isBlank() ||
                    listState.layoutInfo.visibleItemsInfo.none { it.index == item }) return@capture null
                val offset = listState.firstVisibleItemScrollOffset
                val layout = layouts[item]
                when {
                    offset == 0 || paras.getOrNull(item - 1) in c.images ->
                        PublicationPosition(anchor, offsetPx = offset)
                    layout == null -> null
                    else -> {
                        val line = layout.getLineForVerticalPosition(offset.toFloat())
                        val paragraph = if (item == 0) title.paragraphs.single() else display.paragraphs[item - 1]
                        if (layout.layoutInput.text.text != paragraph.text) return@capture null
                        val character = paragraph.sourceOffset(layout.getLineStart(line))
                        PublicationPosition(anchor, character, offset - layout.getLineTop(line).roundToInt())
                    }
                }
            }
            viewport.parallel = { listState.parallelCursor(c) }
            onDispose { viewport.capture = null; viewport.parallel = null }
        }

        fun progressPercent(): Int? {
            val first = listState.firstVisibleItemIndex
            val size = listState.layoutInfo.visibleItemsInfo.firstOrNull { it.index == first }?.size
            return when {
                size == null -> null
                !listState.canScrollForward -> 100
                first == 0 || paras.isEmpty() -> 0
                else -> {
                    val offset = listState.firstVisibleItemScrollOffset.toDouble() / size.coerceAtLeast(1)
                    ((first - 1 + offset) * 100 / paras.size).roundToInt().coerceIn(0, 99)
                }
            }
        }

        var extraEndPadding by remember { mutableIntStateOf(0) }
        val density = LocalDensity.current
        suspend fun alignTarget(offset: Int) {
            listState.alignPublicationItem(target, offset) { extraEndPadding += it }
        }
        LaunchedEffect(position) {
            if (position == null) return@LaunchedEffect
            snapshotFlow { if (target == 0) title.ready else display.ready }.first { it }
            listState.scrollToItem(target)
            val targetItem = snapshotFlow { listState.layoutInfo.visibleItemsInfo.firstOrNull { it.index == target } }
                .filterNotNull().first()
            val offset = when {
                position.character == 0 && position.offsetPx == 0 -> 0
                paras.getOrNull(target - 1) in c.images -> position.offsetPx
                else -> {
                    val layout = snapshotFlow {
                        val expected = if (target == 0) title.paragraphs.single().text else display.paragraphs[target - 1].text
                        layouts[target]?.takeIf { it.layoutInput.text.text == expected }
                    }.filterNotNull().first()
                    position.scrollOffset(layout, if (target == 0) title.paragraphs.single() else display.paragraphs[target - 1])
                }
            }.coerceIn(0, (targetItem.size - 1).coerceAtLeast(0))
            alignTarget(offset)
            positioned = listState.firstVisibleItemIndex == target && listState.firstVisibleItemScrollOffset == offset
            onPositioned(if (positioned) progressPercent() else null)
            if (positioned && targetText?.followReflow == true) {
                // Rewrap the source character only while the reader is still at the jump.
                // An ordinary scroll away from that line takes precedence over resizing.
                var placedOffset = offset
                snapshotFlow { layouts[target] }.filterNotNull().collect { measured ->
                    if (listState.isScrollInProgress || listState.firstVisibleItemIndex != target ||
                        listState.firstVisibleItemScrollOffset != placedOffset) return@collect
                    val paragraph = display.paragraphs[target - 1]
                    if (!display.ready || measured.layoutInput.text.text != paragraph.text) return@collect
                    val newOffset = position.scrollOffset(measured, paragraph)
                    if (newOffset != placedOffset) {
                        alignTarget(newOffset)
                        placedOffset = newOffset
                    }
                }
            }
        }

        LaunchedEffect(c, positioned) {
            if (!positioned) return@LaunchedEffect
            snapshotFlow {
                listState.layoutInfo.visibleItemsInfo.firstOrNull {
                    it.index in 1..paras.size && paras[it.index - 1] !in c.images
                }?.index?.minus(1) ?: -1
            }.collectLatest { onVisible(it) }
        }

        LaunchedEffect(c.index, paras.size, positioned) {
            if (!positioned) return@LaunchedEffect
            // Wait for measurement before publishing progress. A single long paragraph
            // can span many screens, so restore its pixel offset as well as its index.
            val visible = snapshotFlow { listState.layoutInfo.visibleItemsInfo }
                .first { it.isNotEmpty() }
            val fraction = units % 100
            val item = visible.firstOrNull { it.index == target }
            if (position == null && fraction > 0 && item != null && listState.firstVisibleItemIndex == target &&
                listState.firstVisibleItemScrollOffset == 0) {
                listState.scrollToItem(target, (fraction * item.size / 100).toInt())
            }
            snapshotFlow { progressPercent() }.filterNotNull().collectLatest { pct ->
                onPos(pct)
                delay(1200)          // 停下 1.2s 再写，避免滚动过程中连续请求
                onDebouncedSave(pct)
            }
        }

        val shownImages = remember(c) { mutableStateMapOf<Int, Boolean>() }
        NovelTimedGuidedViewport(guide, c.name, paras, c.images.keys, listState, layouts, firstParagraphItem = 1, display = display,
            visible = readingVisible && lookupSelection == null, ink = colors.fg, shownImages = shownImages, positioned = position != null || targetText != null,
            recap = recap.takeIf { positioned }, restoredEnd = restorePct == 100, reported = reported, countMarkers = markers) { selection ->
            LazyColumn(
                state = listState,
                modifier = Modifier.fillMaxSize().testTag("novel_chapter_body")
                    .scrollingReaderController(listState, readingVisible && lookupSelection == null && positioned,
                        onControllerChapter, onControllerMenu, onControllerBack),
                contentPadding = PaddingValues(start = prefs.marginDp.dp, end = prefs.marginDp.dp, top = 16.dp,
                    bottom = 16.dp + with(density) { extraEndPadding.toDp() }),
            ) {
                item {
                    Text(
                        title.paragraphs.single().text,
                        onTextLayout = { layouts[0] = it },
                        color = colors.fg,
                        fontSize = (prefs.fontSizeSp + 4).sp,
                        fontWeight = FontWeight.Bold,
                        lineHeight = ((prefs.fontSizeSp + 4) * prefs.lineHeightMul).sp,
                        modifier = Modifier.padding(bottom = 12.dp),
                    )
                }
                itemsIndexed(paras) { n, p ->
                    DisposableEffect(n) { onDispose { layouts.remove(n + 1) } }
                    val picture = c.images[p]
                    val hit = targetText?.takeIf { it.paragraph == n }
                    val paragraph = display.paragraphs[n]
                    if (picture != null) NovelIllustrationView(bookKey, picture, han, rules) {
                        MarkDecodedPage(n + 1, shownImages)
                    } else Text(
                        buildAnnotatedString {
                            append(paragraph.text)
                            for (mark in highlights[n].orEmpty()) {
                                addStyle(SpanStyle(background = mark.color.ink, color = Color.Black),
                                    paragraph.displayOffset(mark.start), paragraph.displayOffset(mark.end, end = true))
                            }
                            if (hit != null && hit.quote.isNotEmpty()) {
                                val start = paragraph.displayOffset(hit.character)
                                val end = paragraph.displayOffset(hit.character + hit.quote.length, end = true)
                                addStyle(SpanStyle(background = Color(0xFFFFDC77), color = Color.Black), start, end)
                            }
                        },
                        onTextLayout = { layouts[n + 1] = it },
                        color = selection.textColor(n + 1, colors.fg, colors.bg),
                        style = prefs.novelTextStyle(),
                        modifier = Modifier.fillMaxWidth().padding(bottom = prefs.paragraphGap)
                            .novelGuideMark(n + 1, selection, colors.fg)
                            .dictionarySelection(paragraph.text, { layouts[n + 1] }, { lookupSelection = it.withSource(bookKey, c, n, paragraph) },
                                if (onReference == null) null else { glyph, word ->
                                    selectReference?.invoke(n, paragraph.sourceOffset(glyph), word.withSource(bookKey, c, n, paragraph))
                                }, reportPosition = { reportPosition(n) }),
                    )
                }
                item {
                    Spacer(Modifier.height(24.dp))
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Center) {
                        if (allowNext) OutlinedButton(onClick = onNext, enabled = c.next != null) { Text("下一章") }
                    }
                    Spacer(Modifier.height(8.dp))
                    Text(
                        "全 ${c.total} 章",
                        color = colors.dim,
                        style = MaterialTheme.typography.labelSmall,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.fillMaxWidth(),
                    )
                    Spacer(Modifier.height(24.dp))
                }
            }
        }
    }
}

/** 未下载/内容缺失：明确说明 + 手动在线获取（真实抓取，可能失败） */
@Composable
private fun NotDownloadedPanel(
    index: Int,
    crawling: Boolean,
    message: String?,
    colors: ReaderColors,
    onFetch: () -> Unit,
    onRetry: () -> Unit,
    reason: String = "",
) {
    Column(Modifier.fillMaxSize().padding(24.dp), Arrangement.Center, Alignment.CenterHorizontally) {
        Text("第 $index 章尚未下载", color = colors.fg, style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(8.dp))
        Text(
            "本机没有这一章的正文缓存。可以在线获取一次（需要联网，抓取失败会照实报错），" +
                "或回到书架让下载任务补齐后再读。",
            color = colors.dim,
            style = MaterialTheme.typography.bodySmall,
            textAlign = TextAlign.Center,
        )
        if (reason.isNotBlank()) {
            Spacer(Modifier.height(8.dp))
            Text(reason, color = colors.dim, style = MaterialTheme.typography.bodySmall,
                 textAlign = TextAlign.Center, modifier = Modifier.testTag("reader_missing_reason"))
        }
        Spacer(Modifier.height(16.dp))
        if (crawling) {
            CircularProgressIndicator()
            Spacer(Modifier.height(8.dp))
            Text("正在抓取本章…", color = colors.dim, style = MaterialTheme.typography.bodySmall)
        } else {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Button(onClick = onFetch) { Text("在线获取本章") }
                OutlinedButton(onClick = onRetry) { Text("重新检查") }
            }
        }
        if (message != null) {
            Spacer(Modifier.height(12.dp))
            Text(message, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall,
                 textAlign = TextAlign.Center)
        }
    }
}

/** 目录：全屏覆盖，标注已读/已下载/失败，点击切章；外壳与全局暖墨一致（bg + surface 头栏） */
@Composable
private fun TocOverlay(
    gateway: EngineGateway,
    ep: EngineEndpoint,
    bookKey: String,
    localCatalog: Boolean, onRows: (List<ChapterItem>) -> Unit,
    current: Int, han: NovelHanSettings, rules: List<NovelAlias>,
    onClose: () -> Unit,
    onPick: (ChapterItem) -> Unit,
    onPreview: (ChapterItem) -> Unit,
    onPublicationPick: (PublicationAnchor) -> Unit,
    onDailyPlan: () -> Unit,
    onTranslation: (() -> Unit)?,
    onAudioPair: (() -> Unit)?,
    onPublisherLayout: (() -> Unit)?,
) {
    var preview by rememberSaveable { mutableStateOf(false) }
    var chapters by remember { mutableStateOf<List<ChapterItem>>(emptyList()) }
    var loaded by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var mode by rememberSaveable { mutableStateOf("chapters") }
    var attempt by remember { mutableIntStateOf(0) }
    var publication by remember { mutableStateOf<PublicationNavigation?>(null) }
    var publicationError by remember { mutableStateOf(false) }
    var importedEpub by remember(bookKey, ep) { mutableStateOf(false) }
    LaunchedEffect(bookKey, ep, attempt) {
        error = null
        importedEpub = false
        val r = gateway.httpText(ep.port, bookPath(bookKey))
        val d = if (r.ok) EngineData.bookDetail(r.body) else null
        loaded = true
        importedEpub = d?.localImport == true && d.originalFormat == "epub"
        if (d == null) error = "目录加载失败：HTTP ${r.code}" else {
            chapters = if (localCatalog) d.chapters.localNovelRows() else d.chapters
            onRows(chapters)
        }
    }
    LaunchedEffect(bookKey, attempt, ep) {
        publicationError = false
        val r = gateway.httpText(ep.port, bookPath(bookKey, "/publication-navigation"))
        publication = if (r.ok) PublicationNavigation.parse(r.body) else null
        publicationError = publication == null
    }
    val available = remember(publication, chapters) { publication?.availableIn(chapters) }
    val pages = available?.pages.orEmpty()
    val landmarks = available?.landmarks.orEmpty()
    val showPages = mode == "pages" && pages.isNotEmpty()
    val showLandmarks = mode == "landmarks" && landmarks.isNotEmpty()
    Surface(Modifier.fillMaxSize().readerPanelFocus(), color = WnColors.bg) {
        Column(Modifier.fillMaxSize()) {
            Surface(color = WnColors.surface) {
                Row(Modifier.fillMaxWidth().padding(WnSpace.sm),
                    verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = onClose, modifier = Modifier.readerInitialFocus()) { Text("关闭") }
                    Text("目录（${chapters.size} 章）", color = WnColors.ink,
                         style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                    if (importedEpub) TextButton(onClick = onDailyPlan, modifier = Modifier.testTag("daily_plan_entry")) {
                        Text("每日分段阅读计划")
                    }
                }
            }
            if (onTranslation != null) TextButton(onClick = onTranslation, modifier = Modifier.testTag("translation_entry")) {
                Text("原译对照")
            }
            if (onAudioPair != null) TextButton(onClick = onAudioPair, modifier = Modifier.testTag("audio_pair_entry")) { Text("配对本地音轨") }
            if (importedEpub && onPublisherLayout != null) TextButton(onClick = onPublisherLayout,
                modifier = Modifier.padding(horizontal = WnSpace.sm).testTag("publisher_layout_entry")) { Text("出版排版与脚注") }
            if (pages.isNotEmpty() || landmarks.isNotEmpty()) {
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(horizontal = WnSpace.sm)) {
                    FilterChip(selected = !showPages && !showLandmarks, onClick = { mode = "chapters" },
                        label = { Text("章节") })
                    if (pages.isNotEmpty()) FilterChip(selected = showPages, onClick = { mode = "pages" },
                        label = { Text("纸书页码") })
                    if (landmarks.isNotEmpty()) FilterChip(selected = showLandmarks, onClick = { mode = "landmarks" },
                        label = { Text("书内导航") })
                }
            }
            if (error != null || publicationError) {
                TextButton(onClick = { attempt++ }) { Text("重新加载目录导航") }
            }
            if (showPages || showLandmarks) {
                key(mode) { PublicationRows(if (showPages) pages else landmarks, showPages, han, rules, onPublicationPick) }
                return@Column
            }
            FilterChip(selected = preview, onClick = { preview = !preview },
                label = { Text("临时翻阅已下载章节") }, modifier = Modifier.padding(horizontal = WnSpace.lg))
            HorizontalDivider(color = WnColors.line)
            when {
                error != null -> Box(Modifier.fillMaxSize(), Alignment.Center) {
                    Text(error!!, color = MaterialTheme.colorScheme.error)
                }
                loaded && chapters.isEmpty() -> Text("目录中没有可读章节", Modifier.padding(WnSpace.lg))
                chapters.isEmpty() -> Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() }
                else -> LazyColumn(Modifier.fillMaxSize().testTag("toc_list")) {
                    items(chapters, key = { it.index }) { c ->
                        Row(
                            Modifier.fillMaxWidth().clickable(enabled = !preview || c.downloaded) {
                                if (preview) onPreview(c) else onPick(c)
                            }
                                .padding(horizontal = WnSpace.lg, vertical = WnSpace.md),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                han.label(c.label, rules),
                                color = if (c.index == current) WnColors.accent else WnColors.ink,
                                style = MaterialTheme.typography.bodyMedium,
                                maxLines = 1, overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f),
                            )
                            if (c.failed) Text("失败", color = WnColors.danger,
                                style = MaterialTheme.typography.labelSmall)
                            else if (c.downloaded) Text("已下载", color = WnColors.inkDim,
                                style = MaterialTheme.typography.labelSmall)
                        }
                        HorizontalDivider(color = WnColors.line)
                    }
                }
            }
        }
    }
}

/** 阅读设置：字号、行距、主题；立即生效并落盘；外壳与全局暖墨一致，Slider 走 accent */
@Composable
private fun PrefsOverlay(
    guide: NovelGuideSettings, han: NovelHanSettings, aliases: NovelAliasSettings,
    prefs: ReaderPrefs,
    onChange: (ReaderPrefs) -> Unit,
    onClose: () -> Unit,
) {
    Surface(Modifier.fillMaxSize().readerPanelFocus(), color = WnColors.bg) {
        Column(Modifier.fillMaxSize()) {
            Surface(color = WnColors.surface) {
                Row(Modifier.fillMaxWidth().padding(WnSpace.sm),
                    verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = onClose, modifier = Modifier.readerInitialFocus()) { Text("关闭") }
                    Text("阅读设置", color = WnColors.ink, style = MaterialTheme.typography.titleMedium)
                    ReaderPagesEntry(onClose)
                }
            }
            HorizontalDivider(color = WnColors.line)
            Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(WnSpace.lg)) {
                Text("字号 ${prefs.fontSizeSp}", color = WnColors.ink,
                     style = MaterialTheme.typography.bodyMedium)
                Slider(
                    modifier = Modifier.testTag("novel_font_size"),
                    value = prefs.fontSizeSp.toFloat(),
                    onValueChange = { onChange(prefs.copy(fontSizeSp = it.toInt())) },
                    valueRange = ReaderPrefs.MIN_FONT.toFloat()..ReaderPrefs.MAX_FONT.toFloat(),
                    steps = ReaderPrefs.MAX_FONT - ReaderPrefs.MIN_FONT - 1,
                )
                Spacer(Modifier.height(WnSpace.sm))
                Text("行距 " + String.format(java.util.Locale.US, "%.1f", prefs.lineHeightMul),
                     color = WnColors.ink, style = MaterialTheme.typography.bodyMedium)
                Slider(
                    value = prefs.lineHeightMul,
                    onValueChange = { onChange(prefs.copy(lineHeightMul = (it * 10).toInt() / 10f)) },
                    valueRange = ReaderPrefs.MIN_LINE..ReaderPrefs.MAX_LINE,
                )
                Spacer(Modifier.height(WnSpace.md))
                NovelHanControls(han)
                NovelAliasEditor(aliases)
                NovelGuideControls(guide)
                NovelTypographyControls(prefs, onChange)
                Text("主题", color = WnColors.ink, style = MaterialTheme.typography.bodyMedium)
                Spacer(Modifier.height(WnSpace.xs))
                Row(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                    ReaderTheme.entries.forEach { t ->
                        val selected = prefs.theme == t
                        if (selected) {
                            Button(onClick = { onChange(prefs.copy(theme = t)) },
                                shape = WnPillShape) { Text(t.label) }
                        } else {
                            OutlinedButton(onClick = { onChange(prefs.copy(theme = t)) },
                                shape = WnPillShape) { Text(t.label) }
                        }
                    }
                }
                Spacer(Modifier.height(WnSpace.xl))
                Text(
                    "设置保存在本机，引擎重启或失败都不会丢；正文来自本机缓存的章节内容。",
                    color = WnColors.inkDim, style = MaterialTheme.typography.bodySmall,
                )
            }
        }
    }
}
