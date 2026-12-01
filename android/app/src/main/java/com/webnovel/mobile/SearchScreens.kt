package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import kotlinx.coroutines.Job
import org.json.JSONArray
import org.json.JSONObject

internal fun mangaSelfCheckTargets(selected: String, visible: List<String>, failed: Set<String>): List<String> {
    if (selected.isNotBlank()) return listOf(selected)
    val visibleKeys = visible.filter { it.isNotBlank() }.distinct()
    return if (failed.isEmpty()) visibleKeys else visibleKeys.filter { it in failed }
}

/** 状态筛选 Chip：WnChipShape，选中态 accent 填充、未选 line 描边 + muted 文案 */
@Composable
private fun WnFilterChip(
    selected: Boolean,
    onClick: () -> Unit,
    label: String,
    modifier: Modifier = Modifier,
) {
    FilterChip(
        selected = selected,
        onClick = onClick,
        label = { Text(label, maxLines = 1) },
        shape = WnChipShape,
        colors = FilterChipDefaults.filterChipColors(
            containerColor = WnColors.surface,
            labelColor = WnColors.inkDim,
            selectedContainerColor = WnColors.accent,
            selectedLabelColor = WnColors.onAccent,
        ),
        border = FilterChipDefaults.filterChipBorder(
            enabled = true,
            selected = selected,
            borderColor = WnColors.line,
            selectedBorderColor = WnColors.accent,
        ),
        modifier = modifier,
    )
}

private fun mergeBodies(a: String, b: String): String {
    val arr = org.json.JSONArray()
    for (body in listOf(a, b)) {
        if (body.isBlank()) continue
        val rs = runCatching {
            org.json.JSONObject(body).optJSONArray("results")
        }.getOrNull() ?: continue
        for (i in 0 until rs.length()) arr.put(rs.opt(i))
    }
    return org.json.JSONObject().put("results", arr).toString()
}

/**
 * 合并小说搜索的增量分组：`inc` 是**新出现**的分组，`upd` 是同 key 的**内容更新**
 * （晚到来源补齐 / 元数据变化）。key 用 name|author——与服务端分组键一致。
 * 用原始 JSON 合并（而不是解析后的对象）是为了复用同一套防御式解析。
 */
private fun mergeNovelGroups(cur: String, inc: org.json.JSONArray?,
                             upd: org.json.JSONArray?): String {
    fun keyOf(o: org.json.JSONObject) = o.optString("name") + "|" + o.optString("author")
    val order = ArrayList<String>()
    val byKey = HashMap<String, org.json.JSONObject>()
    fun putAll(arr: org.json.JSONArray?) {
        if (arr == null) return
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            val k = keyOf(o)
            if (!byKey.containsKey(k)) order.add(k)
            byKey[k] = o          // 后来的（updates / 全量快照）覆盖先前的
        }
    }
    if (cur.isNotBlank()) {
        putAll(runCatching { org.json.JSONObject(cur).optJSONArray("groups") }.getOrNull())
    }
    putAll(inc)
    putAll(upd)
    val out = org.json.JSONArray()
    for (k in order) out.put(byKey[k])
    return org.json.JSONObject().put("groups", out).toString()
}

private fun JSONObject?.sourceErrors(): String {
    if (this == null) return ""
    return keys().asSequence().joinToString("\n") { key -> "$key：${optString(key)}" }
}

/**
 * 原生小说搜索（替代"打开网页搜索页"）：
 *   输入关键词 → 跨源搜索（服务端按书分组） → 结果里每个源都能一键"加入书架"（创建下载任务）。
 *
 * 诚实处理：搜索可能"部分源失败/超时"，服务端会给出 partial 与超时源数，
 * 界面必须显示出来——否则用户会以为"全网只有这几本"。
 * 加入书架**不在这里下载内容**：只创建任务，进度在下载页看；已存在运行中任务时
 * 服务端返回 409，界面照实提示，不假装成功。
 */
