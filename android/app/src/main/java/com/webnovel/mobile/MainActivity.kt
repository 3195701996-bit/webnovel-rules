@file:OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)

package com.webnovel.mobile

import android.annotation.SuppressLint
import android.content.Intent
import android.graphics.Bitmap
import android.net.Uri
import android.os.Bundle
import android.util.Log
import android.webkit.CookieManager
import android.webkit.SslErrorHandler
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.MenuBook
import androidx.compose.material.icons.filled.ErrorOutline
import androidx.compose.material3.*
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.saveable.listSaver
import androidx.compose.runtime.snapshots.SnapshotStateList
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.flowWithLifecycle
import coil.ImageLoader
import coil.compose.AsyncImage
import coil.compose.SubcomposeAsyncImage
import coil.request.ImageRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.firstOrNull
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlin.coroutines.resume
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit
import java.util.UUID
import org.json.JSONObject

/**
 * 阅读器主界面（原生 Compose）。
 *
 * 设计依据（《手机独立服务器 APK 规划》与《阶段 C 诊断与阅读器改造建议》）：
 * - 首页是**书架**，不是调试控制台；用户不需要点"启动服务"。
 * - 导航：书架 / 浏览 / 下载 / 设置；详情、阅读、浏览、搜索全部原生
 *   WebView，仅回环），原生详情/阅读页后续替换。
 * - 引擎启停/端口/认证/重连/超时全部由 EngineGateway 承担，界面只渲染
 *   loading / ready / error+重试（不再黑屏、不再打印运行对象）。
 */
class MainActivity : ReaderLockActivity() {
    private lateinit var gateway: EngineGateway

    private var pendingShortcut by mutableStateOf<ReaderShortcutRequest?>(null)

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        // Keep this Activity's original launch identity. Warm actions are one-shot commands
        // carried by pendingShortcut (also saved while the engine is starting).
        if (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY == 0) {
            ReaderShortcutRequest.fromIntent(intent)?.let { pendingShortcut = it }
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("pending_reader_shortcut", pendingShortcut?.action)
        outState.putString(RecentReadingWidget.ANCHOR, pendingShortcut?.anchor)
    }

    override fun onDestroy() {
        super.onDestroy()
        if (::gateway.isInitialized) gateway.close()
    }


    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        pendingShortcut = when {
            savedInstanceState != null -> ReaderShortcutRequest.from(savedInstanceState.getString("pending_reader_shortcut"),
                savedInstanceState.getString(RecentReadingWidget.ANCHOR))
            intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0 -> null
            else -> ReaderShortcutRequest.fromIntent(intent)
        }
    }

    override fun onReaderReady(savedInstanceState: Bundle?) {
        // The engine foreground service can outlive this Activity. A user relaunching
        // the app must still get one fresh favorite-update check even if the Python
        // engine instance is unchanged. Rotation/restoration carries saved state and
        // must not clear the per-launch guard or trigger another sweep.
        if (savedInstanceState == null) MangaFavoriteStartupCheck.beginAppLaunch()
        gateway = EngineGateway(applicationContext)
        // 前台服务先行：引擎不依赖界面是否成功渲染
        gateway.startEngineService()
        readerContent {
            MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                LaunchedEffect(Unit) { publishReaderShortcuts(applicationContext) }
                ReaderApp(gateway, pendingShortcut) { request ->
                    if (pendingShortcut === request) pendingShortcut = null
                }
            }
        }
    }
}

// ── 顶层：引擎状态机 ─────────────────────────────────────────

@Composable
internal fun ReaderApp(gateway: EngineGateway, shortcut: ReaderShortcutRequest? = null,
                       onShortcutHandled: (ReaderShortcutRequest) -> Unit = {}) {
    var engine by remember { mutableStateOf<EngineState>(EngineState.Starting) }
    var stage by remember { mutableStateOf("正在启动本机引擎") }
    val scope = rememberCoroutineScope()

    fun reconnect() {
        engine = EngineState.Starting
        stage = "正在重新连接引擎"
        scope.launch { engine = gateway.reconnectFromUi { stage = it } }
    }

    LaunchedEffect(gateway) {
        gateway.engineChanges.collect { engine = it }
    }
    LaunchedEffect(Unit) {
        engine = try {
            when (gateway.interruptions()?.value) {
                "fgs_timeout" -> gateway.reconnectFromUi { stage = it }
                "user_notification" -> gateway.stoppedFromNotification()
                else -> gateway.connect { stage = it }
            }
        } catch (c: kotlinx.coroutines.CancellationException) { engine }
    }

    // 方向基线 §5.4：主框架**不再**只在 ready 时出现——否则错误页承诺的
    // "已下载内容仍可离线阅读"根本进不去。现在始终渲染外壳，未就绪时给横幅，
    // 书架退化为本地只读索引（离线可读已下载内容）。
    val context = LocalContext.current.applicationContext
    LaunchedEffect(context) {
        try { AutoBackups.rearm(context) }
        catch (e: kotlinx.coroutines.CancellationException) { throw e }
        catch (e: Exception) { Log.w("AutoBackup", "无法恢复系统备份计划", e) }
    }
    val endpoint = (engine as? EngineState.Ready)?.endpoint
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    LaunchedEffect(gateway, engine, lifecycle) {
        // 首次启动时快速退到后台也可能在界面拿到端点前超时。
        if (endpoint == null && (engine as? EngineState.Failed)?.stage != "interrupted")
            return@LaunchedEffect
        // stopSelf 后仍可持有原绑定。只在界面可交互时恢复超时的会话，用户主动停止则等待重试。
        val reason = gateway.interruptions()?.flowWithLifecycle(lifecycle, Lifecycle.State.RESUMED)
            ?.firstOrNull { it != null } ?: return@LaunchedEffect
        if (gateway.currentEndpoint() !== endpoint) return@LaunchedEffect
        if (reason == "fgs_timeout") {
            val next = gateway.reconnectFromUi()
            if (next != EngineState.Idle) engine = next
        } else {
            engine = gateway.stoppedFromNotification()
        }
    }
    LaunchedEffect(endpoint) {
        if (endpoint != null) {
            try {
                val reply = gateway.httpText(endpoint.port, FAVORITE_PLAN)
                if (reply.ok) FavoriteScheduleWake.reconcile(context, JSONObject(reply.body))
            } catch (e: kotlinx.coroutines.CancellationException) { throw e }
            catch (e: Exception) { Log.w("FavoriteSchedule", "无法登记检查计划", e) }
        }
    }
    AppShell(gateway, engine, stage, onRetry = { reconnect() }, shortcut = shortcut,
        onShortcutHandled = onShortcutHandled)
}

/**
 * 应用外壳：把"引擎状态"当成一个**可降级**的输入，而不是"能不能进 App"的开关。
 * 拆成独立 composable 也便于验收用例直接以 Failed 状态渲染（不需要真的把引擎弄挂）。
 */
@Composable
internal fun AppShell(
    gateway: EngineGateway,
    engine: EngineState,
    stage: String,
    onRetry: () -> Unit,
    shortcut: ReaderShortcutRequest? = null,
    onShortcutHandled: (ReaderShortcutRequest) -> Unit = {},
) {
    val failed = engine as? EngineState.Failed
    val ready = engine as? EngineState.Ready
    var showDiag by remember { mutableStateOf(false) }

    if (failed != null && showDiag && shortcut == null) {
        // 诊断页不依赖引擎：直接展示本地信息，返回回到外壳
        BackHandler { showDiag = false }
        EngineError(failed, onRetry = { showDiag = false; onRetry() },
            onClose = { showDiag = false })
        return
    }
    // 启动中（Idle/Starting）如实显示"正在启动"，**不能**复用失败态的界面：
    // 正常启动时挂一条"本机引擎未就绪 + 重试"会把用户吓一跳，也让"未就绪"
    // 这句话失去意义（实测把冷启动验收用例都带崩了：它断言启动成功后不该出现该文案）。
    // 只有真的 Failed 才降级到"横幅 + 离线书架"。
    if (failed == null && ready == null) {
        EngineLoading(stage)
        return
    }
    HomeScaffold(
        gateway = gateway,
        ep = (engine as? EngineState.Ready)?.endpoint,
        engineStage = if (failed != null) failed.stage else stage,
        engineDetail = failed?.detail ?: "",
        onRetry = onRetry,
        onDiag = { showDiag = true },
        shortcut = shortcut,
        onShortcutHandled = { showDiag = false; onShortcutHandled(it) },
    )
}