@Composable
internal fun NovelSearchScreen(
    gateway: EngineGateway,
    ep: EngineEndpoint,
    onOpen: (Dest) -> Unit,
    onBack: () -> Unit,
    replay: JSONObject? = null,
    searchGateway: MangaSearchGateway = gateway,
) {
    var keyword by rememberSaveable { mutableStateOf(replay?.optString("q").orEmpty()) }
    var source by rememberSaveable { mutableStateOf(replay?.optString("source").orEmpty()) }
    var type by rememberSaveable { mutableStateOf(replay?.optString("type") ?: "all") }
    var sort by rememberSaveable { mutableStateOf(replay?.optString("sort") ?: "default") }
    var showFilters by rememberSaveable { mutableStateOf(false) }
    var sourceOptions by remember { mutableStateOf(emptyList<Pair<String, String>>()) }
    var sourceAttempt by remember { mutableIntStateOf(0) }
    var sourceError by remember { mutableStateOf(false) }
    var sourcesReady by remember { mutableStateOf(false) }
    LaunchedEffect(ep, sourceAttempt) {
        val response = searchGateway.httpText(ep.port, "/api/sources")
        sourceError = !response.ok
        if (response.ok) sourceOptions = EngineData.bookSources(response.body)
            .filter { it.enabled && it.supportsSearch }.map { it.uid to it.name }
        sourcesReady = true
    }
    var body by rememberSaveable { mutableStateOf("") }
    var searching by remember { mutableStateOf(false) }
    var searched by rememberSaveable { mutableStateOf(false) }
    var msg by rememberSaveable { mutableStateOf("") }

    var submitted by rememberSaveable { mutableStateOf("") }
    var pending by rememberSaveable { mutableStateOf(false) }
    var failure by rememberSaveable { mutableStateOf("") }
    var streamDone by rememberSaveable { mutableIntStateOf(0) }
    var streamTotal by rememberSaveable { mutableIntStateOf(0) }
    var streamCached by rememberSaveable { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val snackbar = remember { SnackbarHostState() }
    val (groups, meta) = remember(body) { EngineData.novelSearch(body) }
    val readings = rememberAdvisories(searchGateway, ep, remember(groups) {
        groups.flatMap { group -> group.sources.mapNotNull { it.advisoryWork() } }
    })
    var batch by remember(ep) { mutableStateOf<List<SearchShelfVersion>?>(null) }
    var preview by rememberSaveable(ep, stateSaver = remoteNovelSaver) { mutableStateOf<JSONObject?>(null) }
    val actions = remember(ep, submitted, source, type, sort) { DiscoveryQuickActions() }
    DiscoveryQuickActionsDialog(actions, searchGateway, ep)
    val details = remember(body) {
        runCatching { JSONObject(body).optJSONObject("errors").sourceErrors() }.getOrDefault("")
    }
    fun clearResults() {
        searched = false
        pending = false
        body = ""
        submitted = ""
        failure = ""
        msg = ""
    }
    val keyboard = LocalSoftwareKeyboardController.current
    fun doSearch(query: String = keyword) {
        val q = query.trim()
        if (q.isEmpty() || searching) return
        keyboard?.hide()
        if (source.isNotBlank() && sourceOptions.none { it.first == source }) {
            msg = "所选来源暂不可用，请在筛选中重新选择来源。"
            return
        }
        val params = Uri.Builder().appendQueryParameter("q", q).appendQueryParameter("type", type)
            .appendQueryParameter("sort", sort).apply { if (source.isNotEmpty()) appendQueryParameter("source", source) }
            .build().encodedQuery
        clearResults()
        searching = true
        pending = true
        submitted = q
        showFilters = false
        scope.launch {
            streamDone = 0; streamTotal = 0; streamCached = false
            var finished = false
            val path = "/api/search/stream?$params"
            val code = searchGateway.streamEvents(ep.port, path) { evt ->
                val fin = evt.optBoolean("finished")
                if (fin) {
                    // 最终事件：groups 是**全量快照**（用它校准增量期间的合并结果），
                    // errors 是"源名 → 失败/超时原因"，据此区分"源失败"与"真没结果"
                    finished = true
                    val result = if (body.isBlank()) JSONObject() else JSONObject(body)
                    for (key in listOf("groups", "errors", "partial", "timed_out_sources", "network_down")) {
                        if (evt.has(key)) result.put(key, evt.get(key))
                    }
                    body = result.toString()
                    streamDone = evt.optInt("done"); streamTotal = evt.optInt("total")
                    if (evt.optBoolean("cached")) streamCached = true
                } else {
                    // 增量：新出现分组 + 已有分组的内容更新（同书晚到来源补齐）
                    val inc = evt.optJSONArray("groups")
                    val upd = evt.optJSONArray("updates")
                    if ((inc?.length() ?: 0) > 0 || (upd?.length() ?: 0) > 0) {
                        body = mergeNovelGroups(body, inc, upd)
                    }
                    streamDone = evt.optInt("done"); streamTotal = evt.optInt("total")
                }
            }
            if (code !in 200..299 || !finished) {
                // 流式不可用 → 明确回落阻塞端点（不静默失败）
                msg = "流式搜索不可用，已改用一次性搜索"
                val r = searchGateway.httpText(ep.port, "/api/search?$params")
                if (!r.ok) {
                    failure = "搜索失败（HTTP ${r.code}）"
                    msg = ""
                } else {
                    streamDone = 0; streamTotal = 0; streamCached = false
                    body = r.body
                }
            }
            searched = true
            searching = false
            pending = false
        }
    }

    var replayHandled by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(sourcesReady, sourceError) {
        if (replay != null && sourcesReady && !replayHandled && (!sourceError || source.isBlank())) {
            replayHandled = true
            doSearch()
        }
    }
    val interrupted = pending && !searching
    batch?.let { snapshot ->
        SearchBatchShelfDialog(snapshot, "「$submitted」已显示的结果", false, searchGateway, ep,
            close = { batch = null }, completed = { feedback ->
                batch = null
                actions.clearFeedback()
                scope.launch { snackbar.showSnackbar(feedback) }
            })
    }
    preview?.let { work ->
        DownloadRemoteNovelDialog(searchGateway, ep, work, open = onOpen, close = { preview = null }, queued = {
            preview = null
            scope.launch { snackbar.showSnackbar("已提交下载，进度见「下载」页") }
        })
    }
    Scaffold(snackbarHost = { SnackbarHost(snackbar) }) { pad ->
        LazyColumn(
            Modifier.padding(pad).fillMaxSize().padding(horizontal = WnSpace.md)
                .then(if (groups.isNotEmpty()) Modifier.testTag("novel_search_results") else Modifier),
            verticalArrangement = Arrangement.spacedBy(WnSpace.sm),
            contentPadding = PaddingValues(bottom = WnSpace.lg),
        ) {
            item(key = "novel-header") {
                Column {
                    SearchQueryHeader("小说搜索", "书名或作者", keyword, { keyword = it },
                        if (searching) "搜索中…" else "搜索", !searching && keyword.isNotBlank(),
                        { doSearch() }, onBack, Modifier.testTag("novel_search_back"),
                        Modifier.testTag("novel_search_field"), Modifier.testTag("novel_search_btn")) {
                        SaveSearchButton(searchGateway, ep, "保存搜索", keyword.isNotBlank()) {
                            JSONObject().put("kind", "novel").put("q", keyword).put("source", source)
                                .put("source_name", sourceOptions.find { it.first == source }?.second.orEmpty())
                                .put("type", type).put("sort", sort)
                        }
                    }
                    AdvisoryPreferencesButton(searchGateway, ep, readings)
                    NovelSearchFilters(showFilters, { showFilters = !showFilters }, !searching,
                        listOf("" to "全部源") + sourceOptions, source, type, sort,
                        { if (source != it) { clearResults(); source = it } },
                        { if (type != it) { clearResults(); type = it } },
                        { if (sort != it) { clearResults(); sort = it } }) {
                        if (groups.isNotEmpty()) SearchBatchButton {
                            batch = groups.flatMap { group -> group.sources.map { group.shelfVersion(it) } }
                        }
                    }
                    if (sourceError) TextButton(onClick = { sourceAttempt++ }) { Text("重新读取来源") }
                    if (msg.isNotBlank()) SearchStatusText(msg)
                    if (searching) {
                        SearchStatusText(if (streamTotal > 0) "已返回 $streamDone/$streamTotal 个源 · 已显示 ${groups.size} 本"
                            else "正在查询书源…", Modifier.testTag("novel_search_progress"))
                    }
                    if (searched || interrupted) {
                        if (groups.isNotEmpty() || keyword.trim() != submitted) SearchStatusText(buildString {
                            append("「$submitted」· 共 ${groups.size} 本书")
                            if (streamTotal > 0) append("（$streamDone/$streamTotal 个源已返回）")
                            if (streamCached) append(" · 缓存")
                        }, Modifier.testTag("novel_search_summary"))
                        SearchRecovery("novel", empty = groups.isEmpty(), offline = meta.networkDown,
                            partial = meta.partial || meta.timedOutSources > 0 || details.isNotBlank() ||
                                streamDone < streamTotal,
                            interrupted = interrupted, failure = failure,
                            details = details, retry = { doSearch(submitted) })
                    }
                }
            }
            items(groups, key = { it.name + "|" + it.author }) { g ->
                NovelGroupCard(g, actions, readings, related = { src ->
                    RelatedWorksButton(gateway, ep, "novel", source = src.sourceUid, url = src.bookUrl,
                        author = g.author, open = { onOpen(Dest.Detail(it.key)) })
                },
                    onPreview = { src -> preview = g.shelfVersion(src).item },
                    onShelve = { src -> onOpen(Dest.Shelves(shelfNovel(g.name, source = src.sourceUid,
                        url = src.bookUrl, author = g.author, tags = src.tags))) },
                    onAdd = { src ->
                        scope.launch {
                            // 只创建任务，不在这里下载；服务端按 (源, 书地址) 去重
                            val body = JSONObject()
                                .put("source_uid", src.sourceUid)
                                .put("book_url", src.bookUrl).toString()
                            val r = searchGateway.httpPost(ep.port, "/api/tasks", body)
                            val feedback = if (r.code == 202) {
                                "已加入书架并开始下载：${g.name}（${src.sourceName}）" +
                                    "，进度见「下载」页"
                            } else {
                                "加入书架失败：HTTP ${r.code} " + r.body.take(120)
                            }
                            snackbar.showSnackbar(feedback)
                        }
                    })
            }
        }
    }
}

@Composable
private fun NovelGroupCard(
    g: NovelSearchGroup, actions: DiscoveryQuickActions, readings: AdvisoryReadings, related: @Composable (NovelSearchSource) -> Unit,
    onPreview: (NovelSearchSource) -> Unit,
    onShelve: (NovelSearchSource) -> Unit, onAdd: (NovelSearchSource) -> Unit,
) {
    var allSources by rememberSaveable { mutableStateOf(false) }
    val versions = remember(g) { g.sources.associateWith { g.shelfVersion(it) } }
    val first = g.sources.firstOrNull()
    val clicks = if (first == null) Modifier else Modifier.discoveryClicks(
        onClick = { onPreview(first) }, onLongClick = { actions.open(versions.values.toList()) })
    WnHairlineCard(modifier = Modifier.testTag("novel_result_card").then(clicks)) {
        Column(Modifier.padding(WnSpace.md)) {
            Text(g.name.ifBlank { "（无书名）" }, style = MaterialTheme.typography.bodyLarge,
                 fontWeight = FontWeight.Medium, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Spacer(Modifier.height(WnSpace.xs))
            Text(
                g.author.ifBlank { "作者未知" } + " · ${g.sources.size} 个来源",
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            if (g.intro.isNotBlank()) {
                Spacer(Modifier.height(WnSpace.xs))
                Text(g.intro, style = MaterialTheme.typography.bodySmall, maxLines = 2,
                     overflow = TextOverflow.Ellipsis)
            }
            Spacer(Modifier.height(WnSpace.sm))
            HorizontalDivider(color = WnColors.line)
            versions.values.forEach { actions.Feedback(it, showSource = versions.size > 1) }
            val visibleSources = if (allSources) g.sources else g.sources.take(1)
            if (!allSources) {
                for (src in g.sources.drop(1)) {
                    val work = src.advisoryWork() ?: continue
                    if (readings.results[work]?.status == "matched") AdvisoryStatus(readings, work, work.edition.label)
                }
            }
            visibleSources.forEach { src ->
                val version = versions.getValue(src)
                Row(Modifier.fillMaxWidth().discoveryClicks(onClick = { onPreview(src) },
                    onLongClick = { actions.open(listOf(version)) }).padding(vertical = WnSpace.sm),
                    verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(src.sourceName.ifBlank { src.sourceUid },
                             style = MaterialTheme.typography.bodySmall,
                             fontWeight = FontWeight.Medium)
                        Text(
                            buildString {
                                if (src.chapterCount > 0) append("${src.chapterCount} 章")
                                if (src.lastChapter.isNotBlank()) {
                                    if (isNotEmpty()) append(" · ")
                                    append("最新：${src.lastChapter}")
                                }
                                if (src.wordCount.isNotBlank()) append(" · ${src.wordCount}")
                            }.ifBlank { "（无章节信息）" },
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                            maxLines = 1, overflow = TextOverflow.Ellipsis,
                        )
                    }
                    OutlinedButton(
                        onClick = { onAdd(src) },
                        shape = WnPillShape,
                        border = BorderStroke(1.dp, WnColors.accent),
                        colors = ButtonDefaults.outlinedButtonColors(
                            contentColor = WnColors.accent),
                    ) { Text("加入书架") }
                }
                val work = src.advisoryWork()
                AdvisoryStatus(readings, work, if (g.sources.size > 1) work?.edition?.label.orEmpty() else "")
                Row(verticalAlignment = Alignment.CenterVertically) {
                    TextButton(onClick = { onPreview(src) }, modifier = Modifier.semantics {
                        contentDescription = "查看${g.name}详情（${src.sourceName.ifBlank { src.sourceUid }}）"
                    }) { Text("查看详情") }
                    TextButton(onClick = { onShelve(src) }) { Text("分组") }
                    related(src)
                }
            }
            if (g.sources.size > 1) {
                TextButton(onClick = { allSources = !allSources }) {
                    Text(if (allSources) "收起其他来源" else "其他 ${g.sources.size - 1} 个来源")
                }
            }
        }
    }
}

private val mangaSearchOrders = listOf("" to "默认", "mr" to "最新", "mv" to "最多浏览",
    "mp" to "最多图片", "tf" to "最多点赞", "tr" to "评分", "md" to "评论")

/**
 * 原生漫画搜索：输入关键词 → 跨源搜索 → 点结果直接进**原生详情页**（再下载/阅读）。
 * 失败源单独列出（errors），与"确实没有结果"区分开。
 */
@Composable
internal fun MangaSearchScreen(
    gateway: MangaSearchGateway,
    ep: EngineEndpoint,
    loader: coil.ImageLoader,
    onOpen: (Dest) -> Unit,
    onBack: () -> Unit,
    // 从单源页进来时带上源 key（"在此源搜索"）；为空 = 全部源
    presetSource: String = "",
    presetOrder: String = "",
    // 从详情页点作者/标签进来：带上关键词并自动搜索（对齐 web 端标签跳转）
    presetKeyword: String = "",
    savedReplay: Boolean = false,
) {
    // P0-E：查询词与"已加载页的原始响应"必须能跨页面进出恢复。
    // 保存原始 JSON 而不是解析后的对象：省掉自定义 Saver，且恢复时复用同一套
    // 防御式解析（不会出现"保存的结构与解析器不一致"这种隐蔽错误）。
    var keyword by rememberSaveable { mutableStateOf(presetKeyword) }
    // 0.67.0：改成**网页端同款的分页**——一次只显示"当前页"，翻页是替换而不是追加。
    // 旧实现把每页原始响应追加进 pages 再合并显示（"加载更多"），既没有页码，
    // 也因为没有更新页码状态而永远只能再翻一页（用户 2026-09-17 反馈）。
    var submitted by rememberSaveable { mutableStateOf("") }
    var pendingPage by rememberSaveable { mutableIntStateOf(0) }
    var retryPage by rememberSaveable { mutableIntStateOf(1) }
    var failure by rememberSaveable { mutableStateOf("") }
    var showSources by rememberSaveable { mutableStateOf(false) }
    var pageBody by rememberSaveable { mutableStateOf("") }   // 当前页（page>1）的原始响应
    var page by rememberSaveable { mutableIntStateOf(1) }     // 当前页码
    var searching by remember { mutableStateOf(false) }
    var searched by rememberSaveable { mutableStateOf(false) }
    var loadingMore by remember { mutableStateOf(false) }
    var msg by rememberSaveable { mutableStateOf("") }
    // P0-2：分源搜索。源与排序都必须跨页面恢复（返回后不能丢），并且**每条请求路径**
    // 都要带同一套参数（首搜/流式/翻页/回退）——服务端早就有 source 能力，
    // 以前 App 根本没接（0.51.0 风险评估 §3）。
    var sourceKey by rememberSaveable { mutableStateOf(presetSource) }
    var orderKey by rememberSaveable { mutableStateOf(presetOrder) }
    // 源清单（含依赖判定/实测结论/是否混淆源/是否支持排序）——没加载出来时只给"全部源"
    var sourceCards by remember { mutableStateOf<List<MangaSource>>(emptyList()) }
    var sourcesLoaded by remember { mutableStateOf(false) }

    // 流式汇总事实（has_more/total_hits 等）与逐源错误
    var pageMeta by rememberSaveable { mutableStateOf("") }
    var errorsText by rememberSaveable { mutableStateOf("") }
    var streamCached by rememberSaveable { mutableStateOf(false) }
    // 流式进度：已返回的源数 / 总源数（null = 未在流式搜索中）
    var streamDone by rememberSaveable { mutableStateOf(-1) }
    var streamTotal by rememberSaveable { mutableIntStateOf(0) }
    // 流式过程中逐源累积的结果（以"合成响应"形式保存，复用同一套解析）
    var streamBody by rememberSaveable { mutableStateOf("") }
    // 失败时的"自检"结果：写在我们能看见失败的地方，用户不必猜到设置里去找
    var selfCheckBusy by remember { mutableStateOf(false) }
    var checkingBeforeRestore by rememberSaveable { mutableStateOf(false) }
    var selfCheckMsg by rememberSaveable { mutableStateOf("") }
    var selfCheckJob by remember { mutableStateOf<Job?>(null) }
    fun resetSelfCheck() {
        selfCheckJob?.cancel()
        selfCheckJob = null
        selfCheckBusy = false
        checkingBeforeRestore = false
        selfCheckMsg = ""
    }

    val scope = rememberCoroutineScope()
    // 搜索请求使用单调代际：切词/换源/翻页后，迟到的旧 SSE 事件不能再写入新结果。
    var searchGeneration by remember { mutableIntStateOf(0) }
    var searchJob by remember { mutableStateOf<Job?>(null) }

    // 已加载页 + **流式实时累积** → 去重后的结果列表。
    // 关键：流式过程中就把它算进来，结果才能"随源到达陆续上屏"；
    // 等流结束再显示等于没做成流式（实测：首屏要等 20s，与修复前一样慢）。
    // 当前页的原始响应：第 1 页优先用流式累积体（实时上屏），其余页用该页自己的响应。
    val currentBody: String = if (page <= 1) {
        streamBody.ifBlank { pageBody }
    } else {
        pageBody.ifBlank { streamBody }
    }
    val hits: List<MangaSearchHit> = remember(currentBody) {
        if (currentBody.isBlank()) emptyList()
        else EngineData.mangaSearch(currentBody).first.distinctBy { it.source to it.comicId }
    }
    val readings = rememberAdvisories(gateway, ep, remember(hits) { hits.mapNotNull { it.advisoryWork() } })
    val meta: SearchMeta = remember(currentBody, pageMeta, page) {
        val body = if (page <= 1) pageMeta.ifBlank { currentBody } else currentBody
        if (body.isBlank()) SearchMeta() else EngineData.mangaSearch(body).second
    }

    /**
     * 搜第 1 页时用**流式端点**：每个源完成就把它那部分结果先显示出来，
     * 而不是等所有源跑完（实测桌面端阻塞端点要等 6s、不可达源曾拖到 20s；
     * 网页端早就用流式端点绕开，原生 App 这版对齐）。
     * 翻页（page>1）仍走阻塞端点：那一页只在用户点「加载更多」时需要完整结果。
     */
    /** 当前选择的源卡片（null = 全部源或清单未加载） */
    val selected: MangaSource? = remember(sourceKey, sourceCards) {
        sourceCards.firstOrNull { it.key == sourceKey }
    }

    /**
     * 搜索参数（唯一来源）：首搜、流式、翻页、流式回退**全部**用它拼路径。
     * 任何一条路径漏带 source 都会串源（以前整页都没带，是用户报"分源搜索失效"的主因）。
     */
    fun searchQuery(suffix: String, requestSource: String, requestOrder: String): String = buildString {
        append(suffix)
        if (requestSource.isNotBlank()) append("&source=").append(Uri.encode(requestSource))
        // 与网页端对齐：网页恒发 order=mr（它的"默认"就是 mr）。App 缺省也发 mr ——
        // 统一服务端搜索缓存命名空间，App 才能命中网页已预热好的搜索缓存（秒开）；
        // 非 jm 源服务端本就忽略 order，行为不变。
        append("&order=").append(Uri.encode(requestOrder.ifBlank { "mr" }))
    }

    // Invalidate only on a user edit; restoring a saved selection must keep its results.
    fun selectConditions(source: String, order: String) {
        if (sourceKey == source && orderKey == order) return
        searchGeneration += 1
        resetSelfCheck()
        searchJob?.cancel()
        searchJob = null
        searching = false
        loadingMore = false
        pendingPage = 0
        page = 1
        pageBody = ""
        streamBody = ""
        pageMeta = ""
        errorsText = ""
        failure = ""
        submitted = ""
        searched = false
        msg = ""
        sourceKey = source
        orderKey = order
    }

    var sourceAttempt by remember { mutableIntStateOf(0) }
    var sourceError by remember { mutableStateOf(false) }
    LaunchedEffect(ep, sourceAttempt) {
        val r = gateway.httpText(ep.port, "/api/manga/sources")
        sourceError = !r.ok
        if (r.ok) sourceCards = EngineData.sources(r.body)
        sourcesLoaded = r.ok
    }

    val keyboard = LocalSoftwareKeyboardController.current
    fun doSearch(nextPage: Int = 1, query: String = keyword) {
        val q = query.trim()
        if (q.isEmpty()) return
        keyboard?.hide()
        if (savedReplay && sourceKey.isNotBlank() && selected == null) {
            msg = "保存的来源暂不可用，可重新选择来源。"
            return
        }
        val requestSource = sourceKey
        val requestOrder = orderKey
        val requestSelected = selected
        // 禁漫码识别：6/7 位纯数字 = JM 漫画 id，直接打开对应详情页（不走搜索）
        if (nextPage <= 1 && q.matches(Regex("\\d{6,7}")) &&
            (requestSource.isBlank() || requestSource == "jm")) {
            onOpen(Dest.MangaDetail("jm", q))
            return
        }
        if (requestSelected?.status == "unsupported" ||
            requestSelected?.categoryLabel?.contains("不支持") == true) {
            // 依赖判定只是运行环境检查；移动可用性分类才是 APK 是否能实际运行的口径。
            // 不把“缺依赖”或“通道不支持”发给后端再伪装成空结果。
            msg = "该源在当前安装包内不可用：" +
                (requestSelected?.categoryReason.orEmpty().ifBlank {
                    requestSelected?.reason.orEmpty().ifBlank { "缺少运行依赖或运行通道" }
                })
            return
        }
        // 在启动新协程前固定请求身份并取消前一轮，所有路径共用同一代际守卫。
        searchGeneration += 1
        val requestId = searchGeneration
        resetSelfCheck()
        searchJob?.cancel()
        searchJob = null
        searching = nextPage == 1
        loadingMore = nextPage > 1
        submitted = q
        retryPage = nextPage
        pendingPage = nextPage
        showSources = false
        failure = ""
        searchJob = scope.launch {
            msg = ""
            if (nextPage > 1) {
                val r = gateway.httpText(ep.port,
                    searchQuery("/api/manga/search?q=${Uri.encode(q)}&page=$nextPage",
                        requestSource, requestOrder))
                if (requestId != searchGeneration) return@launch
                if (!r.ok) {
                    failure = "搜索失败（HTTP ${r.code}）"
                } else {
                    // 网页端同款：翻页是**替换当前页**，不追加、不合并。
                    // 页内事实（页码/是否还有更多）直接取自这一页自己的响应。
                    pageBody = r.body
                    page = nextPage
                    streamDone = 0; streamTotal = 0; streamCached = false
                    errorsText = ""
                }
                pendingPage = 0
                searched = true; searching = false; loadingMore = false
                return@launch
            }
            // ── 第 1 页：流式 ──
            searched = false
            pageMeta = ""; errorsText = ""; streamCached = false
            page = 1; pageBody = ""
            streamBody = ""; streamDone = 0; streamTotal = 0
            val path = searchQuery("/api/manga/search/stream?q=${Uri.encode(q)}&page=1",
                requestSource, requestOrder)
            var finished = false
            val code = gateway.streamEvents(ep.port, path) { ev ->
                if (requestId != searchGeneration) return@streamEvents
                if (ev.optBoolean("finished")) {
                    finished = true
                    // **缓存命中**时服务端把全量结果放在 finished 事件的 groups 里
                    // （只发一条事件）。不并入就会把"缓存里有结果"显示成"没有结果"——
                    // 实测被"缓存命中必须仍有结果"这条断言抓到。
                    val finGroups = ev.optJSONArray("groups")
                    if (finGroups != null && finGroups.length() > 0) {
                        streamBody = mergeBodies(streamBody,
                            org.json.JSONObject().put("results", finGroups).toString())
                    }
                    // 最终事件：带上 errors / has_more / total 等汇总事实
                    val summary = org.json.JSONObject()
                        .put("errors", ev.optJSONObject("errors"))
                        .put("has_more", ev.optBoolean("has_more"))
                        .put("total_hits", ev.optInt("total_hits"))
                        .put("page", ev.optInt("page", 1))
                        .put("page_size", ev.optInt("page_size", 30))
                        // 真断网：服务端只在有证据时才置位（engine/neterr.py）。
                        // 带过来才能在界面上说"本机没网"，而不是"没有结果"
                        .put("network_down", ev.optBoolean("network_down"))
                    pageMeta = summary.toString()
                    errorsText = ""
                    streamDone = ev.optInt("done"); streamTotal = ev.optInt("total")
                    if (ev.optBoolean("cached")) streamCached = true
                } else {
                    // 进度事件：这个源的结果先显示出来
                    val groups = ev.optJSONArray("groups")
                    if (groups != null && groups.length() > 0) {
                        val merged = mergeBodies(streamBody,
                            org.json.JSONObject().put("results", groups).toString())
                        streamBody = merged
                    }
                    ev.optString("err").takeIf { it.isNotBlank() }?.let {
                        errorsText = (errorsText + (if (errorsText.isBlank()) "" else "\n") +
                            "· " + ev.optString("source_name", ev.optString("source")) + "：" + it)
                    }
                    streamDone = ev.optInt("done"); streamTotal = ev.optInt("total")
                }
            }
            if (requestId != searchGeneration) return@launch
            if (code in 200..299 && finished) {
                // 流式累积体就是"第 1 页"的结果，保持它在 streamBody 里（实时上屏），
                // 翻页时会被对应页的响应替换显示。
                page = 1
            } else {
                // 流式不可用（代理缓冲/中间层不支持）→ 明确回落阻塞端点，不静默失败
                msg = "流式搜索不可用，已改用一次性搜索"
                val r = gateway.httpText(ep.port,
                    searchQuery("/api/manga/search?q=${Uri.encode(q)}&page=1",
                        requestSource, requestOrder))
                if (requestId != searchGeneration) return@launch
                if (!r.ok) {
                    failure = "搜索失败（HTTP ${r.code}）"
                } else {
                    streamBody = ""; pageMeta = ""; errorsText = ""
                    streamDone = 0; streamTotal = 0
                    pageBody = r.body
                    page = 1
                }
            }
            pendingPage = 0
            searched = true; searching = false; loadingMore = false
        }
    }

    /**
     * 失败现场的**一键自检**（方向基线 §7.1：开发侧负责把故障钉到具体一层，
     * 不能让用户自己判断是哪一层）。
     *
     * 跑的是引擎里已有的逐源**功能级**验证（搜索 → 详情/目录 → 章节图片 URL →
     * 真实取一张图）：结果既显示给用户看，也会写进可导出的诊断报告——
     * 用户点一次就能把"卡在哪一层"带回来。
     */
    fun runSelfCheck() {
        val targets = mangaSelfCheckTargets(sourceKey, sourceCards.map { it.key }, meta.errors.keys)
        if (targets.isEmpty()) {
            checkingBeforeRestore = false
            selfCheckMsg = "当前没有可自检的漫画源，请在来源管理中查看。"
            return
        }
        val generation = searchGeneration
        selfCheckBusy = true
        checkingBeforeRestore = true
        selfCheckMsg = "正在启动自检…"
        selfCheckJob = scope.launch {
            try {
                val start = gateway.httpPost(ep.port, "/api/manga/sources/verify",
                    JSONObject().put("keys", JSONArray(targets)).put("limit", targets.size)
                        .put("skip_verified_days", 0).put("skip_tested_days", 0).toString())
                if (!start.ok) {
                    selfCheckMsg = "自检启动失败（HTTP ${start.code}），请重试。"
                    return@launch
                }
                val accepted = JSONObject(start.body)
                if (accepted.optBoolean("already_running")) {
                    selfCheckMsg = "已有漫画源正在验证，请在完成后重试。"
                    return@launch
                }
                val jobId = accepted.getString("job_id")
                var finished = false
                // Each selected source has four bounded network stages.
                val deadline = android.os.SystemClock.elapsedRealtime() + targets.size * 100_000L + 15_000L
                while (android.os.SystemClock.elapsedRealtime() < deadline) {
                    val status = gateway.httpText(ep.port, "/api/manga/sources/verify/status")
                    if (!status.ok) {
                        selfCheckMsg = "读取自检进度失败（HTTP ${status.code}），请重试。"
                        return@launch
                    }
                    val state = JSONObject(status.body)
                    if (state.optString("job_id") != jobId) break
                    when (state.optString("status")) {
                        "done" -> { finished = true; break }
                        "error" -> {
                            selfCheckMsg = "自检异常：" + state.optString("error").take(100)
                            return@launch
                        }
                    }
                    selfCheckMsg = "自检中 ${state.optInt("done")}/${state.optInt("total")} " +
                        state.optString("current").take(40)
                    kotlinx.coroutines.delay(1500)
                }
                val rr = gateway.httpText(ep.port, "/api/manga/sources/verify/results")
                if (!rr.ok) {
                    selfCheckMsg = "读取自检结果失败（HTTP ${rr.code}），请重试。"
                    return@launch
                }
                val records = JSONObject(rr.body).optJSONArray("items") ?: JSONArray()
                val items = (0 until records.length()).mapNotNull { records.optJSONObject(it) }
                    .filter { it.optString("job_id") == jobId && it.optString("key") in targets }
                val sb = StringBuilder()
                if (items.isEmpty()) {
                    sb.append("自检没有产出结果（可能是引擎重启过）；可稍后再试")
                } else {
                    for (o in items) {
                        val nm = o.optString("name").ifBlank { o.optString("key") }
                        val status = o.optString("status")
                        sb.append("· ").append(nm).append("：").append(
                            when (status) {
                                "verified" -> "可用（四步都拿到真实数据）"
                                "partial" -> "部分可用"
                                "unsupported" -> "缺运行依赖"
                                "failed" -> "失败"
                                else -> status
                            })
                        val stages = o.optJSONObject("stages")
                        val firstFail = listOf("search", "detail", "images").firstOrNull { k ->
                            val stg = stages?.optJSONObject(k)
                            stg != null && !stg.optBoolean("ok")
                        }
                        if (firstFail != null) {
                            sb.append("（").append(firstFail).append(" 阶段：")
                                .append(stages!!.optJSONObject(firstFail)!!
                                    .optString("detail").take(70)).append("）")
                        }
                        sb.append('\n')
                    }
                }
                if (!finished && items.size < targets.size) sb.append("本轮尚未取得全部结果，可稍后重试。\n")
                sb.append("完整记录见「设置 → 高级 · 诊断 → 导出诊断报告」。")
                selfCheckMsg = sb.toString()
            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                selfCheckMsg = "读取自检结果失败，请重试。"
            } finally {
                if (generation == searchGeneration) {
                    selfCheckBusy = false
                    checkingBeforeRestore = false
                }
            }
        }
    }

    var presetHandled by rememberSaveable { mutableStateOf(false) }
    LaunchedEffect(sourcesLoaded) {
        if (!presetHandled && presetKeyword.isNotBlank() &&
            (!savedReplay || presetSource.isBlank() || sourcesLoaded)) {
            presetHandled = true
            doSearch()
        }
    }
    val interrupted = pendingPage > 0 && !searching && !loadingMore
    val snackbar = remember { SnackbarHostState() }
    var batch by remember(ep) { mutableStateOf<List<SearchShelfVersion>?>(null) }
    val actions = remember(ep, searchGeneration) { DiscoveryQuickActions() }
    DiscoveryQuickActionsDialog(actions, gateway, ep)
    batch?.let { snapshot ->
        SearchBatchShelfDialog(snapshot, "「$submitted」第 $page 页已显示的结果", true, gateway, ep,
            close = { batch = null }, completed = { feedback ->
                batch = null
                actions.clearFeedback()
                scope.launch { snackbar.showSnackbar(feedback) }
            })
    }
    val details = remember(meta.errors, errorsText) {
        meta.errors.entries.joinToString("\n") { (key, reason) -> "$key：$reason" }.ifBlank { errorsText }
    }
    Scaffold(snackbarHost = { SnackbarHost(snackbar) }) { pad ->
        LazyColumn(
            modifier = Modifier.padding(pad).fillMaxSize()
                .padding(horizontal = WnSpace.md)
                .then(if (hits.isNotEmpty()) Modifier.testTag("manga_search_results")
                      else Modifier),
            verticalArrangement = Arrangement.spacedBy(WnSpace.sm),
            contentPadding = PaddingValues(bottom = 20.dp),
        ) {
            item(key = "manga-header") {
                Column {
                    SearchQueryHeader("发现漫画", "输入漫画名", keyword, { keyword = it },
                        if (searching && keyword.trim() == submitted) "搜索中…" else "搜索",
                        keyword.isNotBlank() && (!searching || keyword.trim() != submitted),
                        { doSearch() }, onBack, Modifier.testTag("manga_search_back"),
                        Modifier.testTag("manga_search_field"), Modifier.testTag("manga_search_btn")) {
                        SaveSearchButton(gateway, ep, "保存搜索", keyword.isNotBlank()) {
                            JSONObject().put("kind", "manga").put("q", keyword).put("source", sourceKey)
                                .put("source_name", selected?.name.orEmpty()).put("order", orderKey)
                        }
                    }
                    AdvisoryPreferencesButton(gateway, ep, readings)
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        TextButton(onClick = { showSources = !showSources },
                            modifier = Modifier.testTag("manga_search_filters")) {
                            Text(if (showSources) "收起来源与排序" else "来源与排序")
                        }
                        Text(if (showSources) "左右滑动选来源，点搜索生效"
                             else listOfNotNull(selected?.name ?: sourceKey.ifBlank { "全部源" },
                                 mangaSearchOrders.find { it.first == orderKey && selected?.supportsOrder == true }?.second)
                                 .joinToString(" · "),
                             Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, color = WnColors.inkDim)
                        if (hits.isNotEmpty() && !loadingMore) SearchBatchButton {
                            batch = hits.map { it.shelfVersion() }
                        }
                    }
                    if (sourceError) TextButton(onClick = { sourceAttempt++ }) { Text("重新读取来源") }
                    if (showSources) {
                        Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalAlignment = Alignment.CenterVertically) {
                            WnFilterChip(selected = sourceKey.isBlank(),
                                onClick = { selectConditions("", "") }, label = "全部源",
                                modifier = Modifier.testTag("manga_src_all"))
                            for (card in sourceCards) {
                                val suffix = when {
                                    card.categoryLabel.contains("不支持") -> "不支持"
                                    card.categoryLabel.contains("降级") -> "降级"
                                    card.categoryLabel.contains("待验证") -> "待验证"
                                    card.categoryLabel.contains("已验证") -> "已验证"
                                    card.status == "unsupported" -> "缺依赖"
                                    card.status == "supported" -> "可搜索"
                                    else -> "待验证"
                                }
                                WnFilterChip(selected = sourceKey == card.key,
                                    onClick = { selectConditions(card.key, if (card.supportsOrder) orderKey else "") },
                                    label = "${card.name} · $suffix",
                                    modifier = Modifier.testTag("manga_src_${card.key}"))
                            }
                        }
                        if (selected != null) {
                            Spacer(Modifier.height(2.dp))
                            Text(
                                "移动可用性：${selected.name} · ${selected.categoryLabel.ifBlank { selected.status }} · 实测：${selected.verifyLabel}" +
                                    if (selected.status == "unsupported") "　${selected.reason}" else "",
                                style = MaterialTheme.typography.labelSmall,
                                color = if (selected.status == "unsupported") MaterialTheme.colorScheme.error
                                        else MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.testTag("manga_src_note"),
                            )
                            if (selected.supportsOrder) {
                                Spacer(Modifier.height(4.dp))
                                Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                                    horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    for ((k, label) in mangaSearchOrders) {
                                        WnFilterChip(
                                            selected = orderKey == k,
                                            onClick = { selectConditions(sourceKey, k) },
                                            label = label,
                                            modifier = Modifier.testTag("manga_order_${k.ifBlank { "default" }}"),
                                        )
                                    }
                                }
                            }
                        }
                    }
                    if (searching) {
                        SearchStatusText(if (streamTotal > 0) "已返回 $streamDone/$streamTotal 个源 · 已显示 ${hits.size} 条"
                            else "正在查询漫画源…", if (streamTotal > 0) Modifier.testTag("manga_search_progress") else Modifier)
                        if (errorsText.isNotBlank()) SearchStatusText("部分来源未返回，正在等待其余来源。",
                            Modifier.testTag("manga_search_errors_live"))
                    }
                    if (msg.isNotBlank() && failure.isBlank()) SearchStatusText(msg)
                    if (searched || interrupted) {
                        SearchStatusText(buildString {
                            append("第 $page 页 · ${hits.size} 部")
                            if (keyword.trim() != submitted) append(" · 「$submitted」")
                            if (sourceKey.isNotBlank()) append(" · 源：${selected?.name ?: sourceKey}")
                            if (streamTotal > 0) append("（$streamDone/$streamTotal 个源已返回）")
                            if (streamCached) append(" · 缓存")
                        }, Modifier.testTag("manga_search_summary"))
                        if (!loadingMore) {
                            SearchRecovery("manga", empty = hits.isEmpty(), offline = meta.networkDown,
                                partial = meta.partial || details.isNotBlank() || streamDone < streamTotal,
                                interrupted = interrupted, failure = failure, details = details,
                                retry = { doSearch(retryPage, submitted) }) {
                                TextButton(onClick = { runSelfCheck() }, enabled = !selfCheckBusy,
                                    modifier = Modifier.testTag("manga_search_selfcheck")) {
                                    Text(if (selfCheckBusy) "自检中…" else "运行漫画源自检")
                                }
                            }
                            if (selfCheckMsg.isNotBlank()) SearchSelfCheckReport(
                                if (checkingBeforeRestore && !selfCheckBusy) "自检已中断，可重新运行。" else selfCheckMsg)
                        }
                        if (hits.isNotEmpty()) {
                            // **网页端同款分页**（0.67.0）：◀ 上一页 + 页码 + 下一页 ▶。
                            // 页码窗口只往后延伸一页（源站不给 total，更远的页数无从得知），
                            // 用「…」表示"还有/更早还有" —— 与网页端 `updatePager()` 同一套规则。
                            // 放在列表上方：懒加载列表里的离屏项在测试里不可点。
                            Spacer(Modifier.height(6.dp))
                            val busy = loadingMore || searching
                            val start = maxOf(1, page - 2)
                            val end = if (meta.hasMore) page + 1 else page
                            Row(verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                modifier = Modifier.horizontalScroll(rememberScrollState())
                                    .testTag("manga_search_pager")) {
                                IconButton(
                                    onClick = { doSearch(page - 1, submitted) },
                                    enabled = !busy && page > 1,
                                    modifier = Modifier.defaultMinSize(48.dp, 48.dp)
                                        .testTag("manga_search_prev"),
                                ) {
                                    Icon(
                                        Icons.AutoMirrored.Filled.KeyboardArrowLeft,
                                        contentDescription = "上一页",
                                        tint = if (!busy && page > 1) WnColors.accent
                                               else WnColors.inkDim,
                                    )
                                }
                                if (start > 1) {
                                    PagerNum(1, page, busy) { doSearch(it, submitted) }
                                    Text("…", color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                for (p in start..end) {
                                    PagerNum(p, page, busy) { doSearch(it, submitted) }
                                }
                                if (meta.hasMore) {
                                    Text("…", color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                IconButton(
                                    onClick = { doSearch(page + 1, submitted) },
                                    enabled = !busy && meta.hasMore,
                                    modifier = Modifier.defaultMinSize(48.dp, 48.dp)
                                        .testTag("manga_search_next"),
                                ) {
                                    if (loadingMore) {
                                        CircularProgressIndicator(
                                            modifier = Modifier.size(18.dp),
                                            strokeWidth = 2.dp,
                                            color = WnColors.accent,
                                        )
                                    } else {
                                        Icon(
                                            Icons.AutoMirrored.Filled.KeyboardArrowRight,
                                            contentDescription = "下一页",
                                            tint = if (!busy && meta.hasMore) WnColors.accent
                                                   else WnColors.inkDim,
                                        )
                                    }
                                }
                                if (loadingMore) {
                                    Text("加载中…",
                                         style = MaterialTheme.typography.labelSmall,
                                         color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                                if (!meta.hasMore) {
                                    Text("已到最后一页",
                                         style = MaterialTheme.typography.labelSmall,
                                         color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                            }
                        }
                    }
                }
            }
            items(hits, key = { it.source + ":" + it.comicId }) { h ->
                val version = remember(h) { h.shelfVersion() }
                WnHairlineCard(modifier = Modifier.testTag("manga_result_card").discoveryClicks(
                    onClick = { onOpen(Dest.MangaDetail(h.source, h.comicId)) },
                    onLongClick = { actions.open(listOf(version)) },
                )) {
                    Row(Modifier.padding(WnSpace.md)) {
                        if (h.cover.isNotBlank()) {
                            WnCoverImage(
                                url = remoteCoverUrl(ep, h.source, h.cover),
                                contentDescription = null,
                                loader = loader,
                                modifier = Modifier.width(64.dp).aspectRatio(0.72f),
                            )
                            Spacer(Modifier.width(WnSpace.md))
                        }
                        Column(Modifier.weight(1f)) {
                            Text(h.title.ifBlank { "（无标题）" },
                                 style = MaterialTheme.typography.bodyMedium,
                                 fontWeight = FontWeight.Medium,
                                 maxLines = 2, overflow = TextOverflow.Ellipsis)
                            Spacer(Modifier.height(WnSpace.xs))
                            Text(
                                listOfNotNull(
                                    h.author.takeIf { it.isNotBlank() },
                                    h.sourceName.ifBlank { h.source },
                                ).joinToString(" · "),
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1, overflow = TextOverflow.Ellipsis,
                            )
                            AdvisoryStatus(readings, h.advisoryWork())
                            actions.Feedback(version)
                            if (h.tags.isNotEmpty()) {
                                Text(h.tags.take(4).joinToString(" / "),
                                     style = MaterialTheme.typography.labelSmall,
                                     color = MaterialTheme.colorScheme.onSurfaceVariant,
                                     maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                        }
                        TextButton(onClick = { onOpen(Dest.Shelves(shelfManga(h.title, h.source, h.comicId,
                            local = false, author = h.author, tags = h.tags))) }) { Text("分组") }
                    }
                }
            }
        }
    }
}

/**
 * 页码按钮（网页端 `.pager-num` 的同款）：当前页高亮，点击跳到该页。
 * 抽出来是为了让 testTag 稳定（`manga_search_page_<n>`），验收可以直接点具体页码。
 */
@Composable
private fun PagerNum(p: Int, current: Int, busy: Boolean, onClick: (Int) -> Unit) {
    val active = p == current
    OutlinedButton(
        onClick = { onClick(p) },
        enabled = !busy && !active,
        modifier = Modifier.semantics { contentDescription = if (active) "当前第 $p 页" else "第 $p 页" }
            .testTag("manga_search_page_$p"),
        shape = WnChipShape,
        contentPadding = PaddingValues(horizontal = 10.dp, vertical = 2.dp),
        border = BorderStroke(1.dp, if (active) WnColors.accent else WnColors.line),
        colors = ButtonDefaults.outlinedButtonColors(
            containerColor = if (active) WnColors.accent else Color.Transparent,
            contentColor = if (active) WnColors.onAccent else WnColors.ink,
            disabledContainerColor = if (active) WnColors.accent else Color.Transparent,
            disabledContentColor = if (active) WnColors.onAccent else WnColors.inkDim,
        ),
    ) {
        Text(
            p.toString(),
            style = MaterialTheme.typography.labelSmall,
            fontWeight = if (active) FontWeight.Bold else FontWeight.Normal,
        )
    }
}