@Composable
private fun EngineLoading(stage: String) = Surface(Modifier.fillMaxSize()) {
    Column(Modifier.fillMaxSize(), Arrangement.Center, Alignment.CenterHorizontally) {
        Icon(
            Icons.AutoMirrored.Filled.MenuBook,
            contentDescription = null,
            tint = WnColors.inkDim,
            modifier = Modifier.size(56.dp),
        )
        Spacer(Modifier.height(WnSpace.lg))
        CircularProgressIndicator()
        Spacer(Modifier.height(WnSpace.lg))
        Text(stage, style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurface)
        Spacer(Modifier.height(WnSpace.xs))
        Text("首次启动需要解包内置引擎，可能需要十几秒",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/**
 * 引擎未就绪：**这里必须能自诊断**。
 *
 * 过去文案写"若持续失败，请在设置 → 诊断查看详情"——可引擎没起来时主框架
 * 根本不显示，设置页进不去，等于指了一个到不了的地方（方向基线 §5.4）。
 * 现在把诊断信息直接摊在这一页：阶段、原始错误、本机引擎自检要点。
 */
@Composable
private fun EngineError(st: EngineState.Failed, onRetry: () -> Unit,
                        onClose: (() -> Unit)? = null) {
    var showDiag by remember { mutableStateOf(onClose == null) }
    Surface(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().padding(WnSpace.xl)
                   .verticalScroll(rememberScrollState())) {
            Spacer(Modifier.height(WnSpace.xxl))
            Icon(
                Icons.Filled.ErrorOutline,
                contentDescription = null,
                tint = WnColors.danger,
                modifier = Modifier.size(48.dp),
            )
            Spacer(Modifier.height(WnSpace.md))
            Text("本机引擎未就绪", style = MaterialTheme.typography.titleMedium,
                color = MaterialTheme.colorScheme.error)
            Spacer(Modifier.height(WnSpace.sm))
            Text("阶段：${st.stage}", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurface)
            Text(st.detail, style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            Spacer(Modifier.height(WnSpace.lg))
            Row(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                Button(onClick = onRetry) { Text("重试") }
                if (onClose != null) {
                    OutlinedButton(onClick = onClose,
                        modifier = Modifier.testTag("engine_error_close")) { Text("返回书架") }
                } else {
                    OutlinedButton(onClick = { showDiag = !showDiag },
                        modifier = Modifier.testTag("engine_error_diag")) {
                        Text(if (showDiag) "收起诊断" else "诊断信息")
                    }
                }
            }
            if (showDiag) {
                Spacer(Modifier.height(WnSpace.md))
                Text(EngineDiagnostics.text(st), style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Spacer(Modifier.height(WnSpace.md))
            Text("下载/已下载内容与书源配置都在应用私有目录里，重试不会清数据；" +
                "首启解包通常需要十几秒，请先重试一次。",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

// ── 主框架：四个页签 + 阅读器页面 ────────────────────────────

/** 导航目的地：核心流程全部原生（详情/搜索/阅读/浏览/下载）。
 *
 *  Web 只保留给"高级诊断"，不是任何核心流程的落点——空书架、搜索、
 *  详情、阅读、浏览一律走原生目的地（方向基线 §6.3）。 */
internal sealed interface Dest {
    data class Audio(val id: String) : Dest
    data class Detail(val key: String, val localCatalog: Boolean = false) : Dest
    data class Novel(val key: String, val index: Int, val pct: Int, val url: String = "",
                     val sessionId: String = UUID.randomUUID().toString(), val localCatalog: Boolean = false, val reread: Boolean = false) : Dest
    data class MangaDetail(val source: String, val comicId: String,
                           val localCatalog: Boolean = false) : Dest
    data class Manga(val source: String, val comicId: String, val index: Int,
                     val page: Int,
                     /**
                      * 落点是否**精确**（服务端按章节身份解析的结果，0.64.0）。
                      * false = 目录变了、只能近似定位：阅读器此时**不得**用自动
                      * 保存覆盖用户的阅读记录，否则"上次读到第47话"会被写成第1话。
                      */
                     val trusted: Boolean = true,
                     /** 服务端给出的定位说明（目录变化时向用户解释） */
                     val note: String = "",
                     /**
                      * 上次读到的那一话的**身份**（章节 id + 章名）。阅读器会拿它
                      * 在自己取到的章节列表里再定位一次——两份列表可能不同（详情页
                      * 走下载缓存、阅读器走最新详情），只传下标会指到别的一话。
                      */
                     val startChapterId: String = "",
                     val startLabel: String = "",
                     val localCatalog: Boolean = false,
                     /** A fresh identity for each explicit reader launch prevents stale
                      * SaveableStateHolder state from overriding the selected chapter. */
                     val sessionId: String = UUID.randomUUID().toString(),
                     val requireChapterId: Boolean = false, val reread: Boolean = false) : Dest
    data object Explore : Dest
    data class HomeLibraries(val connection: String = "", val connectionName: String = "",
                             val library: String = "", val libraryName: String = "",
                             val series: String = "", val seriesName: String = "") : Dest
    data object MangaSources : Dest
    data object MangaDiagnostics : Dest
    data class MangaSource(val key: String, val name: String) : Dest
    data object ReaderPrefs : Dest
    data object ReadingGoal : Dest
    data object ReadingStats : Dest
    data object History : Dest
    data object MangaInbox : Dest
    data class ReadingStatus(val itemJson: String = "") : Dest
    data class Shelves(val itemJson: String = "", val groupId: String = "") : Dest
    data class EditionLinks(val itemJson: String) : Dest
    data class ShelfSearch(val groupJson: String = "") : Dest
    data class MindMap(val key: String) : Dest
    data object ShelfReadText : Dest
    data object Vocabulary : Dest
    data object ExcerptTopics : Dest
    data class TopicOriginal(val key: String, val id: String, val revision: String) : Dest
    data object ShortChapters : Dest
    data class ShortChapter(val key: String, val index: Int, val url: String, val minutes: Int) : Dest
    data object DiscoveryFeed : Dest
    data object Rss : Dest
    data object SourceGroups : Dest
    data object SavedSearches : Dest
    data class ReplaySearch(val query: String) : Dest
    data object NovelSearch : Dest
    /** 漫画搜索：可带预置源/排序（从单源页"在此源搜索"进来时用） */
    data class MangaSearch(val sourceKey: String = "", val order: String = "",
                         val presetKeyword: String = "") : Dest
    data class OfflineNovel(val key: String, val index: Int,
                            val row: OfflineStore.OfflineNovelRow? = null, val pct: Int = 0,
                            val sessionId: String = "", val reread: Boolean = false) : Dest
    data class OfflineManga(val source: String, val comicId: String,
                            val chapterId: String? = null, val page: Int = 1,
                            val sessionId: String = "", val reread: Boolean = false) : Dest
    data class SourceRules(val uid: String) : Dest
    data object Sources : Dest
    data object Storage : Dest
    data object LibraryDuplicates : Dest
    data object AutoTagRules : Dest
    data object Backup : Dest
    data class Web(val path: String, val title: String) : Dest
}

/**
 * 目的地 → 稳定的状态 key（P0-E）。
 *
 * 同一类页面共用一个 key，返回时才能恢复；不同条目（不同书/不同源）分开，
 * 避免 A 书的状态被 B 书复用。核心流程的 key 只取"页面身份"，不含页码/查询词——
 * 那些本身就是要被恢复的状态。
 */
internal fun destKey(d: Dest): String = when (d) {
    is Dest.Audio -> "Audiobook:${d.id}"
    is PrivateReading -> "Private:" + destKey(d.reader)
    is Dest.Detail -> if (d.localCatalog) "LocalDetail:${d.key}" else "Detail:${d.key}"
    is Dest.Novel -> "Novel:${d.key}:${d.sessionId}"
    is Dest.MangaDetail -> "MangaDetail:${d.source}:${d.comicId}:${d.localCatalog}"
    // 每次明确选章都是一个新的导航意图；若共享 reader key，SaveableStateHolder
    // 会把上次章节恢复回来，覆盖用户刚从目录点选的章节。
    is Dest.Manga -> "Manga:${d.source}:${d.comicId}:${d.localCatalog}:${d.startChapterId}:${d.index}:${d.sessionId}"
    Dest.Explore -> "Explore"
    is Dest.HomeLibraries -> "HomeLibraries:${d.connection}:${d.library}:${d.series}"
    Dest.MangaSources -> "MangaSources"
    Dest.MangaDiagnostics -> "MangaDiagnostics"
    is Dest.MangaSource -> "MangaSource:${d.key}"
    Dest.ReaderPrefs -> "ReaderPrefs"
    Dest.ReadingGoal -> "ReadingGoal"
    Dest.ReadingStats -> "ReadingStats"
    Dest.History -> "History"
    Dest.MangaInbox -> "MangaInbox"
    is Dest.ReadingStatus -> "ReadingStatus:" + d.itemJson
    is Dest.Shelves -> if (d.groupId.isEmpty()) "Shelves:" + d.itemJson else "ShelfGroup:" + d.groupId
    is ReadListPage -> "ReadList:" + d.id
    is MergedMangaCatalog -> encodeDest(d)
    is BookActivityPage -> encodeDest(d)
    is ReadListVolume -> encodeDest(d)
    is Dest.EditionLinks -> "EditionLinks:" + d.itemJson
    is Dest.ShelfSearch -> "ShelfSearch:" + d.groupJson
    is Dest.MindMap -> encodeDest(d)
    Dest.ShelfReadText -> "ShelfReadText"
    Dest.Vocabulary -> "Vocabulary"
    Dest.ExcerptTopics -> "ExcerptTopics"
    is Dest.TopicOriginal -> encodeDest(d)
    Dest.ShortChapters -> "ShortChapters"
    is Dest.ShortChapter -> encodeDest(d)
    Dest.DiscoveryFeed -> "DiscoveryFeed"
    Dest.Rss -> "Rss"
    Dest.SourceGroups -> "SourceGroups"
    Dest.SavedSearches -> "SavedSearches"
    is Dest.ReplaySearch -> "ReplaySearch:" + d.query
    Dest.NovelSearch -> "NovelSearch"
    is Dest.MangaSearch -> "MangaSearch:${d.sourceKey}:${d.order}:${d.presetKeyword}"
    is Dest.OfflineNovel -> "OfflineNovel:${d.key}" + if (d.reread) ":${d.sessionId}" else ""
    is Dest.OfflineManga -> "OfflineManga:${d.source}:${d.comicId}" + if (d.reread) ":${d.sessionId}" else ""
    is Dest.SourceRules -> "SourceRules:${d.uid}"
    Dest.Sources -> "Sources"
    Dest.Storage -> "Storage"
    Dest.LibraryDuplicates -> "LibraryDuplicates"
    Dest.AutoTagRules -> "AutoTagRules"
    Dest.Backup -> "Backup"
    is Dest.Web -> "Web:${d.path}"
}

/** Persist the navigation stack through Activity recreation and process restoration. */
internal fun encodeDest(dest: Dest): String {
    val value = JSONObject()
    when (dest) {
        is Dest.Audio -> value.put("type", "audiobook").put("id", dest.id)
        is PrivateReading -> value.put("type", "private_reading").put("reader", encodeDest(dest.reader))
        is MergedMangaCatalog -> value.put("type", "merged_manga").put("source", dest.source)
            .put("key", dest.key).put("local", dest.local)
        is BookActivityPage -> value.put("type", "book_activity").put("kind", dest.book.kind)
            .put("key", dest.book.key).put("source", dest.book.source).put("title", dest.title)
        is Dest.Detail -> value.put("type", "detail").put("key", dest.key).put("local", dest.localCatalog)
        is Dest.Novel -> value.put("type", "novel").put("key", dest.key).put("local", dest.localCatalog)
            .put("index", dest.index).put("pct", dest.pct).put("url", dest.url).put("session_id", dest.sessionId).put("reread", dest.reread)
        is Dest.MangaDetail -> value.put("type", "manga_detail").put("source", dest.source)
            .put("comic", dest.comicId).put("local", dest.localCatalog)
        is Dest.Manga -> value.put("type", "manga").put("source", dest.source)
            .put("comic", dest.comicId).put("index", dest.index).put("page", dest.page)
            .put("trusted", dest.trusted).put("note", dest.note)
            .put("chapter_id", dest.startChapterId).put("label", dest.startLabel)
            .put("local", dest.localCatalog).put("session_id", dest.sessionId)
            .put("require_chapter_id", dest.requireChapterId).put("reread", dest.reread)
        Dest.Explore -> value.put("type", "explore")
        is Dest.HomeLibraries -> value.put("type", "home_libraries").put("connection", dest.connection)
            .put("connection_name", dest.connectionName).put("library", dest.library).put("library_name", dest.libraryName)
            .put("series", dest.series).put("series_name", dest.seriesName)
        Dest.MangaSources -> value.put("type", "manga_sources")
        Dest.MangaDiagnostics -> value.put("type", "manga_diagnostics")
        is Dest.MangaSource -> value.put("type", "manga_source").put("key", dest.key)
            .put("name", dest.name)
        Dest.ReaderPrefs -> value.put("type", "reader_prefs")
        Dest.ReadingGoal -> value.put("type", "reading_goal")
        Dest.ReadingStats -> value.put("type", "reading_stats")
        Dest.History -> value.put("type", "history")
        Dest.MangaInbox -> value.put("type", "manga_inbox")
        is Dest.ReadingStatus -> value.put("type", "reading_status").put("item", dest.itemJson)
        is Dest.Shelves -> value.put("type", "shelves").put("item", dest.itemJson).put("group", dest.groupId)
        is ReadListPage -> value.put("type", "read_list").put("id", dest.id)
        is ReadListVolume -> value.put("type", "read_list_volume").put("list", dest.listId)
            .put("entry", dest.entryId).put("target", dest.target.json())
        is Dest.EditionLinks -> value.put("type", "edition_links").put("item", dest.itemJson)
        is Dest.ShelfSearch -> value.put("type", "shelf_search").put("group", dest.groupJson)
        is Dest.MindMap -> value.put("type", "mind_map").put("key", dest.key)
        Dest.ShelfReadText -> value.put("type", "shelf_read_text")
        Dest.Vocabulary -> value.put("type", "vocabulary")
        Dest.ExcerptTopics -> value.put("type", "excerpt_topics")
        is Dest.TopicOriginal -> value.put("type", "topic_original").put("key", dest.key).put("id", dest.id).put("revision", dest.revision)
        Dest.ShortChapters -> value.put("type", "short_chapters")
        is Dest.ShortChapter -> value.put("type", "short_chapter").put("key", dest.key)
            .put("index", dest.index).put("url", dest.url).put("minutes", dest.minutes)
        Dest.DiscoveryFeed -> value.put("type", "discovery_feed")
        Dest.Rss -> value.put("type", "rss")
        Dest.SourceGroups -> value.put("type", "source_groups")
        Dest.SavedSearches -> value.put("type", "saved_searches")
        is Dest.ReplaySearch -> value.put("type", "replay_search").put("query", dest.query)
        Dest.NovelSearch -> value.put("type", "novel_search")
        is Dest.MangaSearch -> value.put("type", "manga_search").put("source", dest.sourceKey)
            .put("order", dest.order).put("keyword", dest.presetKeyword)
        is Dest.OfflineNovel -> value.put("type", "offline_novel").put("key", dest.key)
            .put("index", dest.index).put("url", dest.row?.url).put("title", dest.row?.title).put("pct", dest.pct)
            .put("session_id", dest.sessionId).put("reread", dest.reread)
        is Dest.OfflineManga -> value.put("type", "offline_manga").put("source", dest.source)
            .put("comic", dest.comicId).put("chapter", dest.chapterId).put("page", dest.page).put("session_id", dest.sessionId).put("reread", dest.reread)
        is Dest.SourceRules -> value.put("type", "source_rules").put("uid", dest.uid)
        Dest.Sources -> value.put("type", "sources")
        Dest.Storage -> value.put("type", "storage")
        Dest.LibraryDuplicates -> value.put("type", "library_duplicates")
        Dest.AutoTagRules -> value.put("type", "auto_tag_rules")
        Dest.Backup -> value.put("type", "backup")
        is Dest.Web -> value.put("type", "web").put("path", dest.path).put("title", dest.title)
    }
    return value.toString()
}

internal fun decodeDest(encoded: String): Dest? = runCatching {
    val value = JSONObject(encoded)
    fun session() = value.optString("session_id").ifBlank { UUID.randomUUID().toString() }
    when (value.getString("type")) {
        "audiobook" -> Dest.Audio(value.getString("id").also { require(it.matches(Regex("[0-9a-f]{64}"))) })
        "private_reading" -> PrivateReading(requireNotNull(decodeDest(value.getString("reader"))))
        "book_activity" -> BookActivityPage(ActivityBook(value.getString("kind"), value.getString("key"),
            value.optString("source")), value.getString("title"))
        "detail" -> Dest.Detail(value.getString("key"), value.optBoolean("local"))
        "novel" -> Dest.Novel(value.getString("key"), value.getInt("index"), value.getInt("pct"),
            value.optString("url"), session(), value.optBoolean("local"), value.optBoolean("reread"))
        "manga_detail" -> Dest.MangaDetail(value.getString("source"), value.getString("comic"),
            value.optBoolean("local"))
        "manga" -> Dest.Manga(value.getString("source"), value.getString("comic"),
            value.getInt("index"), value.getInt("page"), value.optBoolean("trusted", true),
            value.optString("note"), value.optString("chapter_id"), value.optString("label"),
            value.optBoolean("local"),
            session(), value.optBoolean("require_chapter_id"), value.optBoolean("reread"))
        "explore" -> Dest.Explore
        "home_libraries" -> Dest.HomeLibraries(value.optString("connection"), value.optString("connection_name"),
            value.optString("library"), value.optString("library_name"), value.optString("series"), value.optString("series_name"))
        "manga_sources" -> Dest.MangaSources
        "manga_diagnostics" -> Dest.MangaDiagnostics
        "manga_source" -> Dest.MangaSource(value.getString("key"), value.getString("name"))
        "merged_manga" -> MergedMangaCatalog(value.getString("source"), value.getString("key"), value.getBoolean("local"))
        "reader_prefs" -> Dest.ReaderPrefs
        "reading_goal" -> Dest.ReadingGoal
        "reading_stats" -> Dest.ReadingStats
        "history" -> Dest.History
        "manga_inbox" -> Dest.MangaInbox
        "reading_status" -> Dest.ReadingStatus(value.optString("item"))
        "shelves" -> Dest.Shelves(value.optString("item"), value.optString("group"))
        "read_list" -> ReadListPage(value.getString("id"))
        "read_list_volume" -> ReadListVolume(value.getString("list"), value.getString("entry"),
            ListBookTarget.from(value.getJSONObject("target")))
        "edition_links" -> Dest.EditionLinks(value.getString("item"))
        "shelf_search" -> Dest.ShelfSearch(value.optString("group"))
        "mind_map" -> Dest.MindMap(value.getString("key"))
        "shelf_read_text" -> Dest.ShelfReadText
        "vocabulary" -> Dest.Vocabulary
        "excerpt_topics" -> Dest.ExcerptTopics
        "topic_original" -> Dest.TopicOriginal(value.getString("key"), value.getString("id"), value.getString("revision"))
        "short_chapters" -> Dest.ShortChapters
        "short_chapter" -> Dest.ShortChapter(value.getString("key"), value.getInt("index"),
            value.getString("url"), value.getInt("minutes")).takeIf {
                it.key.isNotBlank() && it.index > 0 && it.url.isNotBlank() && it.minutes in 1..1440
            }
        "discovery_feed" -> Dest.DiscoveryFeed
        "rss" -> Dest.Rss
        "source_groups" -> Dest.SourceGroups
        "saved_searches" -> Dest.SavedSearches
        "replay_search" -> Dest.ReplaySearch(value.getString("query"))
        "novel_search" -> Dest.NovelSearch
        "manga_search" -> Dest.MangaSearch(value.optString("source"), value.optString("order"),
            value.optString("keyword"))
        "offline_novel" -> Dest.OfflineNovel(value.getString("key"), value.getInt("index"),
            if (value.has("url")) OfflineStore.OfflineNovelRow(value.getInt("index"), value.getString("url"),
                value.optString("title")) else null, value.optInt("pct"), value.optString("session_id"), value.optBoolean("reread"))
        "offline_manga" -> Dest.OfflineManga(value.getString("source"), value.getString("comic"),
            value.opt("chapter") as? String, value.optInt("page", 1), value.optString("session_id"), value.optBoolean("reread"))
        "source_rules" -> Dest.SourceRules(value.getString("uid"))
        "sources" -> Dest.Sources
        "storage" -> Dest.Storage
        "library_duplicates" -> Dest.LibraryDuplicates
        "auto_tag_rules" -> Dest.AutoTagRules
        "backup" -> Dest.Backup
        "web" -> Dest.Web(value.getString("path"), value.getString("title"))
        else -> null
    }
}.getOrNull()

private val DestStackSaver = listSaver<SnapshotStateList<Dest>, String>(
    save = { stack -> stack.map(::encodeDest) },
    restore = { encoded -> mutableStateListOf<Dest>().apply {
        encoded.mapNotNullTo(this, ::decodeDest)
    } },
)

@Composable
private fun HomeScaffold(
    gateway: EngineGateway,
    ep: EngineEndpoint?,
    engineStage: String = "",
    engineDetail: String = "",
    onRetry: () -> Unit = {},
    onDiag: () -> Unit = {},
    shortcut: ReaderShortcutRequest? = null,
    onShortcutHandled: (ReaderShortcutRequest) -> Unit = {},
) {
    var tab by rememberSaveable { mutableIntStateOf(0) }
    val context = LocalContext.current
    val readingPages = remember(context) { ReadingPages(context) }
    val stack = rememberSaveable(saver = DestStackSaver) {
        mutableStateListOf<Dest>().also { routes -> readingPages.launchPage(context)?.let(routes::add) }
    }
    var shelfImportsOpen by rememberSaveable { mutableStateOf(false) }
    var pageListOpen by remember { mutableStateOf(false) }
    val foreground = stack.lastOrNull()
    DisposableEffect(foreground) {
        readingPages.enter(foreground)
        onDispose { }
    }
    LaunchedEffect(gateway, ep) {
        if (ep != null) ExcerptVault.changes.collect {
            try { ExcerptVault.sync(context, gateway, ep.port) }
            catch (e: kotlinx.coroutines.CancellationException) { throw e }
            catch (_: Exception) { /* The vault screen exposes retry and storage errors. */ }
        }
    }
    LaunchedEffect(gateway, ep) {
        if (ep != null) BookSessionQueue.get(context).deliver(gateway, ep.port)
    }
    LaunchedEffect(gateway, ep) {
        if (ep != null) ReadingIntervals.get(context).deliver(gateway, ep.port)
    }
    LaunchedEffect(gateway, ep) {
        if (ep != null) {
            val progress = HomeLibraryProgress.get(context)
            progress.changes.collect { progress.handoff(gateway, ep.port) }
        }
    }
    // 离线模式也要有 loader（读本地图片文件，不需要引擎凭据）
    val loader = remember(ep) {
        engineImageLoader(context, ep)
    }
    DisposableEffect(loader) {
        onDispose { releaseEngineImageLoader(loader) }
    }
    val push: (Dest) -> Unit = { d ->
        shelfImportsOpen = false
        val returningToSubscriptions = (d == Dest.DiscoveryFeed || d == Dest.SavedSearches) &&
            stack.size > 1 && stack[stack.lastIndex - 1] == d
        if (returningToSubscriptions) stack.removeAt(stack.lastIndex) else stack.add(d.startBookSession())
    }
    val stateHolder = rememberSaveableStateHolder()
    // An edition switch can push the same manga twice. Each visit owns its catalog and tools pane.
    fun entryKey(dest: Dest, index: Int): String =
        if (dest is Dest.MangaDetail) "${destKey(dest)}:entry:$index" else destKey(dest)
    // Keep completed matches while inspecting a book, without putting a library-sized list in a Bundle.
    var duplicateReport by remember(ep, Dest.LibraryDuplicates in stack) {
        mutableStateOf<LibraryDuplicateReport?>(null)
    }
    val pop: () -> Unit = {
        if (stack.isNotEmpty()) {
            val closed = stack.removeAt(stack.lastIndex)
            if (closed is Dest.Audio || closed is PrivateReading || closed is Dest.Novel || closed is Dest.Manga || closed is Dest.MangaDetail || closed is Dest.ReplaySearch ||
                (closed is Dest.OfflineNovel && closed.row != null) ||
                (closed is Dest.OfflineManga && (closed.chapterId != null || closed.reread)) ||
                closed is Dest.SourceRules || closed is Dest.TopicOriginal || closed == Dest.ExcerptTopics || closed == Dest.Vocabulary ||
                closed == Dest.ShortChapters || closed is Dest.ShortChapter || closed == Dest.LibraryDuplicates || closed == Dest.Rss || closed is Dest.HomeLibraries ||
                closed is MergedMangaCatalog || closed is BookActivityPage || closed is ReadListPage || closed is ReadListVolume ||
                closed is Dest.EditionLinks || closed is Dest.ShelfSearch || closed == Dest.ShelfReadText || closed is Dest.MindMap ||
                (closed is Dest.Shelves && closed.groupId.isNotEmpty())) {
                stateHolder.removeState(entryKey(closed, stack.size))
            }
        }
    }

    fun switchPage(page: ReadingPage?) {
        pageListOpen = false
        stack.forEachIndexed { i, dest -> stateHolder.removeState(entryKey(dest, i)) }
        readingPages.enter(page?.dest)
        stack.clear()
        tab = 0
        if (page != null) stack.add(page.dest)
    }
    if (pageListOpen && foreground !is PrivateReading) {
        ReadingPagesDialog(readingPages, foreground?.pageBook(), switch = { page ->
            if (page.book == foreground?.pageBook()) pageListOpen = false else switchPage(page)
        }, close = { page ->
            val index = readingPages.pages.indexOf(page)
            readingPages.close(page.book)
            if (page.book == foreground?.pageBook()) {
                switchPage(readingPages.pages.getOrNull(index) ?: readingPages.pages.lastOrNull())
            }
        }, shelf = { switchPage(null) }, dismiss = { pageListOpen = false })
    }

    if (shortcut != null) {
        key(shortcut) {
            ReaderShortcutEntry(gateway, ep, shortcut) { dest ->
                if (shortcut.action == VAULT_OPEN) {
                    if (dest != null) push(dest)
                    onShortcutHandled(shortcut)
                    return@ReaderShortcutEntry
                }
                stack.forEachIndexed { i, entry -> stateHolder.removeState(entryKey(entry, i)) }
                stack.clear()
                tab = 0
                if (dest != null) {
                    stateHolder.removeState(entryKey(dest, 0))
                    stack.add(dest.startBookSession())
                }
                onShortcutHandled(shortcut)
            }
        }
        return
    }

    // 覆盖层：全部原生页面（网页只作为设置里的诊断入口）。返回手势与返回键都按栈回退。
    //
    // P0-E：每个目的地用**稳定的 key** 包一层 SaveableStateHolder。
    // 只渲染栈顶会让下层页面退出组合、`remember` 状态全丢——这正是"从详情返回后
    // 分类结果/查询词/已加载页/滚动位置都没了"的根因。SaveableStateHolder 会在页面
    // 离开组合时保存其 rememberSaveable 状态（含 rememberLazyListState 的滚动位置），
    // 同 key 再进入时原样恢复。
    if (stack.isNotEmpty()) {
        BackHandler { pop() }
        val entry = stack.last()
        val controls = remember(entry, readingPages) {
            if (entry is PrivateReading) null else PageControls(readingPages, entry,
                readingPages.resume(entry)) { pageListOpen = true }
        }
        stateHolder.BookReaderEntry(entryKey(entry, stack.lastIndex), entry, pop, controls) {
            val top = if (entry is PrivateReading) entry.reader else entry
            val ready = ep
            val readerGateway = if (entry is PrivateReading && ready != null) rememberPrivateReaderClient(ready) else gateway
            when {
                pdfBookKey(top) != null -> PdfColumnReader(requireNotNull(pdfBookKey(top)), entry is PrivateReading, pop)
                top == Dest.Vocabulary -> VocabularyReview("", standalone = true, close = pop)
                top == Dest.ExcerptTopics -> ExcerptTopicsScreen(gateway, ready, pop) { push(it) }
                top is Dest.TopicOriginal -> TopicOriginalScreen(top, gateway, ready, pop) { push(Dest.ExcerptTopics) }
                top == Dest.ShortChapters -> ShortChapterScreen(gateway, ready, onBack = pop,
                    onRead = { item, minutes ->
                        push(Dest.ShortChapter(item.bookKey, item.chapterIndex, item.chapterId, minutes))
                    })
                top is Dest.ShortChapter -> if (ready == null) {
                    ShortChapterFromDisk(top, pop)
                } else {
                    NovelReaderScreen(gateway, ready, top.key, top.index, 0, onBack = pop,
                        startUrl = top.url, cachedOnly = true, timeBudgetMinutes = top.minutes)
                }
                // 离线页面不需要引擎：先于其它目的地处理
                top is Dest.OfflineNovel ->
                    OfflineNovelReaderScreen(top.key, top.index, onBack = pop, startRow = top.row, startPct = top.pct)
                ready == null && top is Dest.Novel && top.localCatalog ->
                    OfflineNovelReaderScreen(top.key, top.index, onBack = pop, restoreProgress = !top.reread && controls?.restoring != true,
                        startRow = OfflineStore.OfflineNovelRow(top.index, top.url, ""), startPct = top.pct)
                ready == null && top is Dest.Manga && top.localCatalog && top.trusted && top.startChapterId.isNotBlank() ->
                    OfflineMangaReaderScreen(top.source, top.comicId, loader, top.startChapterId, top.page, onBack = pop)
                top is Dest.OfflineManga ->
                    OfflineMangaReaderScreen(top.source, top.comicId, loader, top.chapterId, top.page, panelEndpoint = ready, onBack = pop)
                // 阅读排版不依赖引擎：离线时也要能改（设置页在离线模式下只给它入口）
                top is BookActivityPage -> BookActivityScreen(top, gateway, ready, pop, onRetry)
                top == Dest.ReadingStats || top == Dest.ReadingGoal -> ReadingStatsScreen(gateway, ready, pop, goals = top == Dest.ReadingGoal)
                top is Dest.ReaderPrefs -> ReaderPrefsScreen(onBack = pop)
                ready == null && top is Dest.MangaDetail -> DiskMangaAccentDetail(top.source, top.comicId, pop, onReconnect = onRetry,
                    onActivity = { push(BookActivityPage(ActivityBook.manga(top.source, top.comicId), it)) },
                    onPrivateRead = { chapter, page -> push(PrivateReading(Dest.OfflineManga(top.source, top.comicId, chapter, page))) },
                    onReread = { push(Dest.OfflineManga(top.source, top.comicId, reread = true)) },
                    onRead = { chapter, page -> push(Dest.OfflineManga(top.source, top.comicId, chapter, page)) })
                ready == null && top is Dest.Detail -> DiskNovelCatalogScreen(top.key, top.localCatalog, onReconnect = onRetry,
                    onBack = pop, onFull = { push(Dest.Detail(top.key)) },
                    onActivity = { push(BookActivityPage(ActivityBook("novel", top.key), it)) },
                    onPrivateRead = { row, pct -> push(PrivateReading(Dest.OfflineNovel(top.key, row.index, row, pct))) },
                    onReread = { row -> push(Dest.OfflineNovel(top.key, row.index, row, reread = true)) },
                    onRead = { row, pct -> push(Dest.OfflineNovel(top.key, row.index, row, pct)) })
                ready == null -> {
                    // 引擎不可用时不该到得了其它页面（入口都在引擎可用分支）。
                    // 真到了就如实说明，而不是崩溃或白屏。
                    Column(Modifier.fillMaxSize().padding(24.dp), Arrangement.Center) {
                        Text("这个页面需要本机引擎", style = MaterialTheme.typography.titleSmall)
                        Spacer(Modifier.height(6.dp))
                        Text("先返回并点「重试」；离线时可以在「书架」里读已下载的内容。",
                            style = MaterialTheme.typography.bodySmall,
                            color = WnColors.inkDim)
                        Spacer(Modifier.height(8.dp))
                        Button(onClick = pop) { Text("返回") }
                    }
                }
                else -> when (top) {
                    is Dest.Detail -> BookDetailScreen(gateway, ready, top.key, onBack = pop,
                        onMindMap = { push(Dest.MindMap(top.key)) },
                        onPrivateRead = { idx, pct, url -> push(PrivateReading(Dest.Novel(top.key, idx, pct, url, localCatalog = top.localCatalog))) },
                        onRead = { idx, pct, url -> push(Dest.Novel(top.key, idx, pct, url, localCatalog = top.localCatalog)) },
                        onActivity = { push(BookActivityPage(ActivityBook("novel", top.key), it)) },
                        onReread = { ch -> push(Dest.Novel(top.key, ch.index, 0, ch.url, localCatalog = top.localCatalog, reread = true)) },
                        localCatalog = top.localCatalog, onFullCatalog = { push(Dest.Detail(top.key)) },
                        onRelated = { push(Dest.Detail(it.key)) },
                        onEditions = { push(Dest.EditionLinks(it)) },
                        onShelves = { push(Dest.Shelves(it)) },
                        onReadingStatus = { push(Dest.ReadingStatus(it)) })
                    is Dest.Novel -> NovelReaderScreen(readerGateway, ready, top.key, top.index,
                        top.pct, onBack = pop, startUrl = top.url, localCatalog = top.localCatalog,
                        onMindMap = if (entry is PrivateReading) null else ({ push(Dest.MindMap(top.key)) }),
                        onTopics = { push(Dest.ExcerptTopics) })
                    is MergedMangaCatalog -> MergedMangaCatalogScreen(top, gateway, ready, pop, push)
                    is Dest.MangaDetail -> MangaDetailScreen(gateway, ready, top.source,
                        top.comicId, loader, onBack = pop,
                        onPrivateRead = { idx, page, exact, note, id, label ->
                            push(PrivateReading(Dest.Manga(top.source, top.comicId, idx, page, trusted = exact,
                                note = note, startChapterId = id, startLabel = label, requireChapterId = id.isNotBlank(),
                                localCatalog = top.localCatalog)))
                        },
                        onRead = { idx, page, exact, note, chId, chLabel ->
                            push(Dest.Manga(top.source, top.comicId, idx, page,
                                            trusted = exact, note = note,
                                            startChapterId = chId, startLabel = chLabel,
                                            requireChapterId = chId.isNotBlank(), localCatalog = top.localCatalog))
                        },
                        onActivity = { push(BookActivityPage(ActivityBook.manga(top.source, top.comicId), it)) },
                        onReread = { ch -> push(Dest.Manga(top.source, top.comicId, 0, 1, startChapterId = ch.id,
                            startLabel = ch.label, requireChapterId = true, localCatalog = top.localCatalog, reread = true)) },
                        onMergedCatalog = { push(MergedMangaCatalog(top.source, top.comicId, top.localCatalog)) },
                        onFullCatalog = { push(Dest.MangaDetail(top.source, top.comicId)) },
                        onOpenLocalCopy = { push(Dest.MangaDetail("local_cbz", it, localCatalog = true)) },
                        onSearchTag = { kw ->
                            push(Dest.MangaSearch(top.source, presetKeyword = kw))
                        }, onRelated = { push(Dest.MangaDetail(it.source, it.key, it.local)) },
                        onEditions = { push(Dest.EditionLinks(it)) },
                        localCatalog = top.localCatalog, onShelves = { push(Dest.Shelves(it)) },
                        onReadingStatus = { push(Dest.ReadingStatus(it)) })
                    is Dest.Manga -> MangaReaderScreen(readerGateway, ready, top.source, top.comicId,
                        top.index, top.page, loader, onBack = pop,
                        startTrusted = top.trusted, resumeNote = top.note,
                        startChapterId = top.startChapterId, startLabel = top.startLabel,
                        localCatalog = top.localCatalog, requireChapterId = top.requireChapterId,
                        onFullCatalog = { push(Dest.MangaDetail(top.source, top.comicId)) })
                    is Dest.Explore -> ExploreScreen(gateway, ready, loader, push, onBack = pop)
                    is Dest.HomeLibraries -> HomeLibraryScreen(gateway, ready, top, push, pop)
                    is Dest.MangaSources -> MangaSourceListScreen(gateway, ready, push, onBack = pop)
                    Dest.MangaDiagnostics -> MangaDiagnosticsScreen(gateway, ready, push, pop)
                    is Dest.MangaSource -> MangaSourceScreen(gateway, ready, loader, top.key,
                        top.name, push, onBack = pop)
                    is Dest.History -> HistoryScreen(gateway, ready, push, onBack = pop)
                    Dest.MangaInbox -> MangaInboxScreen(gateway, ready, push, pop)
                    is Dest.ReadingStatus -> ReadingStatusScreen(gateway, ready, top.itemJson, push, pop)
                    is Dest.Shelves -> PersonalShelves(gateway, ready, top.itemJson, push, pop, top.groupId)
                    is ReadListPage -> MangaReadListScreen(gateway, ready, top.id, push, pop)
                    is ReadListVolume -> MangaListReader(gateway, ready, top, loader, pop) {
                        pop()
                        push(it)
                    }
                    is Dest.EditionLinks -> EditionLinksScreen(gateway, ready, top.itemJson, push, pop)
                    is Dest.ShelfSearch -> ShelfSearchScreen(gateway, ready, top.groupJson, push, pop)
                    is Dest.MindMap -> NovelMindMapScreen(gateway, ready, top.key, pop)
                    is Dest.Audio -> AudiobookScreen(gateway, ready, top.id, pop)
                    Dest.ShelfReadText -> ShelfReadTextScreen(gateway, ready, pop)
                    Dest.DiscoveryFeed -> DiscoveryFeedScreen(gateway, ready, push, pop)
                    Dest.Rss -> RssScreen(gateway, ready, { push(Dest.Audio(it)) }, pop)
                    Dest.SourceGroups -> SourceGroupsScreen(gateway, ready, push, pop)
                    Dest.SavedSearches -> SavedSearchList(gateway, ready, push, pop)
                    is Dest.ReplaySearch -> {
                        val query = remember(top.query) { JSONObject(top.query) }
                        when (query.optString("kind")) {
                            "novel" -> NovelSearchScreen(gateway, ready, push, pop, query)
                            "manga" -> MangaSearchScreen(gateway, ready, loader, push, pop,
                                query.optString("source"), query.optString("order"), query.getString("q"), true)
                            else -> ExploreScreen(gateway, ready, loader, push, pop, query)
                        }
                    }
                    is Dest.NovelSearch -> NovelSearchScreen(gateway, ready, push, onBack = pop)
                    is Dest.MangaSearch -> MangaSearchScreen(gateway, ready, loader, push,
                        onBack = pop,
                        // 从单源页"在此源搜索"进来时带上源/排序；"全部源"进来时为空；
                        // 详情页点作者/标签进来时带上预设关键词（搜索栏自动填入）
                        presetSource = top.sourceKey, presetOrder = top.order,
                        presetKeyword = top.presetKeyword)
                    is Dest.Sources -> BookSourceScreen(gateway, ready, onBack = pop, onGroups = { push(Dest.SourceGroups) },
                        onRules = { push(Dest.SourceRules(it)) })
                    is Dest.SourceRules -> SourceRuleEditorScreen(gateway, ready.port, top.uid, pop)
                    Dest.Storage -> StorageScreen(gateway, ready, onBack = pop,
                        onCompareLibrary = { push(Dest.LibraryDuplicates) })
                    Dest.LibraryDuplicates -> LibraryDuplicatesScreen(gateway, ready, loader,
                        duplicateReport, onReport = { duplicateReport = it }, open = push, close = pop)
                    Dest.AutoTagRules -> AutoTagRulesScreen(gateway, ready, pop)
                    is Dest.Backup -> BackupScreen(gateway, ready,
                        appVersion = BuildConfig.VERSION_NAME, onBack = pop)
                    is Dest.Web -> ReaderWebView(gateway, ready, top.path, top.title, onBack = pop, onOpenLocal = push)
                    is PrivateReading, is BookActivityPage, Dest.ReadingStats, Dest.ReadingGoal, is Dest.OfflineNovel, is Dest.OfflineManga, is Dest.ReaderPrefs,
                    Dest.Vocabulary, Dest.ExcerptTopics, is Dest.TopicOriginal, Dest.ShortChapters, is Dest.ShortChapter -> Unit
                }
            }
        }
        return
    }

    ReaderRootScaffold(tab, onSelectTab = { shelfImportsOpen = false; tab = it }, actions = {
        if (tab == 0) ShelfToolbarActions(
            online = ep != null, pages = { pageListOpen = true },
            search = { push(Dest.ShelfSearch()) }, status = { push(Dest.ReadingStatus()) },
            shelves = { push(Dest.Shelves()) }, topics = { push(Dest.ExcerptTopics) },
            shortChapters = { push(Dest.ShortChapters) }, imports = { shelfImportsOpen = true },
        )
    }) { padding ->
        Column(Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding)) {
            if (ep == null) EngineBanner(engineStage, engineDetail, onRetry, onDiag)
            // Keep each root's scroll position and filters on tab switches and child-page visits.
            stateHolder.SaveableStateProvider("home-tab-$tab") {
                Box(Modifier.weight(1f)) {
                    when (tab) {
                        0 -> if (ep == null) {
                            // 引擎不可用 → 本地只读索引（已下载的小说/漫画）
                            OfflineShelf(
                                onStats = push,
                                onOpenNovel = { key, _ -> push(Dest.Detail(key, localCatalog = true)) },
                                onMangaDetail = { src, cid -> push(Dest.MangaDetail(src, cid, localCatalog = true)) },
                                onOpenManga = { src, cid ->
                                    push(Dest.OfflineManga(src, cid))
                                },
                            )
                        } else {
                            ShelfScreen(gateway, ep, loader, push, shelfImportsOpen) { shelfImportsOpen = it }
                        }
                        1 -> if (ep == null) {
                            Column(Modifier.fillMaxSize().padding(24.dp), Arrangement.Center) {
                                Text("浏览与搜索需要本机引擎",
                                    style = MaterialTheme.typography.titleSmall)
                                Spacer(Modifier.height(6.dp))
                                Text("先点上方「重试」；离线时可以在「书架」里读已下载的内容。",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = WnColors.inkDim)
                            }
                        } else {
                            BrowseScreen(gateway, ep, push)
                        }
                        2 -> if (ep == null) {
                            Column(Modifier.fillMaxSize().padding(24.dp), Arrangement.Center) {
                                BackgroundOperationsButton(gateway, null)
                                Text("下载队列需要本机引擎",
                                    style = MaterialTheme.typography.titleSmall)
                                Spacer(Modifier.height(6.dp))
                                Text("已下载的内容仍可在「书架」离线阅读。",
                                    style = MaterialTheme.typography.bodySmall,
                                    color = WnColors.inkDim)
                            }
                        } else {
                            DownloadsScreen(gateway, ep, push)
                        }
                        else -> if (ep == null) {
                            // 离线设置：只显示**不依赖引擎**的部分（阅读设置、产物基线、
                            // 本地诊断），其余入口如实说明需要引擎
                            OfflineSettingsScreen(
                                onOpenReaderPrefs = { stack.add(Dest.ReaderPrefs) })
                        } else {
                            SettingsScreen(gateway, ep, push)
                        }
                    }
                }
            }
        }
    }
}

/**
 * 引擎图片加载器：图片来自**本机回环的引擎**（封面、漫画页），会话凭据经请求头注入
 * （token 不进 URL）。
 *
 * **必须关掉 Coil 的联网状态观察**（`networkObserverEnabled(false)`）：
 * Coil 2.x 默认会在系统报告"没有网络"时**直接让 http 请求失败**，而我们的图片
 * 来源是本机回环——已下载的漫画页就在本机文件里，跟外网没有任何关系。
 * 设备实测（飞行模式）：不关它，打开已下载的漫画会整页显示"页加载失败"，
 * 正是方向基线 §8.D"完成后断网重启，已下载内容可打开"要挡住的问题。
 * 这是"真断网"用例抓出来的真实缺陷，不是测试环境问题。
 */
// ── 图片缓存（可调上限 + 可清除；手机端不限制缓存占用，上限由用户定）──
private const val CACHE_PREFS = "cache_prefs"
private const val KEY_IMG_CACHE_LIMIT_MB = "img_cache_limit_mb"
internal const val DEFAULT_IMG_CACHE_LIMIT_MB = 512

/** 当前图片缓存上限（MB；0 = 不限） */
internal fun imageCacheLimitMb(context: android.content.Context): Int =
    context.getSharedPreferences(CACHE_PREFS, android.content.Context.MODE_PRIVATE)
        .getInt(KEY_IMG_CACHE_LIMIT_MB, DEFAULT_IMG_CACHE_LIMIT_MB)

/**
 * 设置缓存上限（MB，0=不限）。**下次启动生效**：运行期不更换磁盘缓存实例，
 * 避免正在使用的加载器写入已关闭的缓存（界面会如实说明这一点）。
 */
internal fun setImageCacheLimitMb(context: android.content.Context, mb: Int) {
    context.getSharedPreferences(CACHE_PREFS, android.content.Context.MODE_PRIVATE)
        .edit().putInt(KEY_IMG_CACHE_LIMIT_MB, mb).apply()
}

private fun imageCacheLimitBytes(context: android.content.Context): Long {
    val mb = imageCacheLimitMb(context)
    return if (mb <= 0) 32L * 1024 * 1024 * 1024 else mb.toLong() * 1024 * 1024
}

/** 双通道共享的图片磁盘缓存：预取通道填、交互通道读，跨版本留存 */
private val imageDiskCacheLock = Any()
@Volatile private var sharedImageDiskCache: coil.disk.DiskCache? = null
private fun imageDiskCache(context: android.content.Context): coil.disk.DiskCache =
    sharedImageDiskCache ?: synchronized(imageDiskCacheLock) {
        sharedImageDiskCache ?: coil.disk.DiskCache.Builder()
            .directory(context.cacheDir.resolve("img_shared"))
            .maxSizeBytes(imageCacheLimitBytes(context))
            .build().also { sharedImageDiskCache = it }
    }

private val activeImageLoaders = java.util.concurrent.CopyOnWriteArrayList<ImageLoader>()

/** Compose owner leaves/replaces a screen or engine: cancel requests and release registries. */
internal fun releaseEngineImageLoader(loader: ImageLoader) {
    activeImageLoaders.remove(loader)
    runCatching { loader.shutdown() }
}

/** 当前图片缓存占用（字节；调用方自行切到 IO 线程） */
internal fun imageCacheSizeBytes(context: android.content.Context): Long {
    val dir = context.cacheDir.resolve("img_shared")
    return runCatching {
        dir.walkTopDown().filter { it.isFile }.sumOf { it.length() }
    }.getOrDefault(0L)
}

/** 清除全部图片缓存（磁盘 + 各通道内存缓存），立即生效 */
@OptIn(coil.annotation.ExperimentalCoilApi::class)
internal fun clearImageCache(context: android.content.Context) {
    runCatching { imageDiskCache(context).clear() }
    activeImageLoaders.forEach { it.memoryCache?.clear() }
}

internal fun engineImageLoader(context: android.content.Context,
                              ep: EngineEndpoint?,
                              maxPerHost: Int = 6,
                              smallMemoryCache: Boolean = false): ImageLoader =
    ImageLoader.Builder(context)
        .networkObserverEnabled(false)
        .diskCache { imageDiskCache(context) }
        // 双通道调速（引擎 waitress 16 线程）：交互通道 6 并发（可见页/封面，多为
        // 缓存命中、毫秒级返回），预取通道 3 并发（后台慢速跟进）。图片合计最多
        // 占 9 个线程，永远给 API（搜索/进度保存/切章）留足线程——并发上限按
        // 源站耐受度封顶，不盲目拉满（16 并发触发风控的教训）。
        .apply {
            if (smallMemoryCache) {
                memoryCache {
                    coil.memory.MemoryCache.Builder(context)
                        .maxSizeBytes(8 * 1024 * 1024).build()
                }
            }
        }
        .okHttpClient {
            OkHttpClient.Builder()
                .addInterceptor(MangaImageBodyCancellation)
                .dispatcher(okhttp3.Dispatcher().apply {
                    maxRequestsPerHost = maxPerHost
                })
                .addInterceptor { chain ->
                    val req = chain.request().newBuilder()
                        .apply { if (ep != null && ep.token.isNotEmpty()) header("X-Mobile-Token", ep.token) }
                        .build()
                    chain.proceed(req)
                }
                .connectTimeout(8, TimeUnit.SECONDS)
                .readTimeout(20, TimeUnit.SECONDS)
                .build()
        }
        .crossfade(true)
        .build()
        .also { activeImageLoaders.add(it) }

// ── 书架 ─────────────────────────────────────────────────────

/** 阅读历史条目：小说与漫画合并后按 lastReadTs 降序排列 */
private sealed interface ShelfHistoryEntry {
    val ts: Double
    data class NovelEntry(val item: NovelItem) : ShelfHistoryEntry {
        override val ts: Double get() = item.lastReadTs
    }
    /** 漫画历史条目（/api/manga/history）：含在线读过但未下载的作品 */
    data class MangaHistEntry(val item: EngineData.MangaHistory) : ShelfHistoryEntry {
        override val ts: Double get() = item.ts
    }
}

// 排序偏好持久化（镜像桌面端 library.html 的 lib_book_sort/lib_manga_sort 语义）
private const val SHELF_PREFS = "shelf_prefs"
private const val SORT_DOWNLOADED = "downloaded"
private const val SORT_READ = "read"

/** 每个 App 启动会话、每个本机引擎实例只自动触发一次；失败时释放标记以便重试。 */
internal object MangaFavoriteStartupCheck {
    private val checkedInstances = mutableSetOf<String>()

    @Synchronized fun beginAppLaunch() {
        checkedInstances.clear()
    }

    @Synchronized fun claim(instanceId: String): Boolean =
        instanceId.isNotBlank() && checkedInstances.add(instanceId)

    @Synchronized fun release(instanceId: String) {
        checkedInstances.remove(instanceId)
    }

    fun shouldWatch(start: MangaFavoriteCheckStart): Boolean =
        start.started > 0 || start.alreadyRunning

    fun statusMessage(status: MangaFavoriteCheckStatus): String? = when {
        status.running -> "正在检查收藏更新（${status.checked.coerceAtMost(status.total)}" +
            "/${status.total}）…"
        status.failed > 0 -> "收藏更新检查完成：${status.succeeded} 部成功，" +
            "${status.failed} 部失败，可重试"
        else -> null
    }
}

private fun readShelfSort(sp: android.content.SharedPreferences, key: String): String {
    val v = sp.getString(key, SORT_DOWNLOADED) ?: SORT_DOWNLOADED
    return if (v == SORT_READ) SORT_READ else SORT_DOWNLOADED
}

@Composable
private fun ShelfScreen(gateway: EngineGateway, ep: EngineEndpoint, loader: ImageLoader,
                        onOpen: (Dest) -> Unit, importsOpen: Boolean, setImportsOpen: (Boolean) -> Unit) {
    val audioShelf = rememberAudioShelf(gateway, ep)
    var novels by remember { mutableStateOf<List<NovelItem>>(emptyList()) }
    var manga by remember { mutableStateOf<List<MangaItem>>(emptyList()) }
    // 漫画**全量**阅读历史（/api/manga/history，含在线读过但未下载的条目）
    var mangaHist by remember {
        mutableStateOf<List<EngineData.MangaHistory>>(emptyList())
    }
    // 有新话标记：取自最近一次「检查书库更新」的结果（服务端会保留批次结果）。
    // 没检查过就没有标记——不编造"有更新"。
    var mangaUpdates by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    var favorites by remember { mutableStateOf<List<MangaFavorite>>(emptyList()) }
    var favoriteQuery by rememberSaveable { mutableStateOf("") }
    var favoriteUnreadOnly by rememberSaveable { mutableStateOf(false) }
    var failedChecksOnly by rememberSaveable { mutableStateOf(false) }
    val visibleFavorites = remember(favorites, favoriteQuery, favoriteUnreadOnly, failedChecksOnly) {
        filterMangaFavorites(favorites, favoriteQuery, favoriteUnreadOnly).filter {
            !failedChecksOnly || it.lastCheckError.isNotBlank()
        }
    }
    var favoriteUpdateMessage by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    var refreshing by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var mangaHistoryError by remember { mutableStateOf<String?>(null) }
    var favoritesError by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    val shelfPrefs = remember {
        context.getSharedPreferences(SHELF_PREFS, android.content.Context.MODE_PRIVATE)
    }
    var bookSort by remember { mutableStateOf(readShelfSort(shelfPrefs, "book_sort")) }
    var mangaSort by remember { mutableStateOf(readShelfSort(shelfPrefs, "manga_sort")) }
    val undo = favoriteUndoModel(ep)
    val favoriteWriter = remember(gateway, ep) { gateway.favoriteUndoWriter(ep) }
    var favoriteRead by remember { mutableIntStateOf(0) }
    suspend fun readFavorites(): Boolean {
        val request = ++favoriteRead
        val revision = undo.revision
        val response = gateway.httpText(ep.port, "/api/manga/favorites")
        if (request != favoriteRead || revision != undo.revision) return true
        val rows = if (response.ok) EngineData.mangaFavoritesOrNull(response.body) else null
        favoritesError = if (rows != null) null else EngineData.httpErrorMessage(response.body,
            fallback = if (response.ok) "收藏列表响应格式异常，可重试" else "HTTP ${response.code}")
        if (rows != null) favorites = rows
        return rows != null
    }
    LaunchedEffect(undo.revision) { if (undo.revision > 0) readFavorites() }
    suspend fun refreshFavoritesAfterCheck() {
        // 收藏较多时检查可能超过一分钟；持续接收后台进度直至完成/失败。
        repeat(600) {
            kotlinx.coroutines.delay(1000)
            val status = gateway.httpText(ep.port, "/api/manga/favorites/check-updates/status")
            if (!status.ok) {
                favoriteUpdateMessage = "收藏更新检查中断：暂时无法读取检查状态，可重试"
                MangaFavoriteStartupCheck.release(ep.instanceId)
                return
            }
            val state = EngineData.mangaFavoriteCheckStatus(status.body)
            if (state == null) {
                favoriteUpdateMessage = "收藏更新检查中断：状态数据无法解析，可重试"
                MangaFavoriteStartupCheck.release(ep.instanceId)
                return
            }
            favoriteUpdateMessage = MangaFavoriteStartupCheck.statusMessage(state)
            if (!state.running) {
                ChapterNotices.refresh()
                if (!readFavorites()) {
                    favoriteUpdateMessage = "更新检查已结束，但收藏列表刷新失败，可重试"
                    MangaFavoriteStartupCheck.release(ep.instanceId)
                }
                if (state.failed > 0) MangaFavoriteStartupCheck.release(ep.instanceId)
                return
            }
        }
        favoriteUpdateMessage = "收藏更新检查等待超时，可重试；后台检查可能仍在继续"
        MangaFavoriteStartupCheck.release(ep.instanceId)
    }

    fun refresh(checkFavoritesAtStartup: Boolean = false) {
        scope.launch {
            if (!loading) refreshing = true
            error = null
            var shouldWatchFavoriteCheck = false
            try {
                // 收藏检查仅在本引擎进程首次进入书架时发起，不随手动刷新重复扫源。
                if (checkFavoritesAtStartup) {
                    val check = gateway.httpPost(ep.port,
                        "/api/manga/favorites/check-updates?trigger=startup")
                    val start = if (check.ok)
                        EngineData.mangaFavoriteCheckStart(check.body) else null
                    shouldWatchFavoriteCheck = check.ok && start != null &&
                        MangaFavoriteStartupCheck.shouldWatch(start)
                    if (!check.ok) {
                        MangaFavoriteStartupCheck.release(ep.instanceId)
                        favoriteUpdateMessage = "收藏更新检查未能启动，可重试"
                    } else if (start == null) {
                        MangaFavoriteStartupCheck.release(ep.instanceId)
                        favoriteUpdateMessage = "收藏更新检查响应无法识别，可重试"
                    } else if (shouldWatchFavoriteCheck) {
                        favoriteUpdateMessage = "正在检查收藏更新…"
                    } else {
                        // The server reports started=0 when there are no favorites;
                        // do not attach to an unrelated, stale previous status batch.
                        favoriteUpdateMessage = null
                    }
                } else {
                    // 页面离开期间后台检查仍继续；重新回到书架时接上状态轮询。
                    val status = gateway.httpText(ep.port,
                        "/api/manga/favorites/check-updates/status")
                    val checkState = if (status.ok)
                        EngineData.mangaFavoriteCheckStatus(status.body) else null
                    shouldWatchFavoriteCheck = checkState?.running == true
                    favoriteUpdateMessage = when {
                        checkState == null && status.ok ->
                            "收藏更新检查状态无法识别，可重试"
                        checkState == null -> "暂时无法获取收藏更新检查状态，可重试"
                        else -> MangaFavoriteStartupCheck.statusMessage(checkState)
                    }
                    if (checkState == null) MangaFavoriteStartupCheck.release(ep.instanceId)
                }
                // 四个读接口互相独立：并行发出（回环本机引擎，省 3 次串行往返）
                val nbD = async { gateway.httpText(ep.port, "/api/books") }
                val mbD = async { gateway.httpText(ep.port, "/api/manga/library") }
                val hrD = async { gateway.httpText(ep.port, "/api/manga/history?view=timeline") }
                val upD = async {
                    gateway.httpText(ep.port, "/api/manga/library/check-updates/status")
                }
                val favD = async { readFavorites() }
                val nb = nbD.await()
                val mb = mbD.await()
                val hr = hrD.await()
                val up = upD.await()
                val favoritesRead = favD.await()
                // 漫画全量阅读历史（含在线读过但未下载的）——最近阅读页的数据源
                if (hr.ok) {
                    mangaHist = EngineData.mangaHistory(hr.body)
                    mangaHistoryError = null
                } else {
                    mangaHistoryError = EngineData.httpErrorMessage(hr.body)
                        .ifBlank { "HTTP ${hr.code}" }
                }
                if (up.ok) {
                    val lib = EngineData.mangaLibraryUpdate(up.body)
                    mangaUpdates = lib.withUpdate.associate { (title, c) -> title to c.label }
                }
                novels = EngineData.novels(nb.body)
                manga = EngineData.manga(mb.body)
                if (!favoritesRead && checkFavoritesAtStartup) MangaFavoriteStartupCheck.release(ep.instanceId)
                val shelfFailures = buildList {
                    if (!nb.ok) add("小说 HTTP ${nb.code}")
                    if (!mb.ok) add("漫画 HTTP ${mb.code}")
                }
                if (shelfFailures.isNotEmpty()) {
                    error = "${shelfFailures.joinToString("、")}；数据未删除，请点重试重新读取"
                }
            } catch (t: Throwable) {
                if (checkFavoritesAtStartup && !shouldWatchFavoriteCheck)
                    MangaFavoriteStartupCheck.release(ep.instanceId)
                error = "${t.javaClass.simpleName}: ${t.message}"
            }
            if (shouldWatchFavoriteCheck) scope.launch { refreshFavoritesAfterCheck() }
            loading = false
            refreshing = false
        }
    }
    LaunchedEffect(ep) {
        refresh(checkFavoritesAtStartup = MangaFavoriteStartupCheck.claim(ep.instanceId))
    }

    // 最近阅读：started 的小说 + 漫画**全量阅读历史**（含在线读过但未下载的），
    // 合并按时间降序，不限条数
    val history = remember(novels, mangaHist) {
        (novels.filter { it.started }.map { ShelfHistoryEntry.NovelEntry(it) } +
            mangaHist.map { ShelfHistoryEntry.MangaHistEntry(it) })
            .sortedByDescending { it.ts }
    }
    var historyQuery by rememberSaveable { mutableStateOf("") }
    val matchingHistory = remember(history, historyQuery) {
        val query = historyQuery.trim()
        if (query.isEmpty()) history else history.filter {
            val title = when (it) {
                is ShelfHistoryEntry.NovelEntry -> it.item.name
                is ShelfHistoryEntry.MangaHistEntry -> it.item.title.ifBlank { it.item.comicId }
            }
            title.contains(query, ignoreCase = true)
        }
    }
    // 已缓存排序：最近下载 = updated_at/downloaded_at 字典序降序（空串垫底）；
    // 最近阅读 = lastReadTs 降序（0 垫底）
    val sortedNovels = remember(novels, bookSort) {
        val downloaded = novels.filter { it.done > 0 }
        if (bookSort == SORT_READ) downloaded.sortedByDescending { it.lastReadTs }
        else downloaded.sortedByDescending { it.updatedAt }
    }
    val sortedManga = remember(manga, mangaSort) {
        if (mangaSort == SORT_READ) manga.sortedByDescending { it.lastReadTs }
        else manga.sortedByDescending { it.downloadedAt }
    }

    var anthologyOpen by rememberSaveable { mutableStateOf(false) }
    if (anthologyOpen) NovelAnthologyDialog(ep, sortedNovels) { anthologyOpen = false }

    val shelfPages = rememberSaveableStateHolder()
    if (importsOpen) {
        BackHandler { setImportsOpen(false) }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(WnSpace.md),
            verticalArrangement = Arrangement.spacedBy(WnSpace.xs)) {
            TextButton(onClick = { setImportsOpen(false) }) { Text("返回书架") }
            Text("导入与工具", style = MaterialTheme.typography.titleMedium)
            LocalBookImportButton(ep, gateway, onOpen) { audioShelf.refresh(); refresh() }
            AudioImportButton {
                setImportsOpen(false)
                audioShelf.choose()
            }
            TextButton(onClick = { anthologyOpen = true }, enabled = !loading && error == null) { Text("合订 EPUB") }
            ShortChapterEntry { onOpen(Dest.ShortChapters) }
            TextButton(onClick = { onOpen(Dest.Web("/library?view=bulk-metadata", "批量改书目")) },
                modifier = Modifier.testTag("bulk_metadata_entry")) { Text("批量改书目") }
        }
        return
    }

    PullToRefreshBox(
        isRefreshing = refreshing,
        onRefresh = { audioShelf.refresh(); refresh() },
        modifier = Modifier.fillMaxSize(),
    ) {
        when {
            loading -> Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() }
            error != null -> Column(Modifier.fillMaxSize().padding(WnSpace.xl), Arrangement.Center) {
                Text(error!!, color = MaterialTheme.colorScheme.error)
                Spacer(Modifier.height(WnSpace.md))
                Button(onClick = {
                    refresh(checkFavoritesAtStartup = MangaFavoriteStartupCheck.claim(ep.instanceId))
                }) { Text("重试") }
            }
            audioShelf.books.isEmpty() && novels.isEmpty() && manga.isEmpty() && mangaHist.isEmpty() && favorites.isEmpty() &&
                mangaHistoryError == null && favoritesError == null &&
                favoriteUpdateMessage == null && undo.receipts.isEmpty() && undo.notice == null -> EmptyShelf(
                onSearchManga = { onOpen(Dest.MangaSearch()) },
                onBrowseMangaSources = { onOpen(Dest.MangaSources) },
                onSearchNovel = { onOpen(Dest.NovelSearch) },
                onOpen = onOpen,
                importBook = {
                    EmptyShelfImportButton { setImportsOpen(true) }
                    AudioShelfError(audioShelf)
                },
            )
            else -> shelfPages.SaveableStateProvider("pages") {
                // 书架双页：「最近阅读」在前、「已缓存」在后，两个平行且独立的页面；
                // 分段页签 + 左右滑动切换，页位随状态保存恢复。
                var page by rememberSaveable {
                    mutableIntStateOf(if (audioShelf.books.isNotEmpty() && novels.isEmpty() && manga.isEmpty() && history.isEmpty()) 1 else 0)
                }
                val pagerState = rememberPagerState(initialPage = page, pageCount = { 3 })
                LaunchedEffect(pagerState.currentPage) { page = pagerState.currentPage }
                Column(Modifier.fillMaxSize()) {
                    ShelfTabStrip(
                        options = listOf("最近阅读", "已缓存", "收藏"),
                        selected = pagerState.currentPage,
                        onSelect = { scope.launch { pagerState.animateScrollToPage(it) } },
                        modifier = Modifier.padding(horizontal = WnSpace.md,
                            vertical = WnSpace.sm),
                    )
                    HorizontalPager(state = pagerState,
                                    modifier = Modifier.weight(1f).testTag("shelf_pager")) { p ->
                        if (p == 0) {
                            // ── 页一：最近阅读 ──
                            // 所有读过的小说+漫画（不限条数），lastReadTs 降序；
                            // 小说无封面数据源 → 灰底「暂无封面」占位，漫画用真实封面。
                            LazyColumn(Modifier.fillMaxSize(),
                                       contentPadding = PaddingValues(WnSpace.md),
                                       verticalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                                item { ReadingStatsEntries(onOpen) }
                                if (history.isEmpty()) {
                                    item {
                                        if (mangaHistoryError == null) {
                                            Text("还没有阅读记录",
                                                style = MaterialTheme.typography.bodySmall,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                                modifier = Modifier.padding(WnSpace.xl))
                                        }
                                    }
                                } else {
                                    item(key = "history-search") {
                                        OutlinedTextField(value = historyQuery, onValueChange = { historyQuery = it },
                                            label = { Text("在阅读历史中查找书名") }, singleLine = true,
                                            modifier = Modifier.fillMaxWidth().testTag("history_search"))
                                    }
                                    if (matchingHistory.isEmpty()) item { Text("没有匹配的阅读记录") }
                                    items(matchingHistory, key = { entry ->
                                        when (entry) {
                                            is ShelfHistoryEntry.NovelEntry -> "novel:${entry.item.key}"
                                            is ShelfHistoryEntry.MangaHistEntry ->
                                                "manga:${entry.item.source}:${entry.item.comicId}"
                                        }
                                    }) { entry ->
                                        when (entry) {
                                            is ShelfHistoryEntry.NovelEntry -> {
                                                val n = entry.item
                                                ShelfNovelRow(n) {
                                                    onOpen(Dest.Detail(n.key))
                                                }
                                            }
                                            is ShelfHistoryEntry.MangaHistEntry -> {
                                                val h = entry.item
                                                ShelfHistMangaRow(h, ep, loader) {
                                                    onOpen(Dest.MangaDetail(h.source, h.comicId))
                                                }
                                            }
                                        }
                                    }
                                }
                                if (mangaHistoryError != null) {
                                    item {
                                        Column(verticalArrangement = Arrangement.spacedBy(WnSpace.xs)) {
                                            Text("漫画阅读历史读取失败：$mangaHistoryError",
                                                color = MaterialTheme.colorScheme.error,
                                                style = MaterialTheme.typography.bodySmall)
                                            TextButton(onClick = { refresh() }) { Text("重试读取") }
                                        }
                                    }
                                }
                            }
                        } else if (p == 1) {
                            // ── 页二：已缓存（小说/漫画两个子区块，各自带排序）──
                            LazyColumn(Modifier.fillMaxSize().testTag("shelf_cached_list"),
                                       contentPadding = PaddingValues(WnSpace.md),
                                       verticalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                                if (sortedNovels.isEmpty() && sortedManga.isEmpty() && audioShelf.books.isEmpty()) {
                                    item {
                                        Column(verticalArrangement = Arrangement.spacedBy(WnSpace.xs)) {
                                            if (audioShelf.error.isEmpty()) Text("还没有已缓存的书")
                                            EmptyShelfImportButton { setImportsOpen(true) }
                                        }
                                    }
                                }
                                if (sortedNovels.isNotEmpty()) {
                                    item {
                                        WnSectionHeader("小说", count = sortedNovels.size,
                                            trailing = {
                                                WnSortMenu(bookSort) { v ->
                                                    bookSort = v
                                                    shelfPrefs.edit()
                                                        .putString("book_sort", v).apply()
                                                }
                                            })
                                    }
                                    items(sortedNovels, key = { it.key }) { n ->
                                        ShelfNovelRow(n) { onOpen(Dest.Detail(n.key, localCatalog = true)) }
                                    }
                                }
                                if (sortedManga.isNotEmpty()) {
                                    item {
                                        WnSectionHeader("漫画", count = sortedManga.size,
                                            trailing = {
                                                WnSortMenu(mangaSort) { v ->
                                                    mangaSort = v
                                                    shelfPrefs.edit()
                                                        .putString("manga_sort", v).apply()
                                                }
                                            })
                                    }
                                    items((sortedManga.size + 2) / 3, key = { row ->
                                        val first = sortedManga[row * 3]
                                        "manga-row:${first.source}:${first.comicId}"
                                    }) { row ->
                                        val start = row * 3
                                        val end = (start + 3).coerceAtMost(sortedManga.size)
                                        Row(Modifier.fillMaxWidth(),
                                            horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                                            for (i in start until end) {
                                                val m = sortedManga[i]
                                                MangaCard(m, ep, loader, mangaUpdates[m.title],
                                                    modifier = Modifier.weight(1f)) {
                                                    onOpen(Dest.MangaDetail(m.source, m.comicId,
                                                        localCatalog = true))
                                                }
                                            }
                                            repeat(3 - (end - start)) { Spacer(Modifier.weight(1f)) }
                                        }
                                    }
                                }
                                audiobookRows(audioShelf, onOpen)
                            }
                        } else {
                            LazyVerticalGrid(columns = GridCells.Fixed(3),
                                modifier = Modifier.fillMaxSize().padding(WnSpace.md),
                                horizontalArrangement = Arrangement.spacedBy(WnSpace.sm),
                                verticalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                                item(span = { GridItemSpan(maxLineSpan) }) {
                                    Column(verticalArrangement = Arrangement.spacedBy(WnSpace.xs)) {
                                        OutlinedButton(onClick = { onOpen(ReadListPage()) }) { Text("阅读清单") }
                                        OutlinedButton(onClick = { onOpen(Dest.Vocabulary) }) { Text("生词本") }
                                        OutlinedButton(onClick = { onOpen(Dest.ExcerptTopics) }) { Text("摘录主题") }
                                        OutlinedButton(onClick = { onOpen(Dest.MangaInbox) },
                                            modifier = Modifier.testTag("open_manga_inbox")) { Text("追更收件箱") }
                                        OutlinedTextField(value = favoriteQuery,
                                            onValueChange = { favoriteQuery = it },
                                            label = { Text("查找收藏（作品名或源）") },
                                            singleLine = true,
                                            modifier = Modifier.fillMaxWidth().testTag("favorite_filter_query"))
                                        @OptIn(ExperimentalLayoutApi::class)
                                        FlowRow(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                                            FilterChip(selected = !favoriteUnreadOnly && !failedChecksOnly,
                                                onClick = { favoriteUnreadOnly = false; failedChecksOnly = false },
                                                label = { Text("全部 ${favorites.size}") })
                                            FilterChip(selected = favoriteUnreadOnly,
                                                onClick = { favoriteUnreadOnly = true; failedChecksOnly = false },
                                                label = { Text("有未读 ${favorites.count { it.unreadCount > 0 }}") },
                                                modifier = Modifier.testTag("favorite_filter_unread"))
                                            if (failedChecksOnly || favorites.any { it.lastCheckError.isNotBlank() }) {
                                                FilterChip(selected = failedChecksOnly,
                                                    onClick = { failedChecksOnly = true; favoriteUnreadOnly = false },
                                                    label = { Text("检查失败") })
                                            }
                                        }
                                        Text("未读数以最近检查和实际阅读记录为准",
                                            style = MaterialTheme.typography.labelSmall,
                                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                                    }
                                }
                                if (favoriteUpdateMessage != null) {
                                    item(span = { GridItemSpan(maxLineSpan) }) {
                                        Row(Modifier.fillMaxWidth(),
                                            verticalAlignment = Alignment.CenterVertically,
                                            horizontalArrangement = Arrangement.SpaceBetween) {
                                            Text(favoriteUpdateMessage!!,
                                                modifier = Modifier.weight(1f).testTag(
                                                    "favorite_update_status"),
                                                color = if (favoriteUpdateMessage!!.contains("失败") ||
                                                    favoriteUpdateMessage!!.contains("中断") ||
                                                    favoriteUpdateMessage!!.contains("超时"))
                                                    MaterialTheme.colorScheme.error
                                                else MaterialTheme.colorScheme.onSurfaceVariant,
                                                style = MaterialTheme.typography.bodySmall)
                                            if (!favoriteUpdateMessage!!.startsWith("正在检查")) {
                                                TextButton(onClick = {
                                                    MangaFavoriteStartupCheck.release(ep.instanceId)
                                                    refresh(checkFavoritesAtStartup =
                                                        MangaFavoriteStartupCheck.claim(ep.instanceId))
                                                }, modifier = Modifier.testTag(
                                                    "favorite_update_retry")) { Text("重试检查") }
                                            }
                                        }
                                    }
                                }
                                items(visibleFavorites.size, key = { i ->
                                    "${visibleFavorites[i].source}:${visibleFavorites[i].comicId}"
                                }) { i ->
                                    val f = visibleFavorites[i]
                                    val edition = FavoriteEdition(f.source, f.comicId)
                                    FavoriteCard(f, ep, loader, removing = undo.busy(edition), onRemove = {
                                        undo.remove(favoriteWriter, ep.port, edition, f.title)
                                    }, onRetry = {
                                        scope.launch {
                                            val path = "/api/manga/favorites/check-updates/" +
                                                Uri.encode(f.source) + "/" + Uri.encode(f.comicId)
                                            val r = gateway.httpPost(ep.port, path)
                                            if (r.ok) refreshFavoritesAfterCheck()
                                            else favoriteUpdateMessage = EngineData.httpErrorMessage(r.body,
                                                fallback = "检查未启动（HTTP ${r.code}）")
                                        }
                                    }, onUnread = {
                                        onOpen(Dest.Manga(f.source, f.comicId, 0, 1,
                                            startChapterId = f.firstUnreadId, startLabel = f.firstUnreadLabel,
                                            requireChapterId = true))
                                    }) {
                                        onOpen(Dest.MangaDetail(f.source, f.comicId))
                                    }
                                }
                                if (favoritesError != null) {
                                    item {
                                        Column(verticalArrangement = Arrangement.spacedBy(WnSpace.xs)) {
                                            Text("收藏读取失败：$favoritesError",
                                                color = MaterialTheme.colorScheme.error,
                                                style = MaterialTheme.typography.bodySmall)
                                            TextButton(onClick = { refresh() }) { Text("重试读取") }
                                        }
                                    }
                                } else if (favorites.isEmpty()) {
                                    item { Text("暂无收藏漫画", color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        modifier = Modifier.padding(WnSpace.lg)) }
                                } else if (visibleFavorites.isEmpty()) {
                                    item(span = { GridItemSpan(maxLineSpan) }) {
                                        Column(Modifier.padding(WnSpace.md)) {
                                            Text("没有符合当前筛选的收藏")
                                            TextButton(onClick = {
                                                favoriteQuery = ""
                                                favoriteUnreadOnly = false
                                                failedChecksOnly = false
                                            }) { Text("清除筛选") }
                                        }
                                    }
                                }
                            }
                        }
                    }
                    if (pagerState.currentPage == 2) FavoriteUndoBar(undo, favoriteWriter, ep.port)
                }
            }
        }
    }
}

/** 最近阅读的漫画行：封面（本地优先接口；在线读过的也有阅读缓存封面）+ 标题 + 进度 + 时间 */
@Composable
private fun ShelfHistMangaRow(h: EngineData.MangaHistory, ep: EngineEndpoint,
                              loader: ImageLoader, onClick: () -> Unit) {
    WnHairlineCard(onClick = onClick) {
        Row(
            Modifier.padding(WnSpace.md),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(WnSpace.md),
        ) {
            WnCoverImage(
                url = ep.imageOrigin + h.coverPath.ifBlank { mangaPath(h.source, h.comicId, "/cover") },
                contentDescription = h.title,
                loader = loader,
                modifier = Modifier.width(56.dp).height(76.dp),
            )
            Column(Modifier.weight(1f)) {
                Text(h.title.ifBlank { h.comicId },
                    style = MaterialTheme.typography.bodyMedium, maxLines = 1,
                    overflow = TextOverflow.Ellipsis)
                Text(
                    (if (h.pos.isNotBlank()) "读到 ${h.pos}" else "第 ${h.idx + 1} 话") +
                        " · " + shelfTimeLabel(h.ts),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
                    overflow = TextOverflow.Ellipsis)
            }
        }
    }
}

/** 最近阅读时间（MM-dd HH:mm；ts<=0 如实说"时间未知"） */
private fun shelfTimeLabel(ts: Double): String {
    if (ts <= 0) return "时间未知"
    return try {
        java.text.SimpleDateFormat("MM-dd HH:mm", java.util.Locale.US)
            .format(java.util.Date((ts * 1000).toLong()))
    } catch (_: Throwable) {
        "时间未知"
    }
}

/**
 * 书架小说行（对齐 web 端书库卡片）：封面占位 + 实际下载状态徽标 +
 * 作者·章数 + 进度文案 + 阅读/下载双进度条。小说无封面数据源 → 灰底「暂无封面」。
 */
@Composable
private fun ShelfNovelRow(n: NovelItem, onClick: () -> Unit) {
    WnHairlineCard(onClick = onClick) {
        Row(
            Modifier.padding(WnSpace.md),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(WnSpace.md),
        ) {
            WnNoCover(Modifier.width(56.dp).height(76.dp))
            Column(Modifier.weight(1f),
                   verticalArrangement = Arrangement.spacedBy(WnSpace.xs)) {
                Row(verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                    Text(n.name, style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.SemiBold, maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false))
                    // 下载齐全不代表作品完结，也不能从部分下载推断任务正在运行。
                    val badge = n.downloadBadge
                    val badgeColor = when {
                        n.downloadComplete -> WnColors.ok
                        n.failed > 0 -> WnColors.danger
                        else -> WnColors.accent
                    }
                    Text(badge, style = MaterialTheme.typography.labelSmall,
                        color = badgeColor,
                        modifier = Modifier.clip(WnPillShape)
                            .border(1.dp, badgeColor, WnPillShape)
                            .padding(horizontal = 6.dp, vertical = 1.dp))
                }
                if (!isLocalPdf(n.key)) Text("${n.author.ifBlank { "佚名" }} · ${n.done}/${n.total} 章",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                Text(n.progressLabel, style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
                // 双进度条（对齐 web 端）：阅读进度 accent、下载进度 ok
                if (n.readRatio > 0) ShelfBar(n.readRatio, WnColors.accent)
                ShelfBar(n.percent, WnColors.ok)
            }
        }
    }
}

/** 细进度条（书架行内用）：surfaceVar 轨道 + 彩色填充，3dp 高 */
@Composable
private fun ShelfBar(ratio: Int, color: Color, modifier: Modifier = Modifier) {
    Box(modifier.fillMaxWidth().height(3.dp).clip(WnChipShape)
            .background(WnColors.surfaceVar)) {
        Box(Modifier.fillMaxWidth(ratio.coerceIn(0, 100) / 100f).fillMaxSize()
                .clip(WnChipShape).background(color))
    }
}

@Composable
private fun EmptyShelfImportButton(onClick: () -> Unit) {
    OutlinedButton(onClick = onClick, modifier = Modifier.testTag("empty_shelf_import")) { Text("导入与工具") }
}

/**
 * 空书架的首用入口：**全部原生**，且以漫画为默认内容类型（方向基线 §3.1 / P0-B）。
 *
 * 这里过去是单个"去搜索"按钮，直接打开桌面网页（`Dest.Web("/", "浏览与搜索")`）——
 * 用户截图里那个"原生外壳 + 桌面网页 + 回环地址失效"的首用界面就是它。
 * 内置源不需要导入，因此首用不需要任何网页步骤。
 */
@Composable
private fun EmptyShelf(onSearchManga: () -> Unit, onBrowseMangaSources: () -> Unit,
                       onSearchNovel: () -> Unit, onOpen: (Dest) -> Unit,
                       importBook: @Composable () -> Unit) =
    WnEmptyState(
        icon = Icons.AutoMirrored.Filled.MenuBook,
        modifier = Modifier.fillMaxSize().verticalScroll(rememberScrollState()),
        title = "书架还是空的",
        body = "内置漫画源与书源已随应用提供，无需导入规则，也不用连接电脑。",
    ) {
        importBook()
        ReadingStatsEntries(onOpen)
        OutlinedButton({ onOpen(Dest.MangaInbox) }, modifier = Modifier.testTag("open_manga_inbox")) {
            Text("追更收件箱")
        }
        Button(onClick = onSearchManga, modifier = Modifier.testTag("empty_shelf_search_manga")) {
            Text("搜漫画")
        }
        OutlinedButton(onClick = onBrowseMangaSources,
            modifier = Modifier.testTag("empty_shelf_browse_manga")) {
            Text("浏览内置漫画源")
        }
        TextButton(onClick = onSearchNovel, modifier = Modifier.testTag("empty_shelf_search_novel")) {
            Text("搜小说（另一种内容类型）")
        }
    }

@Composable
private fun MangaCard(m: MangaItem, ep: EngineEndpoint, loader: ImageLoader,
                       updateLabel: String? = null, modifier: Modifier = Modifier,
                       onClick: () -> Unit) {
    val shape = RoundedCornerShape(10.dp)
    Column(modifier.clip(shape).border(1.dp, WnColors.line, shape)
               .clickable { onClick() }
               .testTag("manga_cached:${m.source}:${m.comicId}")) {
        val url = if (m.coverPath.startsWith("/")) ep.imageOrigin + m.coverPath else m.coverPath
        if (url.isNotEmpty()) {
            AsyncImage(
                model = ImageRequest.Builder(LocalContext.current).data(url).build(),
                imageLoader = loader,
                contentDescription = m.title,
                modifier = Modifier.fillMaxWidth().height(120.dp).clip(shape)
                    .background(WnColors.surfaceVar),
                contentScale = androidx.compose.ui.layout.ContentScale.Crop,
            )
        } else {
            WnNoCover(Modifier.fillMaxWidth().height(120.dp).clip(shape))
        }
        Spacer(Modifier.height(WnSpace.xs))
        Column(Modifier.padding(horizontal = WnSpace.sm)) {
            Text(m.title, style = MaterialTheme.typography.bodySmall, maxLines = 2,
                overflow = TextOverflow.Ellipsis)
            mangaCopyOrigin(m.source)?.let { Text(it, style = MaterialTheme.typography.labelSmall) }
            Text(m.progressLabel, style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
                overflow = TextOverflow.Ellipsis)
            // 阅读进度条（对齐 web 端书库卡片）
            if (m.readRatio > 0) {
                Spacer(Modifier.height(WnSpace.xs))
                ShelfBar(m.readRatio, WnColors.accent)
            }
            if (updateLabel != null) {
                Text("有新话：" + updateLabel, style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.primary,
                    maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            Spacer(Modifier.height(WnSpace.sm))
        }
    }
}

internal fun mangaFavoriteUnreadBadgeLabel(unreadCount: Int): String? =
    unreadCount.takeIf { it > 0 }?.let { "未读 $it" }

@Composable
private fun FavoriteCard(f: MangaFavorite, ep: EngineEndpoint, loader: ImageLoader,
                         removing: Boolean, onRemove: () -> Unit, onRetry: () -> Unit,
                         onUnread: () -> Unit, onClick: () -> Unit) {
    Column(Modifier.clickable { onClick() }) {
        Box(Modifier.clip(RoundedCornerShape(6.dp))) {
            if (f.cover.isBlank()) {
                WnNoCover(Modifier.fillMaxWidth().aspectRatio(0.75f))
            } else {
                SubcomposeAsyncImage(model = remoteCoverUrl(ep, f.source, f.cover), contentDescription = f.title,
                    imageLoader = loader, modifier = Modifier.fillMaxWidth().aspectRatio(0.75f),
                    contentScale = androidx.compose.ui.layout.ContentScale.Crop,
                    error = { WnNoCover(Modifier.fillMaxSize()) })
            }
            mangaFavoriteUnreadBadgeLabel(f.unreadCount)?.let { unreadLabel ->
                Text(unreadLabel, color = WnColors.onAccent,
                    style = MaterialTheme.typography.labelSmall,
                    modifier = Modifier.align(Alignment.TopStart)
                        .background(WnColors.accent).padding(3.dp, 1.dp))
            }
        }
        Text(f.title, style = MaterialTheme.typography.bodySmall, maxLines = 2,
            overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(vertical = WnSpace.sm))
        if (f.latestLabel.isNotBlank()) {
            Text("最新 · ${f.latestLabel}", style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
                overflow = TextOverflow.Ellipsis)
        }
        if (f.lastCheckError.isNotBlank()) {
            Text(f.lastCheckError, style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.error, maxLines = 3, overflow = TextOverflow.Ellipsis)
            TextButton(onClick = onRetry) { Text("重试这部") }
        }
        if (f.firstUnreadId.isNotBlank()) {
            TextButton(onClick = onUnread) {
                Text("读首个未读 · ${f.firstUnreadLabel.ifBlank { "未命名章节" }}",
                    maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
        }
        TextButton(enabled = !removing, onClick = onRemove,
            modifier = Modifier.semantics { contentDescription = "移出收藏《${f.title}》（${f.source}）" }
                .testTag("favorite_remove:${f.source}:${f.comicId}")) { Text("移出收藏") }
    }
}

@Composable
private fun SectionTitle(t: String) = WnSectionHeader(t)

@Composable
private fun ListRow(title: String, subtitle: String, modifier: Modifier = Modifier,
                    onClick: () -> Unit) =
    WnHairlineCard(modifier, onClick = onClick) {
        Column(Modifier.padding(WnSpace.md)) {
            Text(title, style = MaterialTheme.typography.bodyMedium, maxLines = 1,
                overflow = TextOverflow.Ellipsis)
            Text(subtitle, style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
                overflow = TextOverflow.Ellipsis)
        }
    }

// ── 浏览 / 下载 / 设置 ───────────────────────────────────────

@Composable
internal fun BrowseScreen(gateway: EngineGateway, ep: EngineEndpoint,
                         onOpen: (Dest) -> Unit, diagnosticsOnly: Boolean = false) {
    var sources by remember { mutableStateOf<List<MangaSource>>(emptyList()) }
    var sampleSource by remember { mutableStateOf<MangaSource?>(null) }
    var msg by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    suspend fun reload() {
        val r = withContext(Dispatchers.IO) { gateway.httpText(ep.port, "/api/manga/sources") }
        sources = EngineData.sources(r.body)
    }
    LaunchedEffect(ep, diagnosticsOnly) { if (diagnosticsOnly) reload() }
    LazyColumn(Modifier.fillMaxSize().testTag("browse_list"), contentPadding = PaddingValues(12.dp),
               verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (!diagnosticsOnly) {
        item { SectionTitle("发现漫画") }
        item {
            ListRow("搜漫画", "按作品名或作者查找，选择喜欢的来源") {
                onOpen(Dest.MangaSearch())
            }
        }
        item {
            ListRow("内置漫画源", "选择来源，浏览分类与作品") {
                onOpen(Dest.MangaSources)
            }
        }
        item {
            ListRow("探索（漫画分类 / 小说榜单）", "按题材、地区与热度发现作品") {
                onOpen(Dest.Explore)
            }
        }
        item { SectionTitle("小说") }
        item {
            ListRow("搜小说", "查找作品，加入书架后随时阅读") {
                onOpen(Dest.NovelSearch)
            }
        }
        item { SectionTitle("常用与订阅") }
        item { ListRow("来源分组", "在常用来源中搜索") { onOpen(Dest.SourceGroups) } }
        item { ListRow("已保存的搜索", "重新打开搜索或分类") { onOpen(Dest.SavedSearches) } }
        item { ListRow("发现订阅", "查看已订阅的搜索与分类") { onOpen(Dest.DiscoveryFeed) } }
        item { ListRow("RSS 订阅", "阅读自己添加的 RSS 或 Atom 信息源", Modifier.testTag("rss_open")) { onOpen(Dest.Rss) } }
        item { SectionTitle("本人文件与书库") }
        item { ListRow("家庭书库", "连接 Komga，浏览账号可访问的书库", Modifier.testTag("home_library_open")) {
            onOpen(Dest.HomeLibraries())
        } }
        item { ListRow("个人 S3 书库", "浏览指定桶和前缀，取回所选作品", Modifier.testTag("private_s3")) {
            onOpen(Dest.Web("/private-files?kind=s3", "个人 S3 书库"))
        } }
        item { ListRow("局域网书库 · SMB", "浏览本人 SMB 3 共享，取回所选作品", Modifier.testTag("private_smb")) {
            onOpen(Dest.Web("/private-files?kind=smb", "局域网书库 · SMB"))
        } }
        item { ListRow("私有文件 · WebDAV", "浏览授权目录，取回所选作品", Modifier.testTag("private_dav")) {
            onOpen(Dest.Web("/private-files", "私有文件"))
        } }
        }
        if (diagnosticsOnly) {
        item {
            SectionTitle("漫画源能力（依赖判定与实测结论分开呈现，不假装全部可用）")
            Row(verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(
                    onClick = {
                        scope.launch {
                            busy = true
                            msg = "正在启动漫画源验证…"
                            try {
                            val start = gateway.httpPost(ep.port, "/api/manga/sources/verify",
                                org.json.JSONObject().put("limit", 4).toString())
                            val startBody = runCatching { org.json.JSONObject(start.body) }.getOrNull()
                            if (start.code != 202 && start.code != 200) {
                                msg = "启动失败：HTTP ${start.code}，可重试"
                                return@launch
                            }
                            val already = startBody?.opt("already_running") == true
                            if (startBody?.opt("started") != true && !already) {
                                msg = "启动响应无效，未确认验证已启动，可重试"
                                return@launch
                            }
                            if (already) {
                                msg = "已有一轮验证在跑，跟随它的进度"
                            }
                            var done = false
                            for (i in 0 until 150) {
                                kotlinx.coroutines.delay(2000)
                                val st = gateway.httpText(ep.port, "/api/manga/sources/verify/status")
                                if (st.code !in 200..299) {
                                    msg = "读取验证进度失败：HTTP ${st.code}；后台可能仍在运行，可重试查看"
                                    return@launch
                                }
                                val o = runCatching {
                                    org.json.JSONObject(st.body)
                                }.getOrNull()
                                val validCounts = o?.opt("done") is Number && o.opt("total") is Number &&
                                    o.optInt("done", -1) >= 0 && o.optInt("total", -1) >= o.optInt("done")
                                if (o == null || o.optString("status") !in listOf("running", "error", "done") ||
                                    (o.optString("status") != "error" && !validCounts) ||
                                    (o.optString("status") == "done" && o.optInt("done") != o.optInt("total"))) {
                                    msg = "验证进度响应无效，未确认完成；可重试查看"
                                    return@launch
                                }
                                val s2 = o.optString("status")
                                if (s2 == "running") {
                                    msg = "验证中 ${o.optInt("done")}/${o.optInt("total")}：" +
                                        o.optString("current")
                                    continue
                                }
                                if (s2 == "error") {
                                    msg = "验证异常：${o.optString("error")}"
                                    return@launch
                                }
                                done = true
                                break
                            }
                            if (!done) msg = "验证仍在后台进行（可稍后刷新）"
                            reload()
                            if (done) msg = "本轮验证已完成，结果已更新；各源是否可用请查看实测结论"
                            } catch (cancelled: kotlinx.coroutines.CancellationException) {
                                throw cancelled
                            } catch (_: Exception) {
                                msg = "验证连接中断，未确认完成；可重试查看"
                            } finally {
                                busy = false
                            }
                        }
                    },
                    enabled = !busy,
                ) { Text(if (busy) "验证中…" else "实测下一批漫画源") }
                Text(
                    "已实测通过 ${sources.count { it.verifyStatus == "verified" }} / " +
                        "共 ${sources.size}",
                    style = MaterialTheme.typography.labelSmall,
                    color = WnColors.inkDim,
                )
            }
            msg?.let {
                Spacer(Modifier.height(4.dp))
                Text(it, style = MaterialTheme.typography.labelSmall,
                     color = MaterialTheme.colorScheme.primary)
            }
            Spacer(Modifier.height(4.dp))
        }
        if (sources.isEmpty()) item { Text("（暂无源信息）", style = MaterialTheme.typography.bodySmall) }
        items(sources) { s ->
            // 过去这里是空回调（点了没反应）。现在进原生"源页"：
            // 能力/实测结论 + 该源自己声明的分类 → 分类结果 → 详情 → 阅读。
            ListRow("${s.name}  ·  ${statusLabel(s.status)}",
                "依赖：${s.reason.ifBlank { "满足" }}；实测：${s.verifyLabel}") {
                onOpen(Dest.MangaSource(s.key, s.name))
            }
            TextButton(onClick = { sampleSource = s }, modifier = Modifier.testTag("sample_${s.key}")) {
                Text("验证首图")
            }
        }
        item {
            Spacer(Modifier.height(6.dp))
            Text(
                "「实测」来自逐源功能验证（搜索 → 详情/目录 → 章节图片 → 真实取一张图）；" +
                    "没有实测过的源显示「未实测」，不代表不可用、也不代表可用。" +
                    "点上面的按钮即可在本机跑下一批实测，不需要打开网页。",
                style = MaterialTheme.typography.labelSmall,
                color = WnColors.inkDim,
            )
        }
        }
    }
    sampleSource?.let { source ->
        SourceSampleDialog(gateway, ep, "/api/manga/sources/${Uri.encode(source.key)}/sample-check",
                           "${source.name} · 验证首图") {
            sampleSource = null
            scope.launch { reload() }
        }
    }
}

@Composable
internal fun MangaDiagnosticsScreen(gateway: EngineGateway, ep: EngineEndpoint,
                                    onOpen: (Dest) -> Unit, onBack: () -> Unit) {
    Scaffold(topBar = {
        TopAppBar(title = { Text("漫画源诊断") }, navigationIcon = {
            TextButton(onClick = onBack, modifier = Modifier.testTag("manga_diagnostics_back")) { Text("返回") }
        })
    }) { padding ->
        Box(Modifier.padding(padding)) { BrowseScreen(gateway, ep, onOpen, diagnosticsOnly = true) }
    }
}

private fun statusLabel(s: String) = when (s) {
    "supported" -> "可用"
    "degraded" -> "部分可用"
    "unsupported" -> "不可用"
    "pending", "unknown" -> "待验证"
    else -> s
}

@Composable
private fun SettingsScreen(gateway: EngineGateway, ep: EngineEndpoint,
                           onOpen: (Dest) -> Unit) {
    val scope = rememberCoroutineScope()
    var summary by remember { mutableStateOf<Triple<String, String, List<String>>?>(null) }
    var busy by remember { mutableStateOf(false) }
    // SAF 保存回调与"生成按钮"不在同一作用域：待写入文本放这里（避免在回调里再发一次请求）
    var diagPending by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(ep) {
        val r = withContext(Dispatchers.IO) { gateway.httpText(ep.port, EngineGateway.STATUS_PATH) }
        summary = EngineData.engineSummary(r.body)
    }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(12.dp)) {
        SectionTitle("隐私")
        AppLockSettings()
        ListRow("个人助手授权", "为本机 MCP 客户端选择书目和笔记", Modifier.testTag("assistant_access")) {
            onOpen(Dest.Web("/settings/assistant", "个人助手授权"))
        }
        AdvisoryPreferencesButton(gateway, ep)
        SectionTitle("高级 · 诊断")
        val s = summary
        Text("引擎状态：${s?.first ?: "…"}    HTTP 服务：${s?.second ?: "…"}",
            style = MaterialTheme.typography.bodySmall)
        Text("端口：${ep.port}    实例：${ep.instanceId.take(8)}",
            style = MaterialTheme.typography.bodySmall)
        Text("Python：3.13（内嵌）", style = MaterialTheme.typography.bodySmall)
        // 产物基线（P0-A）：版本 + 源码 revision + 构建时间，用户截图可直接核对
        Text(BuildInfo.summary, style = MaterialTheme.typography.bodySmall,
            color = WnColors.inkDim,
            modifier = Modifier.testTag("build_info"))
        if (!s?.third.isNullOrEmpty()) {
            Spacer(Modifier.height(6.dp))
            Text("缺少的可选能力：${s!!.third.joinToString("、")}",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.error)
            Text("受影响的源已标注为「部分可用/不可用」；小说搜索与已下载内容不受影响。",
                style = MaterialTheme.typography.labelSmall,
                color = WnColors.inkDim)
        }
        Spacer(Modifier.height(8.dp))
        // 导出脱敏诊断（方向基线 §7.1）：用户在手机上导一次，就能定位故障分层
        var diagMsg by remember { mutableStateOf<String?>(null) }
        // 一键测速结果（0.71.0）：在真机上量出「哪一段慢、走哪条传输」，
        // 用户点一下就拿到可行动的数字，不必靠复述。
        var speedMsg by remember { mutableStateOf<String?>(null) }
        var speedBusy by remember { mutableStateOf(false) }
        var diagBusy by remember { mutableStateOf(false) }
        val diagCtx = LocalContext.current
        val diagSaver = rememberLauncherForActivityResult(
            ActivityResultContracts.CreateDocument("text/plain")
        ) { uri: android.net.Uri? ->
            val pending = diagPending
            if (uri == null) {
                diagMsg = "已取消导出"
            } else if (pending == null) {
                diagMsg = "没有待写入的诊断文本（请重试）"
            } else {
                scope.launch {
                    diagMsg = try {
                        val bytes = withContext(Dispatchers.IO) {
                            val out = diagCtx.contentResolver.openOutputStream(uri, "w")
                                ?: throw IllegalStateException("系统未返回可写流")
                            out.use { it.write(pending.toByteArray(Charsets.UTF_8)) }
                            pending.toByteArray(Charsets.UTF_8).size
                        }
                        "诊断报告已保存（${Export.human(bytes.toLong())}）；" +
                            "把它发出来即可定位故障分层"
                    } catch (t: Throwable) {
                        "保存失败：${t.message ?: t.javaClass.simpleName}"
                    }
                }
            }
        }
        OutlinedButton(
            onClick = {
                diagBusy = true; diagMsg = "正在收集诊断信息…"
                scope.launch {
                    val r = gateway.httpText(ep.port, "/api/diagnostics/report")
                    if (!r.ok) {
                        val why = runCatching {
                            org.json.JSONObject(r.body).optString("error")
                        }.getOrDefault("")
                        diagMsg = "生成失败：HTTP ${r.code}" +
                            (if (why.isNotBlank()) " · $why" else "")
                        diagBusy = false
                        return@launch
                    }
                    val serverText = runCatching {
                        org.json.JSONObject(r.body).optString("text")
                    }.getOrDefault("")
                    if (serverText.isBlank()) {
                        diagMsg = "生成失败：服务端返回空报告"
                        diagBusy = false
                        return@launch
                    }
                    // App 侧补上产物基线与设备信息（服务端看不到这些）
                    val head = buildString {
                        append("=== 应用与设备（App 侧补充）===").append('\n')
                        append(BuildInfo.summary).append('\n')
                        append("设备：").append(android.os.Build.MANUFACTURER).append(' ')
                            .append(android.os.Build.MODEL).append('\n')
                        append("系统：Android ").append(android.os.Build.VERSION.RELEASE)
                            .append("（API ").append(android.os.Build.VERSION.SDK_INT).append("）")
                            .append(" · ").append(android.os.Build.SUPPORTED_ABIS.joinToString(","))
                            .append('\n')
                        append("导出时应用默认网络：").append(NetState.reportRoute(diagCtx)).append('\n')
                        append("引擎地址：127.0.0.1:").append(ep.port)
                            .append("（实例 ").append(ep.instanceId.take(8)).append("）").append('\n')
                        append('\n')
                    }
                    diagPending = head + serverText
                    diagBusy = false
                    val name = Export.safeFileName(
                        "webnovel诊断-${BuildConfig.VERSION_NAME}-" +
                            java.text.SimpleDateFormat("yyyyMMdd-HHmm", java.util.Locale.US)
                                .format(java.util.Date()) + ".txt",
                        "webnovel-diagnostics.txt")
                    diagSaver.launch(name)
                }
            },
            enabled = !diagBusy,
            modifier = Modifier.testTag("export_diagnostics"),
        ) { Text(if (diagBusy) "收集中…" else "导出诊断报告") }
        diagMsg?.let {
            Spacer(Modifier.height(4.dp))
            Text(it, style = MaterialTheme.typography.labelSmall,
                color = WnColors.inkDim)
        }
        Spacer(Modifier.height(8.dp))
        OutlinedButton(
            onClick = {
                speedBusy = true; speedMsg = null
                scope.launch {
                    val r = gateway.httpText(ep.port, "/api/diagnostics/latency?source=jm")
                    speedMsg = if (r.ok) {
                        // 只取 text 字段（用全限定名，避免再加 import）
                        val txt = runCatching {
                            org.json.JSONObject(r.body).optString("text")
                        }.getOrNull().orEmpty()
                        txt.ifBlank { r.body.take(300) }
                    } else {
                        "测速失败：HTTP ${r.code}" + if (r.body.isNotBlank()) " · ${r.body.take(120)}" else ""
                    }
                    speedBusy = false
                }
            },
            enabled = !speedBusy,
            modifier = Modifier.testTag("measure_latency"),
        ) { Text(if (speedBusy) "正在依次测试搜索、详情、章节和首图…" else "一键测速（禁漫阅读链路）") }
        speedMsg?.let {
            Spacer(Modifier.height(4.dp))
            Text(it, style = MaterialTheme.typography.labelSmall,
                color = WnColors.inkDim)
        }
        Spacer(Modifier.height(12.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = {
                busy = true
                scope.launch {
                    try { gateway.changeEngine(restart = false) } finally { busy = false }
                }
            }, enabled = !busy) { Text("停止引擎") }
            OutlinedButton(onClick = {
                busy = true
                scope.launch {
                    try { gateway.changeEngine(restart = true) } finally { busy = false }
                }
            }, enabled = !busy) { Text("重启引擎") }
        }
        Spacer(Modifier.height(12.dp))
        SectionTitle("任务恢复（引擎重启/被系统限制之后）")
        var tasks by remember { mutableStateOf<List<EngineData.TaskItem>>(emptyList()) }
        var recMsg by remember { mutableStateOf<String?>(null) }
        var recBusy by remember { mutableStateOf(false) }
        LaunchedEffect(ep) {
            val r = withContext(Dispatchers.IO) { gateway.httpText(ep.port, "/api/tasks") }
            tasks = EngineData.tasks(r.body)
        }
        val recoverable = tasks.filter { it.status == "paused" || it.status == "stopped" || it.status == "error" }
        Text(
            if (tasks.isEmpty()) "当前没有任务记录"
            else "可恢复任务 ${recoverable.size} 个（小说 ${recoverable.count { !it.isManga }} / " +
                "漫画 ${recoverable.count { it.isManga }}）；进行中 ${tasks.count { it.running }} 个",
            style = MaterialTheme.typography.bodySmall,
        )
        Text(
            "引擎重启会把中断的任务收敛为「已停止」并保留记录，不会自动续跑——" +
                "是否继续由你决定，避免在不知情的情况下消耗流量。",
            style = MaterialTheme.typography.labelSmall, color = WnColors.inkDim,
        )
        Spacer(Modifier.height(6.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(
                onClick = {
                    recBusy = true
                    scope.launch {
                        var novel = 0
                        var manga = 0
                        for (t in recoverable) {
                            if (t.isManga) {
                                val r = gateway.httpPost(ep.port,
                                    "/api/manga/download/resume?source=${Uri.encode(t.mangaSource)}" +
                                        "&cid=${Uri.encode(t.mangaComicId)}")
                                if (r.ok) manga++
                            } else {
                                val r = gateway.httpPost(ep.port,
                                    "/api/tasks/${Uri.encode(t.id)}/resume")
                                if (r.ok) novel++
                            }
                        }
                        recMsg = "已请求恢复：小说 $novel 个、漫画 $manga 个（失败的不计入）"
                        val r = gateway.httpText(ep.port, "/api/tasks")
                        tasks = EngineData.tasks(r.body)
                        recBusy = false
                    }
                },
                enabled = !recBusy && recoverable.isNotEmpty(),
            ) { Text(if (recBusy) "恢复中…" else "全部恢复（${recoverable.size}）") }
            OutlinedButton(onClick = {
                scope.launch {
                    val r = gateway.httpText(ep.port, "/api/tasks")
                    tasks = EngineData.tasks(r.body)
                    recMsg = "已刷新任务列表"
                }
            }, enabled = !recBusy) { Text("刷新") }
        }
        recMsg?.let {
            Spacer(Modifier.height(4.dp))
            Text(it, style = MaterialTheme.typography.labelSmall,
                 color = MaterialTheme.colorScheme.primary)
        }

        Spacer(Modifier.height(12.dp))
        SectionTitle("外观")
        DetailAccentEntry()
        Spacer(Modifier.height(12.dp))
        SectionTitle("阅读设置")
        ListRow("阅读设置", "字号/行距/主题；漫画纵向连续或横向翻页") {
            onOpen(Dest.ReaderPrefs)
        }
        Text("设置立刻生效并保存在本机，引擎重启或失败都不会丢。",
            style = MaterialTheme.typography.labelSmall, color = WnColors.inkDim)

        Spacer(Modifier.height(12.dp))
        SectionTitle("通知")
        ChapterNoticeControl(gateway, ep)
        Spacer(Modifier.height(12.dp))
        SectionTitle("家庭书库")
        ListRow("阅读器邮箱", "设置电子书收件地址和发件服务器") {
            onOpen(Dest.Web("/settings/reader-mail", "阅读器邮箱"))
        }

        Spacer(Modifier.height(12.dp))
        SectionTitle("入库规则")
        ListRow("自动标签", "管理新入库作品的赋标规则，预览旧书后可回填",
            modifier = Modifier.testTag("auto_tags_entry")) { onOpen(Dest.AutoTagRules) }

        Spacer(Modifier.height(12.dp))
        SectionTitle("书源与数据")
        ListRow("书源管理", "启用/停用、逐源校验、从文件导入、删除") {
            onOpen(Dest.Sources)
        }
        ListRow("存储管理", "查看存储占用、清理缓存、核对不同作品中的相同文件") {
            onOpen(Dest.Storage)
        }
        ListRow("私人阅读备份", "在本人设备间手动导出、核对和导入阅读记录", Modifier.testTag("reading_sync_entry")) {
            onOpen(Dest.Web("/settings/reading-sync", "私人阅读备份"))
        }
        ListRow("备份与恢复", "书源、阅读进度、漫画收藏（不含正文与图片）") {
            onOpen(Dest.Backup)
        }

        Spacer(Modifier.height(12.dp))
        SectionTitle("高级与诊断")
        ListRow("漫画源诊断", "查看依赖、实测结果，手动运行书源检查",
            modifier = Modifier.testTag("manga_diagnostics_entry")) {
            onOpen(Dest.MangaDiagnostics)
        }
        Text("下面这个网页只是诊断与兜底入口（书源规则编辑、任务原始列表），" +
            "不是日常使用界面：搜索、详情、阅读、下载、浏览都走原生页面，不需要网页。",
            style = MaterialTheme.typography.labelSmall, color = WnColors.inkDim)
        Spacer(Modifier.height(6.dp))
        ListRow("打开网页诊断页", "带 ?mobile=1：不加载桌面局域网地址提示") {
            onOpen(Dest.Web("/?mobile=1", "网页诊断"))
        }
    }
}

// ── 内嵌阅读器（仅回环 + 已注入会话 Cookie）──────────────────

// Restored links in the general-purpose diagnostics WebView must not reopen retired local pages.
internal fun retiredLibraryRoute(uri: Uri, port: Int): Boolean {
    if (uri.scheme != "http" || uri.host !in setOf("localhost", "127.0.0.1") || uri.port != port) return false
    val route = uri.pathSegments
    val books = if (route.firstOrNull() == "api") route.drop(1) else route
    return route.firstOrNull() == "borrow" ||
        (books.firstOrNull() == "books" && books.getOrNull(2) == "buddy-notes")
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
private fun ReaderWebView(gateway: EngineGateway, ep: EngineEndpoint, path: String,
                          title: String, onBack: () -> Unit, onOpenLocal: (Dest) -> Unit) {
    val sourceFileChooser = rememberMangaSourceFileChooser(ep.origin)
    val saveReadingBackup = rememberPrivateBackupSave(gateway, ep)
    var cookieReady by remember { mutableStateOf(false) }

    // 复用网关唯一的 Cookie 注入实现（等待回调完成；不在此处复制一份属性串）
    LaunchedEffect(ep, path) { cookieReady = gateway.installCookie(ep) }

    Scaffold(topBar = {
        TopAppBar(title = { Text(title, maxLines = 1, overflow = TextOverflow.Ellipsis) },
            navigationIcon = { TextButton(onClick = onBack) { Text("← 返回") } })
    }) { pad ->
        Box(Modifier.padding(pad).fillMaxSize()) {
            if (!cookieReady) {
                Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() }
            } else {
                AndroidView(factory = { ctx ->
                    WebView(ctx).apply {
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        settings.allowFileAccess = false
                        settings.allowContentAccess = false
                        settings.cacheMode = WebSettings.LOAD_DEFAULT
                        settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                        webChromeClient = sourceFileChooser
                        webViewClient = object : WebViewClient() {
                            override fun shouldInterceptRequest(v: WebView, req: WebResourceRequest): WebResourceResponse? {
                                if (!retiredLibraryRoute(req.url, ep.port)) return super.shouldInterceptRequest(v, req)
                                return WebResourceResponse("text/plain", "UTF-8", 410, "Gone",
                                    mapOf("Cache-Control" to "no-store"), "该功能已停用".byteInputStream())
                            }
                            override fun shouldOverrideUrlLoading(v: WebView, req: WebResourceRequest): Boolean {
                                val u = req.url
                                if (retiredLibraryRoute(u, ep.port)) return true
                                if (path == "/settings/reading-sync" && req.isForMainFrame &&
                                    v.url?.let(Uri::parse)?.let { it.encodedAuthority == u.encodedAuthority && it.path == path } == true && u.scheme == "http" && u.host == "127.0.0.1" &&
                                    u.port == ep.port && u.path == "/settings/reading-sync/save") {
                                    saveReadingBackup(u)
                                    return true
                                }
                                if (path.substringBefore('?') == "/private-files" && u.scheme == "http" && u.host == "127.0.0.1" &&
                                    u.port == ep.port && req.isForMainFrame) {
                                    if (u.path == "/novel_detail") u.getQueryParameter("key")?.let {
                                        onOpenLocal(Dest.Detail(it, localCatalog = true)); return true
                                    }
                                    if (u.path == "/manga_detail" && (u.getQueryParameter("catalog") == "local" ||
                                            u.getQueryParameter("source") == "private_cbz")) {
                                        val source = u.getQueryParameter("source")
                                        val id = u.getQueryParameter("id")
                                        if (!source.isNullOrBlank() && !id.isNullOrBlank()) {
                                            onOpenLocal(Dest.MangaDetail(source, id,
                                                localCatalog = u.getQueryParameter("catalog") == "local")); return true
                                        }
                                    }
                                }
                                if (u.host == "127.0.0.1" || u.host == "localhost") return false
                                return try {
                                    ctx.startActivity(android.content.Intent(
                                        android.content.Intent.ACTION_VIEW, u)); true
                                } catch (t: Throwable) { true }
                            }
                            override fun onReceivedSslError(v: WebView, h: SslErrorHandler,
                                                            e: android.net.http.SslError) {
                                h.cancel()   // 证书错误直接拒绝（设计 §8）
                            }
                        }
                        // 手机网页一律带 mobile=1：不加载桌面局域网地址发现脚本
                        // （那条"当前页面地址已失效"的误报来自它）。
                        val sep = if (path.contains("?")) "&" else "?"
                        loadUrl(ep.origin + path + sep + "mobile=1")
                    }
                }, modifier = Modifier.fillMaxSize())
            }
        }
    }
}
