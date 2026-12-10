@file:OptIn(ExperimentalMaterial3Api::class, androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package com.webnovel.mobile

import android.graphics.drawable.Drawable
import android.net.Uri
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.rememberTransformableState
import androidx.compose.foundation.gestures.transformable
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.platform.LocalInputModeManager
import androidx.compose.ui.platform.LocalAccessibilityManager
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.semantics
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.aspectRatio
import androidx.activity.compose.BackHandler
import androidx.compose.runtime.DisposableEffect
import androidx.compose.foundation.layout.fillMaxHeight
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
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.PagerState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import coil.compose.SubcomposeAsyncImage
import coil.compose.SubcomposeAsyncImageContent
import coil.request.ImageRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import org.json.JSONObject

/** 漫画相关路径：source / comic_id / chapter_id 都可能是非 ASCII，必须转义 */
internal fun mangaPath(source: String, comicId: String, suffix: String = ""): String =
    "/api/manga/${Uri.encode(source)}/${Uri.encode(comicId)}$suffix"

private fun readerChapterUrls(source: String, comicId: String, chapterId: String, localCatalog: Boolean) =
    mangaPath(source, comicId, "/chapter/${Uri.encode(chapterId)}/urls?prefetch=0") +
        (if (source == "local_cbz") "&joined=1&split=1" else "") +
        if (localCatalog) "&catalog=local" else ""

private fun mangaBookHistoryPath(source: String, comicId: String) =
    "/api/manga/history?source=${Uri.encode(source)}&comic_id=${Uri.encode(comicId)}"

private fun downloadStartMessage(response: HttpText, success: String): String {
    if (!response.ok) return "创建失败：HTTP ${response.code} ${response.body.take(80)}"
    val favorited = runCatching {
        JSONObject(response.body).optBoolean("favorited", true)
    }.getOrDefault(true)
    return if (favorited) success
    else "$success；但自动收藏失败，请稍后手动收藏"
}

internal data class MangaFavoriteMutationResult(
    val success: Boolean,
    val favorited: Boolean,
    val message: String,
)

/** Require both a successful HTTP response and the API's explicit business success. */
internal fun mangaFavoriteMutationResult(
    response: HttpText,
    adding: Boolean,
    wasFavorited: Boolean,
): MangaFavoriteMutationResult {
    val body = runCatching { JSONObject(response.body) }.getOrNull()
    val success = response.ok && body?.optBoolean("ok", false) == true
    if (success) {
        val favorited = if (adding) body?.optBoolean("favorited", true) != false else false
        return MangaFavoriteMutationResult(
            success = true,
            favorited = favorited,
            message = if (favorited) "已加入收藏" else "已取消收藏",
        )
    }
    val detail = body?.optString("error")?.takeIf { it.isNotBlank() }
        ?: body?.optString("message")?.takeIf { it.isNotBlank() }
        ?: if (response.code > 0) "HTTP ${response.code}" else "连接失败"
    return MangaFavoriteMutationResult(
        success = false,
        favorited = wasFavorited,
        message = "收藏操作失败：$detail",
    )
}

internal fun isLocalMangaCover(url: String): Boolean = url.startsWith("/") && !url.startsWith("//")

private fun MangaDetail.primaryCover(ep: EngineEndpoint, localCatalog: Boolean): String {
    val catalogPath = mangaPath(source, comicId, "/cover")
    val path = coverDisplayPath.takeIf(::isLocalMangaCover) ?: catalogPath
    return ep.imageOrigin + mangaDetailCoverUrl(path, localCatalog && path.substringBefore('?') == catalogPath)
}

internal fun mangaDetailCoverUrl(url: String, localCatalog: Boolean): String =
    if (localCatalog) enforceLocalCatalog(url) else url

/** 把服务端返回的本机 API 图片路径收敛到严格本地目录，保留其它查询参数。 */
internal fun enforceLocalCatalog(url: String): String {
    val path = url.substringBefore('?')
    val params = url.substringAfter('?', "").split('&')
        .filter { it.isNotBlank() && !it.startsWith("catalog=") }
        .toMutableList()
    params += "catalog=local"
    return "$path?${params.joinToString("&")}"
}

internal fun appendImageRetry(url: String, tick: Int): String =
    if (tick <= 0) url else url + (if ('?' in url) "&" else "?") + "r=$tick"

/**
 * 单页图片地址解析（/urls 条目 + 重试代次 → 最终加载地址）：
 * 本地直出/懒下载通道走本机引擎；源站 CDN 首次直连、失败后降级服务器代理。
 * 可见页与预读共用缓存键。
 */
internal fun resolveMangaPageUrl(port: Int, source: String, comicId: String,
                                 chapterId: String, entry: MangaPageEntry?,
                                 index: Int, tick: Int,
                                 localCatalog: Boolean = false): String = when {
    entry == null ->
        "http://127.0.0.1:$port" +
            mangaPath(source, comicId, "/chapter/${Uri.encode(chapterId)}/img/$index") +
            (if (localCatalog) "?catalog=local" else "") +
            (if (tick > 0) (if (localCatalog) "&" else "?") + "r=$tick" else "")
    entry.url.startsWith("/api/") -> {
        val apiUrl = if (localCatalog) enforceLocalCatalog(entry.url) else entry.url
        appendImageRetry("http://127.0.0.1:$port$apiUrl", tick)
    }
    // 本地目录是严格离线入口：即使旧服务端/异常缓存返了 CDN，也只向本机
    // catalog=local 图片端点请求；缺页时由引擎返回明确 404，而非 Coil 直连公网。
    localCatalog -> appendImageRetry(
        "http://127.0.0.1:$port" + mangaPath(source, comicId,
            "/chapter/${Uri.encode(chapterId)}/img/$index?catalog=local"), tick)
    tick == 0 -> entry.url
    else ->
        "http://127.0.0.1:$port" + mangaPath(source, comicId,
            "/chapter/${Uri.encode(chapterId)}/proxy?u=${Uri.encode(entry.url)}")
}

/**
 * 阅读秒开缓存：详情页预载的「详情」与「章节 /urls」（TTL 60s、上限 24 条）。
 * 用户从详情页点「开始/继续阅读」时，阅读器免去两次串行回环往返（详情 + urls），
 * 页面图片由阅读器按实际视口加载。
 */
internal object MangaReadCache {
    private const val TTL_MS = 60_000L
    private const val MAX_ENTRIES = 24
    private val lock = Any()
    private val details = LinkedHashMap<String, Pair<Long, MangaDetail>>()
    private val urls = LinkedHashMap<String, Pair<Long, MangaChapterPages>>()

    private fun <T> get(map: LinkedHashMap<String, Pair<Long, T>>, key: String): T? =
        synchronized(lock) {
            val e = map[key] ?: return null
            if (System.currentTimeMillis() - e.first > TTL_MS) {
                map.remove(key); null
            } else e.second
        }

    private fun <T> put(map: LinkedHashMap<String, Pair<Long, T>>, key: String, v: T) {
        synchronized(lock) {
            map[key] = System.currentTimeMillis() to v
            while (map.size > MAX_ENTRIES) {
                map.remove(map.entries.first().key)
            }
        }
    }

    private fun dk(source: String, comicId: String, localCatalog: Boolean) =
        "$source|$comicId|local=$localCatalog"
    private fun uk(source: String, comicId: String, chapterId: String,
                   localCatalog: Boolean) = "$source|$comicId|$chapterId|local=$localCatalog"

    fun getDetail(source: String, comicId: String,
                  localCatalog: Boolean = false): MangaDetail? =
        get(details, dk(source, comicId, localCatalog))
    fun putDetail(source: String, comicId: String, d: MangaDetail,
                  localCatalog: Boolean = false) =
        put(details, dk(source, comicId, localCatalog), d)
    fun getUrls(source: String, comicId: String, chapterId: String,
                localCatalog: Boolean = false): MangaChapterPages? =
        get(urls, uk(source, comicId, chapterId, localCatalog))
    fun putUrls(source: String, comicId: String, chapterId: String, p: MangaChapterPages,
                localCatalog: Boolean = false) =
        put(urls, uk(source, comicId, chapterId, localCatalog), p)

    fun invalidateChapterUrls(source: String, comicId: String, chapterId: String) = synchronized(lock) {
        urls.remove(uk(source, comicId, chapterId, false))
        urls.remove(uk(source, comicId, chapterId, true))
    }

    fun invalidateMetadata(source: String, comicId: String) = synchronized(lock) {
        for (alias in OfflineStore.mangaSourceAliases(source)) {
            details.remove(dk(alias, comicId, false))
            details.remove(dk(alias, comicId, true))
        }
    }

    /** Download completion/deletion changes local-vs-network image routing. */
    fun invalidate(source: String, comicId: String) = synchronized(lock) {
        details.remove(dk(source, comicId, false))
        details.remove(dk(source, comicId, true))
        val prefix = "$source|$comicId|"
        urls.keys.removeAll { it.startsWith(prefix) }
    }
}

/**
 * 源站封面地址 → 本机封面代理地址。
 *
 * 搜索/浏览出来的漫画还没进书库，per-comic 封面接口只会查书库记录（404），
 * 而禁漫图床校验 Referer（直连 403）——所以必须由服务端带该源的防盗链头去取。
 */
internal fun remoteCoverUrl(ep: EngineEndpoint, source: String, url: String): String =
    if (url.isBlank()) "" else if (isLocalMangaCover(url)) ep.imageOrigin + url else
        ep.imageOrigin + "/api/manga/cover?source=" + android.net.Uri.encode(source) +
            "&url=" + android.net.Uri.encode(url)

// ── 漫画详情页（原生）────────────────────────────────────────

@Composable
fun MangaDetailScreen(
    gateway: EngineGateway,
    ep: EngineEndpoint,
    source: String,
    comicId: String,
    loader: coil.ImageLoader,
    onBack: () -> Unit,
    /** 打开阅读器：(章节下标, 页码, 该落点是否精确, 说明文案, 章节id, 章名) */
    onRead: (Int, Int, Boolean, String, String, String) -> Unit,
    /** 点击作者/标签：跳到本源的搜索（关键词即作者名或标签名） */
    onSearchTag: (String) -> Unit,
    /** 书架入口只显示本地实盘目录；搜索/历史/收藏使用完整源站目录。 */
    localCatalog: Boolean = false,
    onShelves: ((String) -> Unit)? = null,
    onReadingStatus: ((String) -> Unit)? = null,
    onRelated: ((RelatedWork) -> Unit)? = null,
    onEditions: ((String) -> Unit)? = null,
    onFullCatalog: (() -> Unit)? = null,
    onOpenLocalCopy: ((String) -> Unit)? = null,
    onActivity: ((String) -> Unit)? = null,
    onReread: ((MangaChapter) -> Unit)? = null,
    onMergedCatalog: (() -> Unit)? = null,
    onPrivateRead: ((Int, Int, Boolean, String, String, String) -> Unit)? = null,
): Unit = key(source, comicId, localCatalog) {
    var detail by remember { mutableStateOf<MangaDetail?>(null) }
    var readIdx by remember { mutableIntStateOf(-1) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var actionMsg by remember { mutableStateOf<String?>(null) }
    // 选择下载：只允许勾选**未下载**的话（已下载的不需要再下）
    var selected by rememberSaveable { mutableStateOf<Set<String>>(emptySet()) }
    // 删除管理：开启后已下载的话/整卷可勾选删除（与下载勾选互斥）
    var pane by rememberSaveable { mutableStateOf(MangaDetailPane.Catalog) }
    val moreOpen = pane == MangaDetailPane.Tools
    val manageMode = pane == MangaDetailPane.Manage
    val downloadMode = pane == MangaDetailPane.Download
    var deleteSel by rememberSaveable { mutableStateOf<Set<String>>(emptySet()) }
    var confirmDelete by remember { mutableStateOf(false) }
    var deleting by remember { mutableStateOf(false) }
    var checking by remember { mutableStateOf(false) }
    var showChapterFinder by remember { mutableStateOf(false) }
    var preview by remember { mutableStateOf<MangaUpdatePreview?>(null) }
    val update = preview?.update
    var submittingUpdate by remember { mutableStateOf(false) }
    var updateRevision by remember { mutableIntStateOf(0) }
    val membership = remember(gateway, ep) { mutableStateOf<Boolean?>(null) }
    var favoritedState by membership
    var favoriteBusy by remember(gateway, ep) { mutableStateOf(false) }
    var membershipReadFailed by remember(gateway, ep) { mutableStateOf(false) }
    var favoriteRevision by remember { mutableIntStateOf(0) }
    val undoFavorite = favoriteUndoModel(ep)
    val favoriteWriter = remember(gateway, ep) { gateway.favoriteUndoWriter(ep) }
    val edition = FavoriteEdition(source, comicId)
    val currentAutoDownload = remember(gateway, ep) { mutableStateOf<MangaAutoDownloadControl?>(null) }
    MangaAutoDownloadSubscription(gateway, ep, source, comicId, membership, currentAutoDownload)
    var exporting by remember { mutableStateOf(false) }
    var confirmRemove by remember { mutableStateOf(false) }
    var reserveOpen by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var showSourceMigration by rememberSaveable(source, comicId, localCatalog) { mutableStateOf(false) }
    var showReadingPosition by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var showRetention by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var showCatalogMatch by rememberSaveable { mutableStateOf(false) }
    var showMetadata by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var showReleasePreference by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var showTransfer by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var showEinkExport by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var showMetadataCbz by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var coverMode by rememberSaveable(source, comicId) { mutableStateOf("") }
    var showDuplicatePages by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var showLocalMedia by remember(source, comicId) { mutableStateOf(false) }
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val scope = key(gateway, ep) { rememberCoroutineScope() }

    fun saveExport(uri: Uri?, suffix: String) {
        if (uri == null) {
            actionMsg = "已取消导出"
            return
        }
        scope.launch {
            exporting = true; actionMsg = "正在打包导出…"
            actionMsg = try {
                val r = Export.streamToUri(ctx, ep.port, ep.token, mangaPath(source, comicId, suffix), uri)
                if (suffix == "/spread-cbz") "已导出跨页标记版 CBZ · ${Export.human(r.bytes)}"
                else "已导出 ${Export.human(r.bytes)}"
            } catch (t: kotlinx.coroutines.CancellationException) {
                throw t
            } catch (t: Throwable) {
                "导出失败：${t.message ?: t.javaClass.simpleName}"
            } finally {
                exporting = false
            }
        }
    }
    val cbzMime = "application/vnd.comicbook+zip"
    val zipLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument(if (source == "local_cbz") cbzMime else "application/zip"),
    ) { uri -> saveExport(uri, if (source == "local_cbz") "/original" else "/zip") }
    val spreadLauncher = if (source == "local_cbz") rememberLauncherForActivityResult(
        ActivityResultContracts.CreateDocument(cbzMime),
    ) { uri -> saveExport(uri, "/spread-cbz") } else null

    /** 详情页没有可见内页，只缓存阅读入口对应的话及其清单。 */
    fun prestage(d: MangaDetail, idx: Int) {
        MangaReadCache.putDetail(source, comicId, d, localCatalog)
        val ch = d.readingChapters.getOrNull(d.resumeIndex(idx)) ?: return
        if (MangaReadCache.getUrls(source, comicId, ch.id, localCatalog) != null) return
        scope.launch {
            val r = gateway.httpText(ep.port,
                readerChapterUrls(source, comicId, ch.id, localCatalog))
            val p = if (r.ok) EngineData.mangaChapterUrls(r.body) else null
            if (p != null && p.count > 0) {
                MangaReadCache.putUrls(source, comicId, ch.id, p, localCatalog)
            }
        }
    }

    suspend fun refreshFavorite(d: MangaDetail, revision: Int, undoRevision: Int) {
        val target = FavoriteEdition(d.identitySource.ifBlank { source }, d.comicId.ifBlank { comicId })
        var response = gateway.httpText(ep.port, target.path)
        val saved = if (response.code == 404 || response.code == 405) {
            // Older companion engines only expose membership through the full list.
            response = gateway.httpText(ep.port, "/api/manga/favorites")
            if (response.ok) withContext(Dispatchers.Default) {
                EngineData.mangaFavoritesOrNull(response.body)?.any {
                    it.comicId == target.comicId && sameMangaIdentitySource(it.identitySource, target.source)
                }
            } else null
        } else if (response.ok) {
            runCatching { JSONObject(response.body).opt("favorite") as? Boolean }.getOrNull()
        } else null
        if (favoriteRevision != revision || favoriteBusy || undoFavorite.revision != undoRevision) return
        favoritedState = saved
        membershipReadFailed = saved == null
        if (saved == null) {
            actionMsg = "收藏状态读取失败：" + EngineData.httpErrorMessage(response.body,
                fallback = if (response.ok) "响应格式异常" else "HTTP ${response.code}")
        }
    }

    var reloadJob by remember { mutableStateOf<kotlinx.coroutines.Job?>(null) }
    fun reload() {
        reloadJob?.cancel()
        reloadJob = scope.launch {
            loading = true; error = null
            // 详情获取失败自动重试 1 次——但**只在快速失败时**重试（间歇风控的
            // 瞬时失败大多能自愈）；首次已等满 ~30s 超时说明链路不通，再重试
            // 只会让"打不开"翻倍成"一分钟打不开"（实测教训）
            // 本地详情响应自身已携带服务端解析的 resume；不额外等完整历史接口，
            // 避免书架打开本地漫画被与图片无关的网络请求拖慢。
            val membershipRevision = favoriteRevision
            val undoRevision = undoFavorite.revision
            val hD = if (localCatalog) null else
                async { gateway.httpText(ep.port, mangaBookHistoryPath(source, comicId)) }
            val t0 = System.currentTimeMillis()
            val catalogSuffix = if (localCatalog) "?catalog=local" else ""
            var r = gateway.httpText(ep.port, mangaPath(source, comicId, catalogSuffix))
            var d = r.readMangaDetail()
            if (d == null && System.currentTimeMillis() - t0 < 12_000) {
                kotlinx.coroutines.delay(1500)
                r = gateway.httpText(ep.port, mangaPath(source, comicId, catalogSuffix))
                d = r.readMangaDetail()
            }
            if (d == null) {
                error = "读取漫画详情失败：HTTP ${r.code}" +
                    if (r.body.isNotBlank()) " · ${EngineData.httpErrorMessage(r.body)}" else ""
            } else {
                val currentDetail = d
                detail = currentDetail
                launch { refreshFavorite(currentDetail, membershipRevision, undoRevision) }
                if (localCatalog) {
                    val resume = d.resume
                    readIdx = if (resume?.hasRecord == true) {
                        MangaResumeResolver.resolve(
                            d.readingChapters,
                            resume.matchedId.ifBlank { resume.recordId },
                            resume.recordLabel,
                            resume.index,
                        )
                    } else -1
                    prestage(d, readIdx)
                    loading = false
                    return@launch
                }
                // 阅读位置取自历史（与网页端同一份 _history.json）。
                // 用**本页请求用的** source/comicId 匹配，而不是响应里回显的那两个字段：
                // 服务端历史详情有四条返回路径，历史上 quick 路径只给 "id" 不给 "comic_id"，
                // 回显字段曾为空串 → 匹配失败 → 续读落点退回第 1 话
                // （用户 2026-09-16 反馈"明明记了进度却从第一话开始"）。
                // 服务端已补齐字段，这里再做一层"不依赖回显"的防御。
                val h = hD!!.await()
                if (!h.ok) {
                    readIdx = -1
                    detail = d.copy(resume = null)
                    actionMsg = "阅读历史暂不可读，已暂停自动续读定位：" +
                        EngineData.httpErrorMessage(h.body, fallback = "HTTP ${h.code}")
                } else {
                    readIdx = EngineData.mangaHistory(h.body).firstOrNull {
                        sameMangaIdentitySource(it.identitySource, d.identitySource.ifBlank { source }) &&
                            it.comicId == (d.comicId.ifBlank { comicId })
                    }?.idx ?: -1
                }
                prestage(d, readIdx)
            }
            loading = false
        }
    }
    // 目录模式属于详情请求身份的一部分：同作品从完整目录切到本地书架目录时，
    // 必须取消旧请求并重载，不能只靠按模式分开的缓存而继续显示旧目录。
    LaunchedEffect(gateway, ep, source, comicId, localCatalog) { reload() }
    if (showSourceMigration) MangaSourceMigrationDialog(gateway, ep, PositionWork("manga", comicId, source), detail?.title.orEmpty()) { changed ->
        showSourceMigration = false
        if (changed) {
            MangaReadCache.invalidate(source, comicId)
            reload()
        }
    }
    if (showReadingPosition) ReadingPositionDialog(gateway, ep, PositionWork("manga", comicId, source), detail?.title.orEmpty()) { changed ->
        showReadingPosition = false
        if (changed) reload()
    }
    if (showRetention) WorkRetentionDialog(gateway, ep, comicId, source, detail?.title.orEmpty()) { changed ->
        showRetention = false
        if (changed) {
            MangaReadCache.invalidate(source, comicId)
            reload()
        }
    }
    LaunchedEffect(undoFavorite.revision, detail != null) {
        val current = detail ?: return@LaunchedEffect
        val changed = undoFavorite.revision
        if (changed > 0) {
            val revision = ++favoriteRevision
            refreshFavorite(current, revision, changed)
        }
    }

    // ── 下载任务状态（轮询）：章节「下载中/排队中」标注 + 实时进度 + 暂停/继续 ──
    var dl by remember { mutableStateOf<EngineData.MangaDlStatus?>(null) }
    var dlBusy by remember { mutableStateOf(false) }
    var pollTick by remember { mutableIntStateOf(0) }

    fun invalidateUpdate() {
        updateRevision++
        preview = null
        checking = false
    }

    fun downloadStarted() {
        invalidateUpdate()
        pollTick++
    }

    suspend fun fetchDl(): EngineData.MangaDlStatus {
        val r = gateway.httpText(ep.port,
            "/api/manga/download/status?source=${Uri.encode(source)}" +
                "&cid=${Uri.encode(comicId)}")
        return EngineData.mangaDlStatus(if (r.ok) r.body else "")
    }

    LaunchedEffect(gateway, ep, source, comicId, pollTick) {
        // 进入页面先取一次；任务进行中每 2s 轮询；转为非进行中（完成/暂停/失败）
        // 时刷新详情（已下载集合是磁盘实扫，需重新取）后停止
        while (true) {
            val wasActive = dl?.active == true
            val st = fetchDl()
            dl = st
            if (!st.active) {
                if (wasActive || st.status == "done") {
                    invalidateUpdate()
                    if (st.status == "done" && wasActive) actionMsg = "下载已完成，可重新检查更新。"
                    MangaReadCache.invalidate(source, comicId)
                    OfflineStore.invalidateMangaIndex(OfflineStore.runtimeDir(ctx), source, comicId)
                    reload()
                }
                break
            }
            kotlinx.coroutines.delay(2000)
        }
    }

    val openCover = detail?.let { d ->
        when (coverMode) {
            "catalog" -> d.primaryCover(ep, localCatalog)
            "source" -> if (localCatalog) "" else remoteCoverUrl(ep, d.source, d.cover)
            else -> ""
        }
    }.orEmpty()
    MangaDetailCoverDialog(openCover, loader, onClose = { coverMode = "" })

    val inputMode = LocalInputModeManager.current
    var returnFocus by remember { mutableStateOf<MangaDetailPane?>(null) }
    fun back() {
        if (!deleting && inputMode.inputMode == InputMode.Keyboard) returnFocus = pane
        when {
            deleting -> Unit
            manageMode -> { deleteSel = emptySet(); pane = MangaDetailPane.Tools }
            downloadMode -> { selected = emptySet(); pane = MangaDetailPane.Catalog }
            moreOpen -> pane = MangaDetailPane.Catalog
            else -> onBack()
        }
    }
    BackHandler(enabled = moreOpen || manageMode || downloadMode) { back() }
    val catalogScroll = rememberLazyListState()
    val toolsScroll = rememberLazyListState()
    val selectionScroll = rememberLazyListState()
    var displayedCover by remember { mutableStateOf<String?>(null) }
    DetailAccentScaffold(DetailCover.Manga(source, comicId), revision = detail?.coverDisplayPath to displayedCover, topBar = {
        TopAppBar(
            title = { Text(pane.title, Modifier.testTag("detail_pane_title")) },
            colors = androidx.compose.material3.TopAppBarDefaults.topAppBarColors(
                containerColor = MaterialTheme.colorScheme.background,
                titleContentColor = MaterialTheme.colorScheme.onSurface,
                navigationIconContentColor = MaterialTheme.colorScheme.onSurface,
            ),
            navigationIcon = {
                IconButton(onClick = { back() }, enabled = !deleting) {
                    Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "返回")
                }
            },
        )
    }) { pad ->
        val d = detail
        val resume = remember(d, readIdx) { d?.resumeIndex(readIdx) ?: -1 }
        val currentIndex = if (d?.resume?.hasRecord == true || readIdx >= 0) resume else -1
        Box(Modifier.padding(pad).fillMaxSize()) {
            when {
                loading -> Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() }
                d == null || error != null -> Column(Modifier.fillMaxSize().padding(WnSpace.xl), Arrangement.Center) {
                    Text(error ?: "漫画不存在", color = MaterialTheme.colorScheme.error)
                    Spacer(Modifier.height(WnSpace.md))
                    Button(onClick = { reload() }) { Text("重试") }
                }
                else -> {
                    val toolsFocus = remember { FocusRequester() }
                    val manageFocus = remember { FocusRequester() }
                    val downloadFocus = remember { FocusRequester() }
                    LaunchedEffect(pane, returnFocus) {
                        when {
                            moreOpen && (d.downloadedCount > 0 || d.partialDownloaded.isNotEmpty()) &&
                                returnFocus == MangaDetailPane.Manage -> manageFocus.requestFocus()
                            pane == MangaDetailPane.Catalog && returnFocus == MangaDetailPane.Download ->
                                if (d.readingChapters.any { it.id !in d.downloaded } || dl?.present == true)
                                    downloadFocus.requestFocus() else toolsFocus.requestFocus()
                            pane == MangaDetailPane.Catalog && returnFocus == MangaDetailPane.Tools -> toolsFocus.requestFocus()
                        }
                        returnFocus = null
                    }
                    val readingChapters = d.readingChapters
                    val res = d.resume
                    val autoDownload = currentAutoDownload.value
                    val hasRecord = res?.hasRecord == true || readIdx >= 0
                    val exact = res?.exact ?: (readIdx >= 0)
                    val note = res?.note.orEmpty()
                    fun openResume(open: (Int, Int, Boolean, String, String, String) -> Unit) {
                        val ch = readingChapters.getOrNull(resume) ?: return
                        open(resume, res?.page ?: 1, !hasRecord || exact, note, ch.id, ch.label)
                    }
                    val summary: @Composable () -> Unit = {
                        Row(Modifier.fillMaxWidth().padding(horizontal = WnSpace.md,
                            vertical = WnSpace.xs).clip(WnCardShape)
                            .padding(vertical = WnSpace.xs)) {
                            val localCover = d.primaryCover(ep, localCatalog)
                            SubcomposeAsyncImage(
                                model = ImageRequest.Builder(ctx)
                                    .data(localCover)
                                    .crossfade(true)
                                    .build(),
                                imageLoader = loader,
                                onSuccess = { displayedCover = localCover },
                                contentDescription = d.title,
                                contentScale = ContentScale.Crop,
                                modifier = Modifier.width(58.dp).aspectRatio(0.72f)
                                    .background(MaterialTheme.colorScheme.surfaceVariant),
                                success = {
                                    SubcomposeAsyncImageContent(modifier = Modifier.fillMaxSize().testTag("open_full_cover")
                                        .clickable(onClickLabel = "查看完整封面") { coverMode = "catalog" })
                                },
                                loading = { Box(Modifier.fillMaxSize()) },
                                error = {
                                    // 非书库漫画（搜索/浏览进来的）per-comic 封面可能没有：
                                    // 回落按源站地址取图的代理，再失败才显示"无封面"
                                    val fb = if (localCatalog || isLocalMangaCover(d.coverDisplayPath)) "" else
                                        remoteCoverUrl(ep, d.source, d.cover)
                                    if (fb.isNotBlank()) {
                                        SubcomposeAsyncImage(
                                            model = ImageRequest.Builder(
                                                androidx.compose.ui.platform.LocalContext.current)
                                                .data(fb).crossfade(true).build(),
                                            imageLoader = loader,
                                            contentDescription = d.title,
                                            contentScale = ContentScale.Crop,
                                            modifier = Modifier.fillMaxSize(),
                                            success = {
                                                SubcomposeAsyncImageContent(modifier = Modifier.fillMaxSize().testTag("open_full_cover")
                                                    .clickable(onClickLabel = "查看完整封面") { coverMode = "source" })
                                            },
                                            loading = { Box(Modifier.fillMaxSize()) },
                                            error = { Box(Modifier.fillMaxSize(), Alignment.Center) {
                                                Text("暂无封面",
                                                     style = MaterialTheme.typography.labelSmall)
                                            } },
                                        )
                                    } else {
                                        Box(Modifier.fillMaxSize(), Alignment.Center) {
                                            Text("暂无封面",
                                                 style = MaterialTheme.typography.labelSmall)
                                        }
                                    }
                                },
                            )
                            Spacer(Modifier.width(WnSpace.md))
                            Column(Modifier.weight(1f)) {
                                Text(d.title, style = MaterialTheme.typography.titleMedium,
                                     fontWeight = FontWeight.Bold, maxLines = 2,
                                     overflow = TextOverflow.Ellipsis)
                                Spacer(Modifier.height(WnSpace.sm))
                                if (d.sourceName.isNotBlank()) Text(d.sourceName,
                                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                Text(
                                    buildString {
                                        append("共 ${d.readingChapters.size} 单元")
                                        if (d.volumes.isNotEmpty()) append(" + ${d.volumes.size} 整卷")
                                        append(" · 已下载 ${d.downloadedCount}")
                                    },
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    modifier = Modifier.testTag("manga_detail_counts"),
                                )
                            }
                        }
                        Row(Modifier.widthIn(max = 480.dp).fillMaxWidth().padding(horizontal = WnSpace.md),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                            Button(
                                onClick = { openResume(onRead) },
                                enabled = resume >= 0 && !deleting,
                                shape = androidx.compose.foundation.shape.RoundedCornerShape(8.dp),
                                modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                                    .testTag("manga_read_primary"),
                            ) {
                                Text(
                                    when {
                                        res?.by == "missing_confirmed_id" -> "续读话不在当前目录"
                                        resume < 0 -> "暂无可读章节"
                                        !hasRecord -> "开始阅读"
                                        exact -> "继续阅读 ${readingChapters[resume].label}"
                                        else -> "继续阅读（${readingChapters[resume].label}）"
                                    },
                                    maxLines = 2, overflow = TextOverflow.Ellipsis,
                                )
                            }
                            TextButton(onClick = {
                                if (membershipReadFailed) {
                                    membershipReadFailed = false
                                    actionMsg = null
                                    val revision = ++favoriteRevision
                                    val undoRevision = undoFavorite.revision
                                    scope.launch { refreshFavorite(d, revision, undoRevision) }
                                    return@TextButton
                                }
                                if (favoritedState == true) {
                                    favoriteRevision++
                                    actionMsg = null
                                    undoFavorite.remove(favoriteWriter, ep.port, edition, d.title)
                                    return@TextButton
                                }
                                scope.launch {
                                    favoriteBusy = true
                                    favoriteRevision++
                                    actionMsg = "正在加入收藏…"
                                    try {
                                        val r = gateway.httpPost(ep.port, "/api/manga/favorites",
                                            JSONObject().put("source", source)
                                                .put("comic_id", comicId).put("title", d.originalTitle ?: d.title)
                                                .put("cover", d.cover).toString())
                                        val result = mangaFavoriteMutationResult(r, adding = true, wasFavorited = false)
                                        favoritedState = result.favorited
                                        if (result.success && result.favorited) undoFavorite.forget(edition)
                                        actionMsg = result.message
                                    } catch (e: kotlinx.coroutines.CancellationException) {
                                        throw e
                                    } catch (t: Throwable) {
                                        favoritedState = false
                                        actionMsg = "收藏操作失败：${t.message ?: "连接失败"}"
                                    } finally {
                                        favoriteRevision++
                                        favoriteBusy = false
                                    }
                                }
                            }, enabled = (favoritedState != null || membershipReadFailed) && !favoriteBusy && !undoFavorite.busy(edition) && autoDownload?.saving != true) {
                                Text(when {
                                    favoriteBusy || undoFavorite.busy(edition) -> "处理中…"
                                    membershipReadFailed -> "重试读取收藏"
                                    favoritedState == true -> "取消收藏"
                                    else -> "收藏"
                                })
                            }
                        }
                        val palette = MaterialTheme.colorScheme
                        val undoPalette = remember(palette) { palette.copy(inversePrimary = palette.inverseOnSurface) }
                        MaterialTheme(colorScheme = undoPalette) {
                            FavoriteUndoBar(undoFavorite, favoriteWriter, ep.port, edition, enabled = !favoriteBusy)
                        }
                        if (note.isNotBlank() && hasRecord) {
                            Text(
                                note,
                                color = MaterialTheme.colorScheme.primary,
                                style = MaterialTheme.typography.labelSmall,
                                modifier = Modifier.padding(horizontal = WnSpace.lg, vertical = 2.dp)
                                    .testTag("manga_resume_note"),
                            )
                        }
                        FlowRow(Modifier.fillMaxWidth().padding(horizontal = WnSpace.md),
                            verticalArrangement = Arrangement.Center,
                            horizontalArrangement = Arrangement.spacedBy(WnSpace.xs)) {
                            BookActivityEntry(onActivity?.let { open -> { open(d.title) } })
                            val first = readingChapters.firstOrNull()
                            if (hasRecord && first != null && onReread != null) {
                                TextButton(onClick = { onReread(first) }) { Text(if (localCatalog) "从本地首话重读" else "从头重读") }
                            }
                            if (localCatalog && source != "local_cbz" && onFullCatalog != null) {
                                TextButton(onClick = onFullCatalog) { Text("查看完整目录") }
                            }
                            if (source != "local_cbz" && (readingChapters.any { it.id !in d.downloaded } || dl?.present == true)) {
                                TextButton(onClick = { pane = MangaDetailPane.Download },
                                    modifier = Modifier.focusRequester(downloadFocus)) { Text("下载") }
                            }
                            TextButton(onClick = { pane = MangaDetailPane.Tools },
                                modifier = Modifier.focusRequester(toolsFocus).testTag("manga_detail_more")) { Text("更多操作") }
                        }
                    }
                    MangaDetailPanes(
                        pane, summary, when {
                            moreOpen -> toolsScroll
                            manageMode || downloadMode -> selectionScroll
                            else -> catalogScroll
                        },
                    ) {
                        item {
                            if (moreOpen) {
                                DetailSection("作品资料")
                                Text(d.title, Modifier.padding(horizontal = WnSpace.md),
                                    style = MaterialTheme.typography.titleMedium)
                                FlowRow(Modifier.padding(horizontal = WnSpace.md)) {
                                    if (d.author.isNotBlank()) WnTagChip(d.author, accent = true) { onSearchTag(d.author) }
                                    d.tags.forEach { tag -> WnTagChip(tag) { onSearchTag(tag) } }
                                }
                                if (d.intro.isNotBlank()) {
                                    Text(d.intro, style = MaterialTheme.typography.bodySmall,
                                         color = MaterialTheme.colorScheme.onSurfaceVariant,
                                         modifier = Modifier.padding(horizontal = WnSpace.lg))
                                    Spacer(Modifier.height(WnSpace.sm))
                                }
                                FlowRow(Modifier.fillMaxWidth().padding(horizontal = WnSpace.sm)) {
                                    onPrivateRead?.let { open ->
                                        PrivateReadingEntry(resume >= 0 && !deleting) { openResume(open) }
                                    }
                                    AdvisoryDetail(gateway, ep, d.advisoryWork())
                                    onEditions?.let { show ->
                                        TextButton(onClick = {
                                            show(shelfManga(d.title, source, comicId, localCatalog || d.localOnly || source == "local_cbz"))
                                        }, modifier = Modifier.padding(horizontal = WnSpace.lg).testTag("edition_entry")) { Text("作品版本") }
                                    }
                                    onRelated?.let { open ->
                                        RelatedWorksButton(gateway, ep, "manga", comicId, source, d.author, d.tags,
                                            recommendations = d.recommendations, open = open)
                                    }
                                    onReadingStatus?.let { edit ->
                                        TextButton(onClick = { edit(shelfManga(d.title, source, comicId, localCatalog, d.author, d.tags)) }) { Text("阅读状态") }
                                    }
                                    onShelves?.let { open ->
                                        TextButton(onClick = { open(shelfManga(d.title, source, comicId, localCatalog, d.author, d.tags)) }) { Text("书架分组") }
                                    }
                                    WorkTagButton(gateway, ep, ActivityBook.manga(source, d.comicId.ifBlank { comicId }))
                                    TextButton(onClick = { showCatalogMatch = true }) { Text("匹配外部书目") }
                                    TextButton(onClick = { showMetadata = true }) { Text("编辑漫画资料") }
                                }
                                if (d.downloadedCount > 0 || d.partialDownloaded.isNotEmpty()) ReadingPositionEntry { showReadingPosition = true }
                                if (!localCatalog && !d.localOnly && source != "local_cbz" && readingChapters.isNotEmpty()) {
                                    TextButton(onClick = { showSourceMigration = true }) { Text("从其他来源迁入阅读记录") }
                                }
                                DetailSection("下载与更新")
                                if (!localCatalog && !LocalPrivateReading.current && !d.localOnly && source != "local_cbz") {
                                    ReserveEntry { reserveOpen = true }
                                }
                                if (d.downloadedCount > 0) RetentionEntry { showRetention = true }
                                if (!localCatalog && !d.localOnly && source == "mangadex") {
                                    TextButton(onClick = { showReleasePreference = true }, enabled = !submittingUpdate) { Text("单书译本偏好") }
                                }
                                if (autoDownload != null) {
                                    MangaAutoDownloadRow(autoDownload, canEdit = !favoriteBusy && !undoFavorite.busy(edition),
                                        modifier = Modifier.fillMaxWidth().padding(horizontal = WnSpace.lg))
                                }
                                if (source != "local_cbz") {
                                    TextButton(
                                        onClick = {
                                            val revision = ++updateRevision
                                            checking = true
                                            preview = null
                                            actionMsg = null
                                            scope.launch {
                                                try {
                                                    val fresh = gateway.checkUpdatePreview(ep.port, d)
                                                    if (revision == updateRevision) preview = fresh
                                                } catch (e: kotlinx.coroutines.CancellationException) { throw e }
                                                catch (e: Exception) {
                                                    if (revision == updateRevision) actionMsg = e.message ?: "检查更新失败"
                                                } finally {
                                                    if (revision == updateRevision) checking = false
                                                }
                                            }
                                        },
                                        enabled = !checking && !submittingUpdate && !deleting,
                                        modifier = Modifier.testTag("check_update"),
                                    ) { Text(if (checking) "检查中…" else "检查更新") }
                                }
                                Row(Modifier.fillMaxWidth().padding(horizontal = WnSpace.lg),
                                    horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                                    preview?.let { displayed ->
                                        val u = displayed.update
                                        if (u.ok && (u.hasUpdate || u.missingCount > 0)) {
                                            Button(
                                                onClick = {
                                                    val missing = u.missingIds
                                                    if (submittingUpdate || preview !== displayed || missing.isEmpty()) return@Button
                                                    submittingUpdate = true
                                                    scope.launch {
                                                        try {
                                                            val body = org.json.JSONObject().put("title", d.originalTitle ?: d.title)
                                                                .put("cover", d.cover).put("chapters", org.json.JSONArray(missing))
                                                            val revision = displayed.releaseRevision
                                                            if (revision != null) {
                                                                val path = mangaPath(d.source, d.comicId, "/release-preference?revision_only=1")
                                                                val current = gateway.httpText(ep.port, path).parsed().requireReleaseRevision("revision")
                                                                if (current != revision) {
                                                                    invalidateUpdate()
                                                                    actionMsg = "译本偏好已变化，请重新检查更新"
                                                                    return@launch
                                                                }
                                                                body.put("release_revision", revision)
                                                            }
                                                            if (preview !== displayed) return@launch
                                                            val rr = gateway.httpPost(ep.port, mangaPath(d.source, d.comicId, "/download"), body.toString())
                                                            if (revision != null && rr.code == 409 &&
                                                                runCatching { org.json.JSONObject(rr.body).optString("code") }.getOrNull() == "stale_release_preference") {
                                                                invalidateUpdate()
                                                                actionMsg = "译本偏好已变化，请重新检查更新"
                                                                return@launch
                                                            }
                                                            if (rr.ok) downloadStarted()
                                                            actionMsg = downloadStartMessage(rr, "已创建下载任务：缺失章节 ${missing.size} 个（见下载页）")
                                                        } catch (e: kotlinx.coroutines.CancellationException) { throw e }
                                                        catch (e: Exception) { actionMsg = e.message ?: "未能核对待下载清单" }
                                                        finally { submittingUpdate = false }
                                                    }
                                                },
                                                enabled = !submittingUpdate && u.missingIds.isNotEmpty(),
                                                modifier = Modifier.weight(1f),
                                            ) { Text("下载缺失章节（${u.missingIds.distinct().size}）") }
                                        }
                                    }
                                }
                                update?.let { u ->
                                    Spacer(Modifier.height(4.dp))
                                    Text(
                                        u.label,
                                        style = MaterialTheme.typography.labelMedium,
                                        color = if (u.ok) MaterialTheme.colorScheme.primary
                                                else MaterialTheme.colorScheme.error,
                                        modifier = Modifier.padding(horizontal = WnSpace.lg),
                                    )
                                    if (u.ok && u.missingCount > 0 && u.missingIds.isEmpty()) {
                                        Text(
                                            "没有取得可下载的章节清单，请重新检查更新；不会自动下载整本。",
                                            style = MaterialTheme.typography.bodySmall,
                                            modifier = Modifier.padding(horizontal = WnSpace.lg),
                                        )
                                    }
                                    if (u.ok && u.catalogSummary.isNotBlank()) {
                                        Text(u.catalogSummary, style = MaterialTheme.typography.bodySmall,
                                            modifier = Modifier.padding(horizontal = WnSpace.lg))
                                    }
                                    if (u.ok && u.catalogWarning.isNotBlank()) {
                                        Text(u.catalogWarning, style = MaterialTheme.typography.bodySmall,
                                            color = MaterialTheme.colorScheme.error,
                                            modifier = Modifier.padding(horizontal = WnSpace.lg))
                                    }
                                    if (u.ok && u.missingNames.isNotEmpty()) {
                                        var previewExpanded by remember(u) { mutableStateOf(false) }
                                        TextButton(
                                            onClick = { previewExpanded = !previewExpanded },
                                            modifier = Modifier.padding(horizontal = WnSpace.lg)
                                                .testTag("update_preview"),
                                        ) {
                                            Text(if (previewExpanded) "收起待下载清单" else "查看待下载清单")
                                        }
                                        if (previewExpanded) {
                                            Text(
                                                u.missingNames.take(20).joinToString(" · ") +
                                                    if (u.missingCount > 20) "\n仅预览前 20 项，共 ${u.missingCount} 项待下载" else "",
                                                style = MaterialTheme.typography.bodySmall,
                                                modifier = Modifier.padding(horizontal = WnSpace.lg).testTag("update_preview_items"),
                                            )
                                        }
                                    }
                                }
                                if (d.downloadedCount > 0 || d.partialDownloaded.isNotEmpty()) {
                                    OutlinedButton(
                                        onClick = {
                                            deleteSel = emptySet()
                                            pane = MangaDetailPane.Manage
                                        },
                                        enabled = !deleting,
                                        shape = androidx.compose.foundation.shape.RoundedCornerShape(8.dp),
                                        modifier = Modifier.heightIn(min = 48.dp)
                                            .focusRequester(manageFocus).testTag("manage_downloaded"),
                                    ) {
                                        Text(if (source == "local_cbz") "管理本地章节" else "下载管理",
                                            maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    }
                                }
                                DetailSection("导出与管理")
                                TextButton(
                                    onClick = {
                                        zipLauncher.launch(Export.safeFileName(d.title, comicId) + if (source == "local_cbz") ".cbz" else ".zip")
                                    },
                                    enabled = !exporting && !deleting && (source == "local_cbz" || d.downloadedCount > 0),
                                ) { Text(if (source == "local_cbz") "保存原 CBZ" else if (exporting) "导出中…" else "导出 ZIP") }
                                if (source == "komga" && onOpenLocalCopy != null) {
                                    HomeImportCopy(gateway, ep, comicId, d.downloadedCount > 0 && !deleting, onOpenLocalCopy)
                                }
                                if (spreadLauncher != null) {
                                    TextButton(
                                        onClick = { spreadLauncher.launch(Export.safeFileName(d.title, comicId) + "-跨页标记版.cbz") },
                                        enabled = !exporting && !deleting,
                                    ) { Text("导出跨页标记版 CBZ") }
                                }
                                TextButton(onClick = {
                                    ctx.startActivity(VolumeExportActivity.manga(ctx, source, comicId, d.title))
                                }, enabled = !exporting && !deleting) { Text("按卷与格式导出") }
                                MangaDetailFileActions(enabled = !deleting,
                                    onEinkExport = if (!exporting) ({ showEinkExport = true }) else null,
                                    onMetadataCbz = if (!exporting) ({ showMetadataCbz = true }) else null,
                                    onLocalMedia = { showLocalMedia = true },
                                    onDuplicates = { showDuplicatePages = true },
                                    onTransfer = if (d.downloadedCount > 0 || d.partialDownloaded.isNotEmpty())
                                        ({ showTransfer = true }) else null,
                                    onRemove = { confirmRemove = true }, onCopyCatalog = {
                                    runCatching {
                                        val clipboard = ctx.getSystemService(android.content.Context.CLIPBOARD_SERVICE)
                                            as android.content.ClipboardManager
                                        clipboard.setPrimaryClip(android.content.ClipData.newPlainText(
                                            "漫画章节核对", mangaCatalogReport(d, update)))
                                    }.onSuccess {
                                        pane = MangaDetailPane.Catalog
                                        actionMsg = "章节核对信息已复制（含作品名与章节 ID，无图片）；请确认后分享。"
                                    }.onFailure {
                                        actionMsg = "复制章节核对信息失败，请重试。"
                                    }
                                })
                            }
                            if (downloadMode && d.readingChapters.any { it.id !in d.downloaded }) {
                                TextButton(
                                    onClick = {
                                        // 补齐当前阅读目录的缺失单元（含整卷），按原 ID 提交。
                                        val missing = d.readingChapters
                                            .filterNot { d.downloaded.contains(it.id) }
                                        if (missing.isEmpty()) {
                                            actionMsg = "所有内容都已下载"
                                        } else {
                                            scope.launch {
                                                // 只提交"未下载的话"这一份清单，服务端据此增量下载
                                                val body = org.json.JSONObject()
                                                    .put("title", d.originalTitle ?: d.title)
                                                    .put("cover", d.cover)
                                                    .put("chapters", org.json.JSONArray(
                                                        missing.map { it.id }))
                                                    .toString()
                                                val r = gateway.httpPost(ep.port,
                                                    mangaPath(d.source, d.comicId, "/download"), body)
                                                if (r.ok) downloadStarted()
                                                actionMsg = downloadStartMessage(
                                                    r, "已创建下载任务：${missing.size} 个单元（见下载页）")
                                            }
                                        }
                                    },
                                    enabled = !deleting && d.readingChapters.any { !d.downloaded.contains(it.id) },
                                ) { Text("补齐下载") }
                            }
                            if (selected.isNotEmpty()) {
                                Spacer(Modifier.height(6.dp))
                                Row(Modifier.fillMaxWidth().padding(horizontal = WnSpace.lg),
                                    horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                                    Button(
                                        onClick = {
                                            scope.launch {
                                                val ids = d.readingChapters.filter { selected.contains(it.id) }
                                                    .map { it.id }
                                                val body = org.json.JSONObject()
                                                    .put("title", d.originalTitle ?: d.title)
                                                    .put("cover", d.cover)
                                                    .put("chapters", org.json.JSONArray(ids))
                                                    .toString()
                                                val r = gateway.httpPost(ep.port,
                                                    mangaPath(d.source, d.comicId, "/download"), body)
                                                if (r.ok) downloadStarted()
                                                actionMsg = downloadStartMessage(
                                                    r, "已创建下载任务：选中的 ${ids.size} 个单元（见下载页）")
                                                if (r.ok) selected = emptySet()
                                            }
                                        },
                                        modifier = Modifier.weight(1f).testTag("download_selected"),
                                    ) { Text("下载选中（${selected.size} 话）") }
                                    OutlinedButton(
                                        onClick = { selected = emptySet() },
                                    ) { Text("清空选择") }
                                }
                            }
                            if (manageMode && (d.downloadedCount > 0 || d.partialDownloaded.isNotEmpty())) {
                                Spacer(Modifier.height(6.dp))
                                OutlinedButton(
                                    onClick = { confirmDelete = true },
                                    enabled = deleteSel.isNotEmpty() && !deleting,
                                    modifier = Modifier.fillMaxWidth().padding(horizontal = WnSpace.lg)
                                        .testTag("delete_selected"),
                                ) {
                                    Text(if (deleting) "删除中…" else "删除选中（${deleteSel.size}）",
                                        color = MaterialTheme.colorScheme.error)
                                }
                                val deletableIds = d.downloaded + d.partialDownloaded
                                val allSelected = deleteSel.containsAll(deletableIds)
                                TextButton(
                                    onClick = { deleteSel = if (allSelected) emptySet() else deletableIds },
                                    enabled = !deleting,
                                    modifier = Modifier.padding(horizontal = WnSpace.lg).testTag("select_all_downloaded"),
                                ) {
                                    Text(if (allSelected) "取消全选" else "全选本地内容")
                                }
                            }
                            if (pane == MangaDetailPane.Catalog) {
                                FlowRow(Modifier.fillMaxWidth().padding(horizontal = WnSpace.md),
                                    verticalArrangement = Arrangement.Center) {
                                    Text(if (localCatalog || d.localOnly) "本地目录" else "完整目录",
                                        Modifier.padding(end = WnSpace.sm, top = 12.dp),
                                        style = MaterialTheme.typography.titleMedium)
                                    if (d.readingChapters.isNotEmpty()) {
                                        TextButton(onClick = { showChapterFinder = true },
                                            modifier = Modifier.testTag("open_chapter_finder")) { Text("查找章节") }
                                    }
                                    if (onMergedCatalog != null) TextButton(onClick = onMergedCatalog,
                                        modifier = Modifier.testTag("merged_catalog_entry")) { Text("合并来源目录") }
                                }
                            }
                            actionMsg?.let {
                                Spacer(Modifier.height(6.dp))
                                Text(it, style = MaterialTheme.typography.labelMedium,
                                     color = MaterialTheme.colorScheme.primary,
                                     modifier = Modifier.padding(horizontal = WnSpace.lg))
                                if (it.startsWith("阅读历史暂不可读")) {
                                    TextButton(onClick = { reload() }) { Text("重试读取历史") }
                                }
                            }
                            // 下载任务实时状态：章级/图级进度 + 暂停/继续（数据全部来自
                            // 服务端轮询，不自己估算；停止原因照实显示）
                            dl?.takeIf { it.present && (moreOpen || downloadMode) }?.let { st ->
                                Spacer(Modifier.height(6.dp))
                                WnHairlineCard(Modifier.padding(horizontal = WnSpace.lg)) {
                                    Column(Modifier.padding(WnSpace.md)) {
                                        Text(
                                            when (st.status) {
                                                "running" -> "下载中：" + st.progressLabel
                                                "queued" -> "下载排队中…"
                                                "paused" -> "已暂停：" + st.progressLabel
                                                "stopped" -> "已停止：" + st.progressLabel
                                                "error" -> "下载失败：" + st.progressLabel
                                                else -> st.progressLabel
                                            },
                                            style = MaterialTheme.typography.labelMedium,
                                        )
                                        if (st.imagesTotal > 0) {
                                            Spacer(Modifier.height(WnSpace.xs))
                                            LinearProgressIndicator(
                                                progress = {
                                                    (st.imagesDone.toFloat() /
                                                        st.imagesTotal.coerceAtLeast(1))
                                                        .coerceIn(0f, 1f)
                                                },
                                                modifier = Modifier.fillMaxWidth(),
                                            )
                                        }
                                        if (st.stopReason.isNotBlank()) {
                                            Spacer(Modifier.height(WnSpace.xs))
                                            Text(st.stopReason,
                                                style = MaterialTheme.typography.labelSmall,
                                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                                        }
                                        if (st.active || st.resumable) {
                                            Spacer(Modifier.height(WnSpace.sm))
                                            Row(horizontalArrangement =
                                                    Arrangement.spacedBy(WnSpace.sm)) {
                                                if (st.active) {
                                                    OutlinedButton(
                                                        enabled = !dlBusy,
                                                        onClick = {
                                                            dlBusy = true
                                                            scope.launch {
                                                                gateway.httpPost(ep.port,
                                                                    "/api/manga/download/pause" +
                                                                        "?source=${Uri.encode(source)}" +
                                                                        "&cid=${Uri.encode(comicId)}")
                                                                dl = fetchDl()
                                                                dlBusy = false
                                                            }
                                                        },
                                                        modifier = Modifier.testTag("dl_pause"),
                                                    ) { Text("暂停下载") }
                                                }
                                                if (st.resumable) {
                                                    OutlinedButton(
                                                        enabled = !dlBusy,
                                                        onClick = {
                                                            dlBusy = true
                                                            scope.launch {
                                                                val r = gateway.httpPost(ep.port,
                                                                    "/api/manga/download/resume" +
                                                                        "?source=${Uri.encode(source)}" +
                                                                        "&cid=${Uri.encode(comicId)}")
                                                                actionMsg = if (r.ok) {
                                                                    pollTick++
                                                                    "已请求继续下载"
                                                                } else {
                                                                    "继续下载未启动：${r.body.take(100)}"
                                                                }
                                                                dlBusy = false
                                                            }
                                                        },
                                                        modifier = Modifier.testTag("dl_resume"),
                                                    ) { Text("继续下载") }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                            Spacer(Modifier.height(8.dp))
                            HorizontalDivider()
                        }
                        if (moreOpen) return@MangaDetailPanes
                        // 整卷与分话均按稳定 ID 阅读；只有选择模式会改动勾选。
                        if (d.volumes.isNotEmpty()) {
                            item {
                                Text("整卷（${d.volumes.size}）",
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.Bold,
                                    modifier = Modifier.padding(start = WnSpace.lg,
                                        top = WnSpace.md))
                            }
                            itemsIndexed(d.volumes, key = { _, v -> "vol_" + v.id }) { vi, v ->
                                val vDownloaded = d.downloaded.contains(v.id)
                                val vHasLocal = vDownloaded || d.partialDownloaded.contains(v.id)
                                val vInDl = dl?.chapterIds?.contains(v.id) == true
                                val vActive = dl?.active == true
                                val vCheckable = if (manageMode) vHasLocal
                                    else downloadMode && !vDownloaded && !(vActive && vInDl)
                                Row(
                                    Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("detail_chapter:${v.id}")
                                        .clickable(enabled = !deleting && (!manageMode || vHasLocal) && (!downloadMode || vCheckable)) {
                                            if (manageMode) {
                                                if (vHasLocal) deleteSel =
                                                    if (deleteSel.contains(v.id))
                                                        deleteSel - v.id else deleteSel + v.id
                                            } else if (!downloadMode) {
                                                onRead(vi, 1, true, "", v.id, v.label)
                                            } else if (vCheckable) {
                                                selected = if (selected.contains(v.id))
                                                    selected - v.id else selected + v.id
                                            }
                                        }
                                        .padding(horizontal = WnSpace.lg,
                                            vertical = WnSpace.md),
                                    verticalAlignment = Alignment.CenterVertically,
                                ) {
                                    if (vCheckable) {
                                        Checkbox(
                                            enabled = !deleting,
                                            checked = if (manageMode) deleteSel.contains(v.id)
                                                      else selected.contains(v.id),
                                            onCheckedChange = { on ->
                                                if (manageMode) deleteSel =
                                                    if (on) deleteSel + v.id else deleteSel - v.id
                                                else selected =
                                                    if (on) selected + v.id else selected - v.id
                                            },
                                            modifier = Modifier.testTag("pick_${v.id}"),
                                        )
                                    }
                                    Text("卷${vi + 1}",
                                        style = MaterialTheme.typography.labelMedium,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        modifier = Modifier.width(32.dp))
                                    MangaDetailChapterLabel(v.catalogLabel,
                                        mangaChapterStatusLabel(
                                            isReading = vi == currentIndex,
                                            inDownloadTask = vActive && vInDl,
                                            taskRunning = dl?.status == "running",
                                            isCurrentDownloadChapter = dl?.currentChapterId == v.id,
                                            downloaded = vDownloaded,
                                            partiallyDownloaded = d.partialDownloaded.contains(v.id),
                                        ),
                                        modifier = Modifier.weight(1f),
                                        statusModifier = Modifier.testTag("volume_status_${v.id}"),
                                        statusColor = when {
                                            vActive && vInDl && vDownloaded -> MaterialTheme.colorScheme.primary
                                            vActive && vInDl ->
                                                MaterialTheme.colorScheme.onSurfaceVariant
                                            vDownloaded ->
                                                MaterialTheme.colorScheme.onSurfaceVariant
                                            else -> MaterialTheme.colorScheme.primary
                                        },
                                    )
                                }
                                HorizontalDivider(color = MaterialTheme.colorScheme.outline)
                            }
                        }
                        itemsIndexed(d.chapters, key = { _, chapter -> "chapter_" + chapter.id }) { i, c ->
                            // 卷/话组标题：只在分组变化处显示一次（服务端返回 group 字段）
                            if (c.group.isNotBlank() &&
                                (i == 0 || d.chapters[i - 1].group != c.group)) {
                                Text(
                                    c.group,
                                    style = MaterialTheme.typography.titleSmall,
                                    fontWeight = FontWeight.Bold,
                                    modifier = Modifier.padding(start = WnSpace.lg, top = WnSpace.md),
                                )
                            }
                            val downloaded = d.downloaded.contains(c.id)
                            val partialDownloaded = d.partialDownloaded.contains(c.id)
                            // 在下载任务里的话：有部分图片（被计为已下载）=「下载中」，
                            // 还没轮到 =「排队中」——不能再笼统显示「已下载」
                            val inDlTask = dl?.chapterIds?.contains(c.id) == true
                            val dlActive = dl?.active == true
                            val chapterStatus = mangaChapterStatusLabel(
                                isReading = d.volumes.size + i == currentIndex,
                                inDownloadTask = dlActive && inDlTask,
                                taskRunning = dl?.status == "running",
                                isCurrentDownloadChapter = dl?.currentChapterId == c.id,
                                downloaded = downloaded,
                                partiallyDownloaded = partialDownloaded,
                            )
                            // 管理模式可删除完整/部分本地内容；普通模式可下载或补齐未完成章节。
                            val rowCheckable = if (manageMode) downloaded || partialDownloaded
                                else downloadMode && !downloaded && !(dlActive && inDlTask)
                            Row(
                                Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("detail_chapter:${c.id}")
                                    .clickable(enabled = !deleting && (pane == MangaDetailPane.Catalog || rowCheckable)) {
                                        if (manageMode) {
                                            // 管理模式：点行=勾选删除（不误进阅读器）
                                            if (downloaded || partialDownloaded) deleteSel =
                                                if (deleteSel.contains(c.id))
                                                    deleteSel - c.id else deleteSel + c.id
                                        } else if (downloadMode) {
                                            if (rowCheckable) selected = if (c.id in selected) selected - c.id else selected + c.id
                                        } else {
                                            // 这是"用户明确选了这一话"：不算近似落点，页码从 1 开始
                                            onRead(d.volumes.size + i, 1, true, "", c.id, c.label)
                                        }
                                    }
                                    .padding(horizontal = WnSpace.lg, vertical = WnSpace.md),
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                if (rowCheckable) {
                                    Checkbox(
                                        enabled = !deleting,
                                        checked = if (manageMode) deleteSel.contains(c.id)
                                                  else selected.contains(c.id),
                                        onCheckedChange = { on ->
                                            if (manageMode) deleteSel =
                                                if (on) deleteSel + c.id else deleteSel - c.id
                                            else selected =
                                                if (on) selected + c.id else selected - c.id
                                        },
                                        modifier = Modifier.testTag("pick_${c.id}"),
                                    )
                                }
                                Text("${i + 1}", style = MaterialTheme.typography.labelMedium,
                                     color = MaterialTheme.colorScheme.onSurfaceVariant,
                                     modifier = Modifier.width(40.dp))
                                MangaDetailChapterLabel(c.catalogLabel, chapterStatus, Modifier.weight(1f),
                                    statusColor = when {
                                        chapterStatus == "在读" -> MaterialTheme.colorScheme.primary
                                        chapterStatus == "补齐中" || chapterStatus == "下载中" ->
                                            MaterialTheme.colorScheme.primary
                                        chapterStatus == "排队中" ->
                                            MaterialTheme.colorScheme.onSurfaceVariant
                                        chapterStatus == "部分下载 · 可补齐" -> MaterialTheme.colorScheme.primary
                                        chapterStatus == "已下载" -> MaterialTheme.colorScheme.onSurfaceVariant
                                        else -> MaterialTheme.colorScheme.onSurfaceVariant
                                    },
                                )
                            }
                            HorizontalDivider(color = MaterialTheme.colorScheme.outline)
                        }
                    }
                }
            }
        }
    }
    if (showChapterFinder) {
        detail?.let { d ->
            MangaChapterFinder(d.readingChapters, onDismiss = { showChapterFinder = false },
                onSelect = { index, chapter ->
                    showChapterFinder = false
                    onRead(index, 1, true, "", chapter.id, chapter.label)
                })
        }
    }
    if (showEinkExport) detail?.let { book ->
        MangaEinkExportDialog(gateway, ep, source, book.comicId.ifBlank { comicId }, book.title,
            onDismiss = { showEinkExport = false })
    }
    if (reserveOpen) MangaReserveDialog(gateway, ep.port, source, comicId) { reserveOpen = false }
    if (showMetadataCbz) MangaMetadataCbzDialog(gateway, ep, source, detail?.comicId ?: comicId,
        detail?.title.orEmpty(), onDismiss = { showMetadataCbz = false }, onSave = ::saveExport)
    if (showReleasePreference) MangaReleasePreferenceDialog(gateway, ep.port, comicId) { changed ->
        showReleasePreference = false
        if (changed) {
            invalidateUpdate()
            MangaReadCache.invalidateMetadata(source, comicId)
            reload()
        }
    }
    if (showCatalogMatch) CatalogMatchDialog(gateway, ep, comicId, source, { showCatalogMatch = false }) { MangaReadCache.invalidateMetadata(source, comicId); reload() }
    if (showMetadata) detail?.let { current ->
        MangaPersonalMetadataDialog(gateway, ep, source, comicId, current, loader, localCatalog,
            onDismiss = { showMetadata = false }, onSaved = {
                showMetadata = false
                MangaReadCache.invalidateMetadata(source, comicId)
                actionMsg = "漫画资料已保存"
                reload()
            })
    }
    // 删除选中话/整卷的确认弹窗：写清删什么、不删什么
    if (showTransfer) BookTransferButton(gateway, ep, "manga", comicId, source, onDismiss = { showTransfer = false })
    if (showDuplicatePages) MangaDuplicatePages(gateway, ep, source, comicId, loader) { showDuplicatePages = false }
    if (showLocalMedia) {
        val identity = detail
        LocalMediaManagerDialog(gateway, ep, identity?.source ?: source, identity?.comicId ?: comicId,
            onDismiss = { showLocalMedia = false }, onChanged = {
                MangaReadCache.invalidate(source, comicId)
                OfflineStore.invalidateMangaIndex(OfflineStore.runtimeDir(ctx), source, comicId)
                reload()
            })
    }
    if (confirmDelete) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { Text("删除选中的已下载内容？") },
            text = {
                Text("将删除选中的 ${deleteSel.size} 个话/整卷的已下载图片" +
                    "（本机文件删除后不可恢复；阅读进度与书库记录保留）。" +
                    "删除后这些章节需要联网才能重新下载。")
            },
            confirmButton = {
                TextButton(
                    onClick = {
                        confirmDelete = false
                        deleting = true
                        val requestedChapterIds = deleteSel.toList()
                        scope.launch {
                            val body = org.json.JSONObject()
                                .put("chapter_ids",
                                    org.json.JSONArray(requestedChapterIds))
                                .toString()
                            val r = gateway.httpPost(ep.port,
                                mangaPath(source, comicId, "/chapters/delete"), body)
                            // 失败响应也可能已删除部分媒体，不能保留旧的本地可读快照。
                            MangaReadCache.invalidate(source, comicId)
                            OfflineStore.invalidateMangaIndex(
                                OfflineStore.runtimeDir(ctx), source, comicId)
                            val o = runCatching { org.json.JSONObject(r.body) }.getOrNull()
                            val deleteSucceeded = r.ok && o?.optBoolean("ok") == true
                            actionMsg = if (deleteSucceeded) {
                                "已删除 ${o.optInt("deleted")} 项，释放 " +
                                    Export.human(o.optLong("freed_bytes", 0))
                            } else {
                                "删除未完成：HTTP ${r.code} · " +
                                    (o?.optString("error")?.take(80) ?: r.body.take(80)) +
                                    "。已保留选择，可重试；部分文件可能已删除，以刷新后的状态为准。"
                            }
                            if (deleteSucceeded) {
                                deleteSel = emptySet()
                                pane = MangaDetailPane.Catalog
                            }
                            deleting = false
                            reload()
                        }
                    },
                    modifier = Modifier.testTag("delete_confirm"),
                ) { Text("删除", color = WnColors.danger) }
            },
            dismissButton = {
                TextButton(onClick = { confirmDelete = false }) { Text("取消") }
            },
        )
    }

    if (confirmRemove) {
        AlertDialog(
            onDismissRequest = { confirmRemove = false },
            title = { Text("从书库移除？") },
            text = {
                Text(
                    "从书架移除只影响书架显示；已下载图片、阅读历史和收藏都会保留。\n" +
                        "删除下载图片请在「下载管理」中单独选择章节删除，不会清除阅读历史或收藏。"
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    confirmRemove = false
                    scope.launch {
                        // 注意：书库删除路由是 /api/manga/library/<source>/<comic_id>，
                        // 不是 /api/manga/<source>/<id>/library（早先写错会 404）
                        val r = gateway.httpDelete(ep.port,
                            "/api/manga/library/${Uri.encode(source)}/${Uri.encode(comicId)}")
                        actionMsg = if (r.ok) {
                            "已从书架移除，下载内容与阅读数据已保留：${detail?.title ?: comicId}"
                        } else "移除失败：HTTP ${r.code} ${r.body.take(80)}"
                        if (r.ok) onBack()
                    }
                }, modifier = Modifier.testTag("remove_keep_files")) { Text("确认移出书架") }
            },
            dismissButton = {
                Row {
                    TextButton(onClick = { confirmRemove = false }) { Text("取消") }
                }
            },
        )
    }
}

// 实时进度：两次自动保存之间的最小间隔（毫秒）。太小会疯狂打本机接口，
// 太大就"不实时"；2s 兼顾"翻页即记"与开销。
private const val PROGRESS_MIN_GAP_MS = 2000L
private const val READER_CONTROLS_IDLE_HIDE_MS = 4000L

/** Small reader-only hot zone: a deliberate center tap reveals controls without stealing page taps. */
internal fun isReaderControlHotZone(x: Float, y: Float, width: Float, height: Float, density: Float): Boolean {
    val wide = width >= 600f * density
    val cap = if (wide) 48f * density else Float.POSITIVE_INFINITY
    return density.isFinite() && density > 0f &&
        width.isFinite() && height.isFinite() && x.isFinite() && y.isFinite() &&
        width > 0f && height > 0f &&
        x in maxOf(width * 0.39f, width / 2 - cap)..minOf(width * 0.61f, width / 2 + cap) &&
        y in maxOf(height * 0.43f, height / 2 - cap)..minOf(height * 0.57f, height / 2 + cap)
}

internal fun nextUnreadMangaChapter(
    catalog: List<MangaChapter>, current: Int, readIds: Set<String>, trackedReleaseIds: Set<String>? = null,
): Int? {
    val currentId = catalog.getOrNull(current)?.id ?: return null
    return (current + 1..catalog.lastIndex).firstOrNull { index ->
        val id = catalog[index].id
        id.isNotBlank() && id != currentId && id !in readIds && (trackedReleaseIds == null || id in trackedReleaseIds)
    }
}

private enum class MangaReadHistoryState { Loading, Ready, Failed }

/** Keep hardware-key behavior aligned with the web reader without changing touch hit zones. */
internal fun mangaSpreads(count: Int, pairPages: Boolean, widePages: Set<Int>): List<IntRange> {
    val groups = mutableListOf<IntRange>()
    var page = 0
    while (page < count) {
        val first = page++
        if (pairPages && page < count && first !in widePages && page !in widePages) page++
        groups.add(first until page)
    }
    return groups
}

/** A chapter URL list is reusable only for the catalog mode that produced it. */
internal fun readerCacheMatchesCatalog(pages: MangaChapterPages, localCatalog: Boolean): Boolean =
    pages.local == localCatalog

internal fun readerStaleProcessingReason(pages: MangaChapterPages): String =
    if (pages.staleProcessing) pages.staleReason.ifBlank { "本章图片是旧版处理缓存，需联网重新获取" } else ""

// ── 原生漫画阅读器（纵向连续）────────────────────────────────

@Composable
private fun MarkMangaPageSettled(index: Int, settled: MutableMap<Int, Boolean>, onShown: (() -> Unit)? = null) {
    DisposableEffect(index, settled, onShown != null) {
        settled[index] = onShown != null
        onShown?.invoke()
        onDispose { settled.remove(index) }
    }
}

@Composable
private fun rememberMangaMatte(background: MangaPageBackground, drawable: Drawable): Color =
    remember(background, drawable) {
        val argb = if (background == MangaPageBackground.Adaptive) mangaEdgeArgb(drawable) else background.fixedArgb
        argb?.let { Color(it) } ?: WnColors.bg
    }

@Composable
@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
fun MangaReaderScreen(
    gateway: EngineGateway,
    ep: EngineEndpoint,
    source: String,
    comicId: String,
    startChapterIndex: Int,
    startPage: Int,
    loader: coil.ImageLoader,
    onBack: () -> Unit,
    /**
     * 起始落点是否精确（服务端按章节身份解析，0.64.0）。false 时**禁用自动保存**：
     * 未精确定位就自动写盘，会把"上次读到第47话"覆盖成"第1话"——用户看到的就是
     * "刚读完一本，重进却让我从第一话重读"。
     */
    startTrusted: Boolean = true,
    resumeNote: String = "",
    /** 起始话的**身份**：在自己的列表里再定位一次（列表可能与详情页不同） */
    startChapterId: String = "",
    startLabel: String = "",
    localCatalog: Boolean = false,
    onVisibleDecodedChapter: ((String) -> Unit)? = null,
    readListControls: (@Composable () -> Unit)? = null,
    requireChapterId: Boolean = false,
    onFullCatalog: (() -> Unit)? = null,
) = key(source, comicId, localCatalog) {
    ReadingScreenAwake()
    val ctx = androidx.compose.ui.platform.LocalContext.current
    var detail by remember { mutableStateOf<MangaDetail?>(null) }
    var chapterIndex by rememberSaveable(source, comicId, localCatalog) {
        mutableIntStateOf(startChapterIndex.coerceAtLeast(0))
    }
    // The route contains the original launch position. After recreation, prefer the live
    // session position saved below instead of reopening that original chapter.
    var readerSessionStarted by rememberSaveable(source, comicId, localCatalog) {
        mutableStateOf(false)
    }
    var entryUnavailable by remember { mutableStateOf(false) }
    var liveChapterId by rememberSaveable(source, comicId, localCatalog) {
        mutableStateOf(startChapterId)
    }
    var liveChapterLabel by rememberSaveable(source, comicId, localCatalog) {
        mutableStateOf(startLabel)
    }
    // 用户是否**自己**换过章（点目录/上一话/下一话）。近似落点下只有这个动作
    // 才算"用户选择了这一话"，才允许覆盖记录。
    var userNavigated by remember { mutableStateOf(startTrusted) }
    var saveNote by remember { mutableStateOf(resumeNote) }
    // 本屏实际解析出的起始话（可能与传入下标不同：按身份定位的结果）
    var startResolved by remember { mutableIntStateOf(startChapterIndex) }
    /** 本屏已进入（loadChapter 接管）的章节 id——自动保存的写入门槛 */
    var loadedChapterId by remember { mutableStateOf("") }
    var readIds by remember(source, comicId, ep) { mutableStateOf(emptySet<String>()) }
    var historyState by remember(source, comicId, ep) { mutableStateOf(MangaReadHistoryState.Loading) }
    var unreadReleases by remember { mutableStateOf<Set<String>?>(null) }
    val historyComicId = detail?.comicId?.ifBlank { comicId }
    LaunchedEffect(source, historyComicId, ep, historyState) {
        if (historyComicId == null) return@LaunchedEffect
        if (historyState != MangaReadHistoryState.Loading) return@LaunchedEffect
        val response = gateway.httpText(ep.port, mangaBookHistoryPath(source, historyComicId))
        val stored = EngineData.mangaReadChapterIds(response, source, historyComicId)
        if (stored == null) {
            historyState = MangaReadHistoryState.Failed
        } else {
            try {
                unreadReleases = if (localCatalog) null else detail?.unreadReleaseIds(gateway, ep.port)
            } catch (e: kotlinx.coroutines.CancellationException) { throw e }
            catch (e: Exception) {
                historyState = MangaReadHistoryState.Failed
                return@LaunchedEffect
            }
            // A progress POST can finish while the initial history GET is in flight.
            readIds = stored + readIds
            historyState = MangaReadHistoryState.Ready
        }
    }
    var startPageResolved by remember { mutableIntStateOf(startPage.coerceAtLeast(1)) }
    // 页码也要跟着身份走：定位到的那一话才是"上次读到的位置"
    LaunchedEffect(startChapterId, startLabel) {
        if (startChapterId.isNotBlank() || startLabel.isNotBlank()) {
            // 传进来的页码属于"记录里那一话"，只有定位结果一致时才用它
            startPageResolved = startPage.coerceAtLeast(1)
        }
    }
    var pages by remember(source, comicId, localCatalog) { mutableStateOf<MangaChapterPages?>(null) }
    // 旧版图片缓存提示（升级版 Venera 指南 §4 P0"旧缓存升级体验"）：服务端在章节
    // 元信息里带 stale_processing/stale_reason，界面要把它显示成"需要联网重新获取"，
    // 而不是让用户以为是自己手机解码坏了。
    var staleReason by remember { mutableStateOf("") }
    var rebuilding by remember { mutableStateOf(false) }
    var confirmRefetch by remember { mutableStateOf("") }
    var refetchChapter by rememberSaveable(source, comicId) { mutableStateOf("") }
    var refetchJob by rememberSaveable(source, comicId) { mutableStateOf("") }
    var refetchError by remember(chapterIndex) { mutableStateOf("") }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf<String?>(null) }
    var showToc by remember { mutableStateOf(false) }
    var showTimeline by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var showPageMarks by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var controlsVisible by remember { mutableStateOf(false) }
    val handPrefs = rememberMangaHandPreferences()
    val turnPrefs = rememberMangaTurnPreferences()
    val turnSettings = turnPrefs.settings
    var turnDialog by rememberSaveable { mutableStateOf(false) }
    var toolsOpen by remember { mutableStateOf(false) }
    var focusTools by remember { mutableStateOf(false) }
    val inputMode = LocalInputModeManager.current
    val accessibility = LocalAccessibilityManager.current
    var controllerControls by remember { mutableStateOf(false) }
    fun toggleTouchControls() {
        controllerControls = false
        controlsVisible = !controlsVisible
    }
    var readerSeekPage by remember { mutableIntStateOf(0) }
    var progressSliderDragging by remember { mutableStateOf(false) }
    var pageNo by rememberSaveable(source, comicId, localCatalog) {
        mutableIntStateOf(startPage.coerceAtLeast(1))
    }
    var liveOriginalPage by rememberSaveable(source, comicId, localCatalog) { mutableIntStateOf(startPage.coerceAtLeast(1)) }
    var awaitingBookmarkedPage by rememberSaveable(source, comicId, localCatalog) { mutableStateOf(false) }
    var missingOriginal by remember { mutableStateOf<Int?>(null) }
    androidx.compose.runtime.SideEffect {
        if (!loading && error == null && missingOriginal == null)
            pages?.let { liveOriginalPage = it.originalPage(pageNo) }
    }
    // 缩放：默认 1×（适应宽度）。只有放大后才接管拖动，否则保持正常滚动。
    var zoom by remember { mutableFloatStateOf(1f) }
    var panOffset by remember { mutableStateOf(Offset.Zero) }
    // 阅读方向：纵向连续 / 横向翻页（偏好落盘，下次进入沿用）
    var prefs by remember { mutableStateOf(ReaderPrefs.load(ctx)) }
    var background by remember { mutableStateOf(ReaderPrefs.mangaBackground(ctx)) }
    var choosingPrefetch by remember { mutableStateOf(false) }
    var choosingBackground by remember { mutableStateOf(false) }
    val imageControls = rememberMangaImageControls(source, comicId)
    val scan = remember(loadedChapterId, pages) { ScanDisplay() }
    DisposableEffect(scan) { onDispose { scan.apply(null) } }
    var magnifierEnabled by rememberSaveable(source, comicId) { mutableStateOf(false) }
    val fixedMatte = background.fixedArgb?.let { Color(it) } ?: WnColors.bg
    // null = undecided, false = keep the user's paging, true = scroll for this visit.
    var stripChoice by rememberSaveable { mutableStateOf<Boolean?>(null) }
    val stripPrefs = remember(source, comicId) { MangaStripPreferences(ctx, source, comicId) }
    var stripSettingsOpen by remember { mutableStateOf(false) }
    val paged = stripPrefs.fixedPaged ?: (prefs.horizontalPaging && stripChoice != true)
    val showSpreads = paged && prefs.wideSpreads && androidx.compose.ui.platform.LocalConfiguration.current.screenWidthDp >= 700

    var direction by remember(source, comicId) { mutableStateOf(ReaderPrefs.bookDirection(ctx, source, comicId)) }
    var choosingDirection by remember { mutableStateOf(false) }
    val rtl = if (direction == "auto") pages?.rightToLeft == true else direction == "rtl"

    var chapterLoadGeneration by remember(source, comicId, localCatalog) { mutableIntStateOf(0) }
    var openRequest by remember { mutableIntStateOf(0) }
    var leaving by remember { mutableStateOf(false) }
    val privateReading = LocalPrivateReading.current
    var reserveOpen by rememberSaveable(source, comicId) { mutableStateOf(false) }
    var reserveNotice by remember { mutableStateOf("") }
    val priorityQueue = remember(gateway, ep) { MangaReadingPriorityQueue() }
    // Rotation restores the same chapter. Only suppress a hint that already reached the sender.
    var lastPriorityChapter by rememberSaveable { mutableStateOf<String?>(null) }
    LaunchedEffect(priorityQueue) {
        priorityQueue.deliver { hint: MangaReadingPriority ->
            if (hint.chapterId != lastPriorityChapter) {
                lastPriorityChapter = hint.chapterId
                gateway.httpPost(ep.port, mangaPath(hint.source, hint.comicId, READING_PRIORITY_SUFFIX), hint.json())
            }
        }
    }
    DisposableEffect(priorityQueue) {
        onDispose { openRequest++ }
    }
    val guide = remember(chapterLoadGeneration, pages) { MangaPanelGuide() }
    val handsFree = rememberMangaHandsFree(source, comicId, localCatalog, chapterLoadGeneration, paged, showSpreads)
    val handsFreeAvailable = !loading && error == null && !entryUnavailable && missingOriginal == null &&
        !rebuilding && (pages?.count ?: 0) > 0 && zoom == 1f && readerSeekPage == 0 && !progressSliderDragging &&
        !showToc && !showPageMarks && !choosingBackground && !choosingDirection && !imageControls.open
    androidx.compose.runtime.SideEffect {
        if (handsFree.running && (!handsFreeAvailable || controlsVisible)) handsFree.stop()
    }

    // 阅读控件只在阅读画面内出现：触摸中心小热区后短暂显示，阅读继续/空闲后收起。
    // 打开目录、拖动进度条、章节/页码/缩放发生变化时重置计时；加载错误状态不抢用户操作。
    LaunchedEffect(
        controllerControls, controlsVisible, showToc, showTimeline, progressSliderDragging, pageNo, chapterIndex,
        zoom, readerSeekPage, paged, loading, error, pages, choosingPrefetch, choosingDirection, choosingBackground, handsFree.menu,
        imageControls.open, toolsOpen, turnDialog, stripSettingsOpen, accessibility,
    ) {
        if (showTimeline || toolsOpen || turnDialog || stripSettingsOpen || !controlsVisible || controllerControls || handsFree.menu || showToc || choosingPrefetch || choosingDirection || choosingBackground || imageControls.open || progressSliderDragging || loading || error != null || pages == null) {
            return@LaunchedEffect
        }
        delay(accessibility?.calculateRecommendedTimeoutMillis(READER_CONTROLS_IDLE_HIDE_MS,
            containsIcons = true, containsText = true, containsControls = true) ?: READER_CONTROLS_IDLE_HIDE_MS)
        controlsVisible = false
    }
    // 已读过的章节页数缓存：来回翻章不重复请求
    val cache = remember(source, comicId, localCatalog) { mutableStateMapOf<String, MangaChapterPages>() }
    // 页加载失败 → 就地**重试**（§8.C"图片失败重试"）：计数器进 ImageRequest 参数，
    // 参与 Coil 的缓存键 → 点一次就真的重新拉这张图，不必退出章节再进来。
    val pageCooldowns = remember(ep, source, comicId, localCatalog) { MangaPageCooldowns(ep.imagePort) }
    val retryTick = remember(source, comicId, localCatalog) { mutableStateMapOf<String, Int>() }
    // 注意：d / ch 只在渲染分支里可见，所以这两个助手显式接参（不靠闭包捕获）
    fun pageRequest(src: String, cid: String, chapterId: String,
                    p: MangaChapterPages, i: Int): ImageRequest {
        val tick = retryTick["$chapterId:${p.originalPage(i + 1)}"] ?: 0
        val url = resolveMangaPageUrl(ep.imagePort, src, cid, chapterId,
            p.entries.getOrNull(i), p.originalPage(i + 1) - 1, tick, localCatalog)
        return ImageRequest.Builder(ctx)
            .data(url)
            .fetcherFactory(MangaImageBodyFetcher)
            // The displayed bitmap stays readable across setting changes without reissuing the request.
            .allowHardware(false)
            .memoryCacheKey(url)
            .diskCacheKey(url)
            .crossfade(false)
            .build()
    }

    fun displayPage(src: String, cid: String, chapter: String, manifest: MangaChapterPages, i: Int): ImageRequest {
        val enhanced = scan.applied?.takeIf { it.slot == i }
        return if (enhanced == null) pageRequest(src, cid, chapter, manifest, i)
        else ImageRequest.Builder(ctx).data(enhanced.enhanced).allowHardware(false)
            .memoryCachePolicy(coil.request.CachePolicy.DISABLED).build()
    }

    val scope = rememberCoroutineScope()
    val bg = WnColors.bg
    /**
     * 保存阅读进度。
     *
     * 0.64.0：除 `idx`/`pos` 外还要记**章节身份**（id + 章名）。只记下标的话，
     * 目录一变（加更/删章/插番外）下标就指向别的一话，续读会落到错误章节。
     */
    suspend fun saveProgress(chIdx: Int, page: Int): Boolean {
        if (privateReading) return false
        val d = detail ?: return false
        val ch = d.readingChapters.getOrNull(chIdx) ?: return false
        // 只写"**本屏正在读**的那一话"：以"本章是否已被 loadChapter 接管"为准，
        // 而不是"图片是否加载成功"。
        //   · 为什么不能用 pages：本章图片取不到（例如刚重建过缓存、源站临时失败）时
        //     pages 为 null，用户明明停在这一话，却连"读到这一话"都不记——
        //     实测被 StaleImageBannerTest 抓出（详情页永远停在"开始阅读"）。
        //   · 为什么仍需门槛：切章过程中 chapterIndex 短暂指向别的话时，
        //     自动保存会把错误的一话写进记录（网页端就是这么把记录冲成"第1话 P1"的）。
        if (loading || awaitingBookmarkedPage || missingOriginal != null || loadedChapterId != ch.id) return false
        // 近似落点 + 用户还没自己换过章 → 不覆盖用户的记录（并把原因显示出来）
        if (!userNavigated) {
            saveNote = resumeNote.ifBlank {
                "这次没能精确定位到上次读到的那一话，已暂停自动记录，避免覆盖你的进度"
            }
            return false
        }
        val position = MangaHistoryPosition(d.source, d.comicId, chIdx, ch.id, ch.label,
            EngineData.mangaPos(ch.label, pages?.originalPage(page) ?: liveOriginalPage), d.originalTitle ?: d.title)
        val saved = if (d.source == "komga") HomeLibraryProgress.get(ctx).online(gateway, ep.port, position)
            else postMangaPosition(gateway, ep.port, position)
        if (saved && ch.id !in readIds) readIds = readIds + ch.id
        return saved
    }

    suspend fun loadChapter(idx: Int, explicitPage: Int? = null, firstAvailable: Boolean = false,
                            saveCurrent: Boolean = false, verifyBeforeMoving: Boolean = false): Boolean {
        if (leaving) return false
        val d = detail ?: return false
        val ch = d.readingChapters.getOrNull(idx) ?: return false
        // A timeline confirmation reads the new manifest while the current chapter still owns
        // its scroll, progress and image requests. Other navigation takes ownership immediately.
        var request = if (verifyBeforeMoving) openRequest else ++openRequest
        fun isCurrent() = request == openRequest && !leaving && (!verifyBeforeMoving || showTimeline)
        val preservePosition = readerSessionStarted && idx == chapterIndex
        val requestedPage = explicitPage ?: if (preservePosition) liveOriginalPage
            else if (!readerSessionStarted && idx == startResolved) startPageResolved else 1
        fun beginLoad() {
            priorityQueue.commit(null)
            chapterLoadGeneration = request
            missingOriginal = null
            liveOriginalPage = requestedPage
            readerSessionStarted = true
            liveChapterId = ch.id
            liveChapterLabel = ch.label
            loadedChapterId = ch.id
            loading = true; error = null; staleReason = ""
        }
        fun commitChapter(list: MangaChapterPages) {
            val target = if (firstAvailable) list.originalPage(1) else requestedPage
            val baseSlot = list.slotForPage(target)
            val side = if (!privateReading && baseSlot != null && list.entries.getOrNull(baseSlot - 1)?.scanSide?.isNotEmpty() == true)
                scanAnchor(ctx, comicId, ch.id, target) else ""
            val slot = if (baseSlot != null && side.isNotEmpty() && list.originalPage(baseSlot + 1) == target &&
                list.entries.getOrNull(baseSlot)?.scanSide == side) baseSlot + 1 else baseSlot
            liveOriginalPage = target
            awaitingBookmarkedPage = false
            missingOriginal = if (slot == null) target else null
            pageNo = slot ?: 1
            pages = list.anchored(target)
            staleReason = readerStaleProcessingReason(list)
            chapterIndex = idx
            loading = false
        }
        fun matchesChapter(list: MangaChapterPages) =
            list.count > 0 && (list.chapterId.isEmpty() || list.chapterId == ch.id)
        if (!verifyBeforeMoving) {
            if (saveCurrent) {
                saveProgress(chapterIndex, pageNo)
                if (!isCurrent()) return false
                userNavigated = true
            }
            beginLoad()
            val remembered = cache[ch.id]?.takeIf { readerCacheMatchesCatalog(it, localCatalog) }
                ?: MangaReadCache.getUrls(d.source, d.comicId, ch.id, localCatalog)
            // A confirmed transfer may have finished while this reader was closed.
            val hit = remembered?.takeUnless { localCatalog && d.source == "jm" && it.staleProcessing }
            if (d.source != "local_cbz" && hit != null && hit.pageNumbers.isEmpty() && matchesChapter(hit)) {
                cache[ch.id] = hit
                commitChapter(hit)
                return true
            }
        }
        val urlsPath = readerChapterUrls(d.source, d.comicId, ch.id, localCatalog)
        var r = gateway.httpText(ep.port, urlsPath)
        if (!isCurrent()) return false
        var p = if (r.ok) EngineData.mangaChapterUrls(r.body)?.takeIf(::matchesChapter) else null
        if (p == null && !verifyBeforeMoving) {
            delay(1500)
            if (!isCurrent()) return false
            r = gateway.httpText(ep.port, urlsPath)
            if (!isCurrent()) return false
            p = if (r.ok) EngineData.mangaChapterUrls(r.body)?.takeIf(::matchesChapter) else null
        }
        if (verifyBeforeMoving) {
            checkNotNull(p) { "无法读取目标章节，已保留当前位置。" }
            check(p.slotForPage(requestedPage) != null) { "原第 ${requestedPage} 页当前不可读，已保留当前位置。" }
            if (saveCurrent) saveProgress(chapterIndex, pageNo)
            if (!isCurrent()) return false
            request = ++openRequest
            userNavigated = true
            beginLoad()
        }
        if (p == null) {
            pages = null
            chapterIndex = idx
            error = "本话暂时取不到图片：HTTP ${r.code}" +
                if (r.body.isNotBlank()) " · ${r.body.take(120)}" else ""
            loading = false
            return false
        }
        cache[ch.id] = p
        MangaReadCache.putUrls(d.source, d.comicId, ch.id, p, localCatalog)
        commitChapter(p)
        return true
    }

    val catalog = detail?.readingChapters.orEmpty()
    val nextUnread = remember(catalog, chapterIndex, readIds, unreadReleases) {
        nextUnreadMangaChapter(catalog, chapterIndex, readIds, unreadReleases)
    }
    val hasFollowingChapter = chapterIndex in 0 until catalog.lastIndex
    val unreadLabel = when {
        !hasFollowingChapter -> "后续无未读"
        historyState == MangaReadHistoryState.Failed -> if (source == "mangadex" && !localCatalog) "重试读取未读信息" else "重试读取已读记录"
        historyState == MangaReadHistoryState.Loading -> "正在读取已读记录"
        nextUnread == null -> "后续无未读"
        else -> "下一条未读"
    }
    val unreadEnabled = !loading && hasFollowingChapter && (
        historyState == MangaReadHistoryState.Failed ||
            (historyState == MangaReadHistoryState.Ready && nextUnread != null))
    var gapPrompt by remember(catalog, chapterIndex) { mutableStateOf<MangaGapPrompt?>(null) }
    fun requestChapter(target: Int, firstAvailable: Boolean = false) {
        val chapter = catalog.getOrNull(target) ?: return
        if (loading || gapPrompt != null) return
        handsFree.stop()
        val open: () -> Unit = {
            scope.launch { loadChapter(target, firstAvailable = firstAvailable, saveCurrent = true) }
        }
        val gap = mangaChapterGap(catalog, chapterIndex, target)
        if (gap == null) open() else gapPrompt = MangaGapPrompt(gap, chapter.label, open)
    }
    fun stepChapter(step: Int) = requestChapter(chapterIndex + step)

    gapPrompt?.let { prompt ->
        MangaGapDialog(prompt, localCatalog || detail?.localOnly == true, detail?.catalogIncomplete == true,
            dismiss = { gapPrompt = null },
            catalog = {
                if (!privateReading && source != "local_cbz" && onFullCatalog != null) onFullCatalog()
                else showToc = true
            },
            catalogLabel = if ((privateReading || onFullCatalog == null) && localCatalog && source != "local_cbz")
                "查看本地目录" else "查看完整目录")
    }

    fun openNextUnread() {
        if (historyState == MangaReadHistoryState.Failed) {
            historyState = MangaReadHistoryState.Loading
            return
        }
        val target = nextUnread ?: return
        requestChapter(target, firstAvailable = true)
    }

    // 同作品的完整/本地目录是两种不同阅读会话；切换时取消旧加载并取对应目录。
    LaunchedEffect(source, comicId, localCatalog, gateway, ep) {
        // 详情缓存命中（详情页预载）→ 零往返直接开章节；否则联网取，失败自动重试 1 次
        var lastCode = 0
        val cached = MangaReadCache.getDetail(source, comicId, localCatalog)
        if (cached != null && (!requireChapterId || cached.readingChapters.any { it.id == startChapterId })) {
            detail = cached
        } else {
            // 失败重试同样只在快速失败时（<12s）；超时链路重试等于把等待翻倍
            val t0 = System.currentTimeMillis()
            val catalogSuffix = if (localCatalog) "?catalog=local" else ""
            var r = gateway.httpText(ep.port, mangaPath(source, comicId, catalogSuffix))
            lastCode = r.code
            var d = r.readMangaDetail()
            if (d == null && System.currentTimeMillis() - t0 < 12_000) {
                delay(1500)
                r = gateway.httpText(ep.port, mangaPath(source, comicId, catalogSuffix))
                lastCode = r.code
                d = r.readMangaDetail()
            }
            detail = d
            if (d != null) MangaReadCache.putDetail(source, comicId, d, localCatalog)
        }
        val d = detail
        if (d == null) {
            loading = false
            error = "读取目录失败" + if (lastCode != 0) "：HTTP $lastCode" else ""
            return@LaunchedEffect
        }
        // 0.64.0：起始话**在本屏自己的列表里按身份重新定位**。详情页与阅读器
        // 各自取详情（一个可能来自下载缓存、一个是源站最新），只传下标会在两份
        // 列表不一致时打开别的一话——用户看到的就是"继续阅读打开的又不是记录里那一话"。
        val requestedId = if (readerSessionStarted) liveChapterId else startChapterId
        val requestedLabel = if (readerSessionStarted) liveChapterLabel else startLabel
        val hasIdentity = requestedId.isNotBlank() || requestedLabel.isNotBlank()
        val fallbackIndex = if (hasIdentity) -1 else startChapterIndex.coerceAtLeast(0)
        val idx = if (requireChapterId && requestedId.isNotBlank()) {
            d.readingChapters.indexOfFirst { it.id == requestedId }
        } else {
            MangaResumeResolver.resolve(d.readingChapters, requestedId, requestedLabel, fallbackIndex)
        }
        if (idx < 0) {
            loading = false
            entryUnavailable = true
            return@LaunchedEffect
        }
        startResolved = idx
        loadChapter(idx)
    }

    // 系统返回（手势/返回键）与顶栏返回按钮必须同样保存进度：此前只有顶栏按钮
    // 保存，用手势返回就丢进度——"刚读完退出再进又让我从第一话读"的一个来源。
    // 保存**限时等待 1.5s**：引擎线程被图片回源占满时，无界等待会把退出冻住
    // （实测"漫画加载时无法返回"即此）。超时照样退出——阅读中每 2s 的领先写
    // + 停稳 1.2s 的尾写几乎总已落盘，不会丢进度。
    fun leaveReader() {
        if (leaving) return
        leaving = true
        openRequest++
        priorityQueue.commit(null)
        handsFree.stop()
        scope.launch {
            kotlinx.coroutines.withTimeoutOrNull(1500) {
                saveProgress(chapterIndex, pageNo)
            }
            onBack()
        }
    }

    fun openToolbarSettings() {
        focusTools = true
        toolsOpen = true
    }
    fun openTimeline() {
        handsFree.stop()
        toolsOpen = false
        showTimeline = true
    }
    val chapterControls: @Composable () -> Unit = {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            TextButton(
                onClick = { toolsOpen = false; stepChapter(-1) },
                enabled = chapterIndex > 0,
            ) { Text("上一话") }
            Text(
                buildString {
                    append(chapterIndex + 1).append(" / ")
                        .append(detail?.readingChapters?.size ?: 0)
                    pages?.let {
                        append(" · $pageNo/").append(it.count).append("页")
                        if (it.expectedCount > it.count) append(" · 全章${it.expectedCount}页，本地${it.count}页")
                        if (it.originalPage(pageNo) != pageNo) append(" · 原第${it.originalPage(pageNo)}页")
                    }
                    if (zoom > 1f) {
                        append(" · 缩放 ")
                        append(String.format(java.util.Locale.US, "%.1f", zoom))
                        append("×")
                    }
                },
                color = WnColors.ink,
                style = MaterialTheme.typography.labelMedium,
                textAlign = TextAlign.Center,
                modifier = Modifier.weight(1f).then(if (handPrefs.hand == MangaToolbarHand.Default)
                        Modifier.testTag("reader_progress_label") else Modifier),
            )
            if (handPrefs.hand == MangaToolbarHand.Default && !loading && pages != null) TimelineButton(::openTimeline)
            TextButton(
                onClick = { toolsOpen = false; stepChapter(1) },
                enabled = chapterIndex + 1 < (detail?.readingChapters?.size ?: 0),
            ) { Text("下一话") }
        }
    }
    var halfOpen by rememberSaveable { mutableStateOf(false) }
    var panelsOpen by rememberSaveable { mutableStateOf(false) }
    var splitOpen by rememberSaveable { mutableStateOf(false) }
    val joinPages = pages
    if ((splitOpen || panelsOpen) && joinPages != null && !loading) {
        val id = loadedChapterId
        val directory = remember(comicId, id) {
            val candidates = mangaMediaRoots(OfflineStore.runtimeDir(ctx)).map { root -> File(root, "local_cbz/$comicId/$id") }
            candidates.firstOrNull { it.isDirectory } ?: candidates.first()
        }
        if (panelsOpen) MangaPanelEdits(directory, joinPages.originalPage(pageNo), rtl, loader) { panelsOpen = false }
        else MangaScanHalves(directory, joinPages.originalPage(pageNo), joinPages.entries.getOrNull(pageNo - 1)?.scanSide.orEmpty(), rtl, loader,
            close = { splitOpen = false }) { page, side ->
            splitOpen = false
            setScanAnchor(ctx, comicId, id, page, side)
            MangaReadCache.invalidate(source, comicId)
            scope.launch { loadChapter(chapterIndex, explicitPage = page) }
        }
    }
    if (halfOpen && joinPages != null && !loading) {
        val id = loadedChapterId
        val pairs = joinPages.entries.filter { it.joinedFirst > 0 }.associate { it.joinedFirst to it.firstSide }
        val anchor = joinPages.originalPage(pageNo)
        MangaHalfSpreads(anchor, joinPages.pageNumbers.distinct().size + pairs.size, pairs, rtl, loader,
            image = { n -> joinPages.imageUrl(ep.imagePort, source, comicId, id, n - 1) },
            close = { halfOpen = false }) { first, side, previous ->
            val body = JSONObject().put("first", first).put("side", side).put("previous", previous ?: JSONObject.NULL)
            val response = gateway.httpPost(ep.port,
                "/api/manga/local_cbz/${Uri.encode(comicId)}/chapter/${Uri.encode(id)}/half-spreads", body.toString())
            check(response.ok) { runCatching { JSONObject(response.body).getString("error") }.getOrDefault("保存失败") }
            MangaReadCache.invalidate(source, comicId)
            halfOpen = false
            scope.launch { loadChapter(chapterIndex, explicitPage = anchor) }
        }
    }
    val readingTools: @Composable () -> Unit = {
        FlowRow {
            if (handPrefs.hand == MangaToolbarHand.Default) {
                TextButton(onClick = ::openToolbarSettings,
                    modifier = Modifier.readerInitialFocus(controllerControls && focusTools && !toolsOpen)) { Text("操作栏布局") }
                TextButton(onClick = { handsFree.stop(); turnDialog = true }) { Text("翻页与快捷键") }
            }
            TextButton(onClick = { toolsOpen = false; openNextUnread() }, enabled = unreadEnabled,
                modifier = Modifier.testTag("manga_next_unread")) { Text(unreadLabel) }
            if (!localCatalog && !privateReading && detail?.localOnly == false && source != "local_cbz") {
                ReserveEntry { toolsOpen = false; reserveOpen = true }
            }
            MangaHandsFreeMenu(handsFree, paged, handsFreeAvailable) {
                toolsOpen = false
                controlsVisible = false
                handsFree.start()
            }
            Box {
                TextButton(onClick = { choosingBackground = true }) { Text("背景 · " + background.label) }
                DropdownMenu(expanded = choosingBackground, onDismissRequest = { choosingBackground = false }) {
                    for (value in MangaPageBackground.entries) {
                        DropdownMenuItem(text = { Text(if (background == value) "✓ ${value.label}" else value.label) }, onClick = {
                            background = value
                            ReaderPrefs.setMangaBackground(ctx, value)
                            choosingBackground = false
                        })
                    }
                }
            }
            MangaMagnifierToggle(magnifierEnabled) {
                magnifierEnabled = !magnifierEnabled
                toolsOpen = false
                controlsVisible = false
            }
            MangaImageSettingsButton(imageControls, onScan = if (!loading && error == null &&
                missingOriginal == null && (pages?.count ?: 0) > 0) ({
                handsFree.stop()
                toolsOpen = false
                scan.slot = pageNo - 1
            }) else null)
            if (source == "local_cbz" && joinPages != null && !loading) {
                if (!privateReading) TextButton(onClick = { handsFree.stop(); toolsOpen = false; splitOpen = true }) { Text("扫描跨页分半") }
                if (!privateReading) TextButton(onClick = { handsFree.stop(); toolsOpen = false; panelsOpen = true }) { Text("校正本页分镜") }
                TextButton(onClick = { handsFree.stop(); toolsOpen = false; halfOpen = true }) { Text("拼接相邻半页") }
            }
            PanelGuideButton(guide, pageNo - 1) {
                handsFree.stop()
                toolsOpen = false
                controlsVisible = false
            }
            TextButton(onClick = { toolsOpen = false; stripSettingsOpen = true }) { Text("条漫识别") }
            MangaPrefetchMenu(prefs.mangaPrefetchPages, choosingPrefetch, { choosingPrefetch = it }) {
                prefs = prefs.copy(mangaPrefetchPages = it)
                ReaderPrefs.save(ctx, prefs)
            }
            if (paged) {
                Box {
                    TextButton(onClick = { choosingDirection = true }) {
                        Text("本书页序 · " + if (rtl) "右开" else "左开")
                    }
                    DropdownMenu(expanded = choosingDirection, onDismissRequest = { choosingDirection = false }) {
                        for ((value, label) in listOf("auto" to "按原书", "rtl" to "从右向左", "ltr" to "从左向右")) {
                            DropdownMenuItem(text = { Text(if (direction == value) "✓ $label" else label) }, onClick = {
                                direction = value
                                ReaderPrefs.setBookDirection(ctx, source, comicId, value)
                                choosingDirection = false
                            })
                        }
                    }
                }
            }
        }
    }
    val pageCount = if (loading || error != null || entryUnavailable || missingOriginal != null) 0 else pages?.count ?: 0
    fun seekPage(target: Int) {
        if (target !in 1..pageCount) return
        pageNo = target
        readerSeekPage = target
    }
    val positionSlider: @Composable () -> Unit = {
        MangaToolbarSlider(pageNo, pageCount, seek = {
            progressSliderDragging = true
            seekPage(it)
        }, finished = { progressSliderDragging = false })
    }
    fun openToolbarToc() {
        controlsVisible = false
        showToc = true
    }
    fun openAccessibleControls() {
        focusTools = false
        handsFree.stop()
        controllerControls = true
        controlsVisible = true
    }

    BackHandler(onBack = ::leaveReader)
    BackHandler(enabled = showToc || controlsVisible) {
        showToc = false
        controlsVisible = false
    }

    Scaffold(
        topBar = {
            if (controlsVisible) {
            TopAppBar(
                title = {
                    val d = detail
                    val ch = d?.readingChapters?.getOrNull(chapterIndex)
                    Text(
                        listOfNotNull(d?.title, ch?.label).joinToString(" · ").ifBlank { "漫画阅读" },
                        maxLines = 1, overflow = TextOverflow.Ellipsis,
                        style = MaterialTheme.typography.titleMedium,
                    )
                },
                navigationIcon = {
                    IconButton(onClick = ::leaveReader) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "返回")
                    }
                },
                actions = {
                    if (handPrefs.hand == MangaToolbarHand.Default) {
                        TextButton(onClick = ::openToolbarToc,
                            modifier = Modifier.readerInitialFocus(controllerControls && !toolsOpen && !focusTools)) { Text("目录") }
                    }
                    TextButton(onClick = {
                        val nextPaged = !paged
                        stripChoice = false
                        if (stripPrefs.automatic || stripPrefs.fixedPaged != null) stripPrefs.fixLayout(nextPaged)
                        else {
                            prefs = prefs.copy(horizontalPaging = nextPaged)
                            ReaderPrefs.save(ctx, prefs)
                        }
                    }) { Text(if (paged) "连续" else "翻页") }
                    // 点按=双击的等价入口（更好发现，也便于自动验收）
                    TextButton(onClick = {
                        if (zoom > 1f) { zoom = 1f; panOffset = Offset.Zero } else { zoom = 2f }
                    }) { Text(if (zoom > 1f) "复位" else "放大") }
                },
            )
            }
        },
        bottomBar = {
            if (controlsVisible) {
                if (handPrefs.hand == MangaToolbarHand.Default) {
                    Surface(color = WnColors.surface) {
                        Column(Modifier.fillMaxWidth().padding(horizontal = WnSpace.sm, vertical = WnSpace.xs)) {
                            HorizontalDivider(color = WnColors.line)
                            chapterControls()
                            // Keep chapter and position controls reachable even with large fonts or a short window.
                            val toolsHeight = (LocalConfiguration.current.screenHeightDp / 4).dp.coerceAtLeast(48.dp)
                            Column(Modifier.heightIn(max = toolsHeight).verticalScroll(rememberScrollState())) {
                                readingTools()
                            }
                            positionSlider()
                        }
                    }
                } else {
                    MangaHandToolbar(handPrefs, pageNo, pageCount, controllerControls && !toolsOpen && !focusTools,
                        ::openToolbarToc, ::seekPage, ::openToolbarSettings,
                        openTimeline = ::openTimeline, requestToolsFocus = controllerControls && !toolsOpen && focusTools, slider = positionSlider)
                }
            }
        },
    ) { pad ->
        Box(Modifier.fillMaxSize().background(bg).padding(pad)) {
            val d = detail
            val p = pages
            when {
                loading -> Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() }
                entryUnavailable -> Column(Modifier.fillMaxSize().padding(WnSpace.xl), Arrangement.Center) {
                    Text("目录已变化，找不到所选章节。请返回并刷新目录。")
                    TextButton(onClick = onBack) { Text("返回") }
                }
                error != null -> Column(Modifier.fillMaxSize().padding(WnSpace.xl), Arrangement.Center) {
                    Text(error!!, color = MaterialTheme.colorScheme.error, textAlign = TextAlign.Center)
                    Spacer(Modifier.height(WnSpace.md))
                    Row(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                        Button(onClick = { scope.launch { loadChapter(chapterIndex) } }) { Text("重试") }
                        OutlinedButton(onClick = {
                            cache.remove(d?.readingChapters?.getOrNull(chapterIndex)?.id ?: "")
                            scope.launch { loadChapter(chapterIndex) }
                        }) { Text("重新拉取") }
                    }
                    if (p != null && p.count > 0) {
                        Spacer(Modifier.height(WnSpace.sm))
                        Text("本话已有 ${p.count} 页", color = WnColors.inkDim,
                             style = MaterialTheme.typography.bodySmall)
                    }
                }
                missingOriginal != null && p != null -> Column(Modifier.fillMaxSize().padding(WnSpace.xl), Arrangement.Center) {
                    Text("原第 ${missingOriginal} 页当前不可读，已保留阅读记录。")
                    Button(onClick = { scope.launch {
                        userNavigated = true
                        loadChapter(chapterIndex, p.originalPage(1))
                    } }) { Text("从原第 ${p.originalPage(1)} 页阅读") }
                }
                d == null || p == null || p.count <= 0 -> Box(Modifier.fillMaxSize(), Alignment.Center) {
                    Text("没有可显示的内容", color = WnColors.inkDim)
                }
                else -> key(source, comicId, localCatalog, d.readingChapters[chapterIndex].id, paged, showSpreads, chapterLoadGeneration) {
                    val ch = d.readingChapters[chapterIndex]
                    if (userNavigated && loadedChapterId == ch.id && !awaitingBookmarkedPage) {
                        ReportMangaPage(source, comicId, chapterIndex, ch.id, ch.label, liveOriginalPage, d.title)
                    }
                    if (scan.slot >= 0 && loadedChapterId == ch.id) {
                        MangaScanComparison(scan, p.count, { i -> p.originalPage(i + 1) }, loader, read = { i, file ->
                            val shown = pageRequest(d.source, d.comicId, ch.id, p, i).data.toString()
                            val local = if (shown.startsWith(ep.imageOrigin + "/api/manga/")) shown else
                                p.imageUrl(ep.imagePort, d.source, d.comicId, ch.id, p.originalPage(i + 1) - 1)
                            readScanOriginal(ep, loader, shown, local, file)
                        }, enhance = { enhanceScan(ep, it) }, onApply = { i -> controlsVisible = false; seekPage(i + 1) })
                    }
                    MangaPanelDialog(guide, p.count, { slot -> p.originalPage(slot + 1) }, ep, rtl,
                        imageControls.filter, imageControls.pigment, imageControls.refresh, ch.id, publisher = { slot ->
                            p.publisherData?.let { book ->
                                withContext(Dispatchers.Default) {
                                    val leaf = p.entries.getOrNull(slot)
                                    val derived = (leaf?.joinedFirst ?: 0) > 0 || !leaf?.scanSide.isNullOrEmpty()
                                    PublisherBook(book).page(p.originalPage(slot + 1), derived)
                                }
                            }
                        }) { slot -> readerSeekPage = slot + 1 }
                    val guidedSlot = guide.slot
                    LaunchedEffect(guidedSlot, guide.displayed[guidedSlot]) {
                        if (guide.displayed[guidedSlot] != null && pageNo != guidedSlot + 1) {
                            userNavigated = true
                            pageNo = guidedSlot + 1
                            saveProgress(chapterIndex, pageNo)
                        }
                    }
                    val renderedRequest = chapterLoadGeneration
                    val strip = remember { MangaStripEvidence(d.tags) }
                    val canSuggestStrip = paged && direction == "auto" && stripChoice == null &&
                        stripPrefs.fixedPaged == null && p.doublePages.isEmpty()
                    val priority = remember { d.readingPriority(chapterIndex, localCatalog, p) }
                    // A decoded page in the live viewport confirms entry, including a Coil cache hit.
                    fun pageShown() {
                        if (privateReading || renderedRequest != openRequest || leaving) return
                        if (priority == null) lastPriorityChapter = null
                        priorityQueue.commit(priority)
                    }
                    // 切换连续/翻页模式会重建视图状态，但阅读位置属于章节而不是
                    // 某种视图：必须从当前实时页码恢复，不能退回进入阅读器时的落点。
                    val initial = (pageNo - 1).coerceIn(0, (p.count - 1).coerceAtLeast(0))
                    val listState = rememberLazyListState(initialFirstVisibleItemIndex = initial)
                    val spreads = remember(p.count, p.doublePages, showSpreads) {
                        mangaSpreads(p.count, showSpreads, p.doublePages)
                    }
                    val screenForPage = remember(spreads) {
                        IntArray(p.count).also { map ->
                            spreads.forEachIndexed { screen, range -> range.forEach { map[it] = screen } }
                        }
                    }
                    // Only pageNo survives recreation. A saved numeric spread can point at a
                    // different image after a width change or a switch to single-page mode.
                    val pagerState = remember(spreads) {
                        PagerState(currentPage = screenForPage[initial]) { spreads.size }
                    }
                    MangaHandsFreeMotion(handsFree, paged, listState, pagerState)
                    val pageScope = rememberCoroutineScope()
                    LaunchedEffect(readerSeekPage, ch.id, paged) {
                        val requested = readerSeekPage
                        if (requested <= 0) return@LaunchedEffect
                        val target = (requested - 1).coerceIn(0, p.count - 1)
                        if (paged) pagerState.scrollToPage(screenForPage[target])
                        else listState.scrollToItem(target)
                        if (readerSeekPage != requested) return@LaunchedEffect
                        if (guide.slot < 0) {
                            userNavigated = true
                            pageNo = target + 1
                            saveProgress(chapterIndex, pageNo)
                        }
                        // A newer thumb position may arrive during the history POST, before
                        // its LaunchedEffect starts. Keep that seek pending for the reader.
                        if (readerSeekPage == requested) readerSeekPage = 0
                    }
                    LaunchedEffect(ch.id, p.count, paged) {
                        // 两种模式共用同一套进度保存：连续模式看首个可见项，翻页模式看当前页
                        val flow = if (paged) snapshotFlow { pagerState.currentPage }
                                   else snapshotFlow { listState.firstVisibleItemIndex }
                        // 实时记录（用户要求"应该实时记录阅读进度"）：位置一变就**先写一次**
                        // （两次写之间至少间隔 2s），停稳后再补一次尾写。
                        // 旧实现是 collectLatest + delay(1200)：连续滚动时每次都被取消，
                        // 一路都在"等停"，只有停顿那一刻才真正落盘，中途卡死/被杀就丢进度。
                        var lastAt = 0L
                        flow.collect { pos ->
                            if (!progressSliderDragging && readerSeekPage == 0 && guide.slot < 0) {
                                pageNo = if (!paged) (pos + 1).coerceAtMost(p.count)
                                    else if (pageNo - 1 in spreads[pos]) pageNo
                                    else spreads[pos].first + 1
                                p.entries.getOrNull(pageNo - 1)?.scanSide?.takeIf { it.isNotEmpty() && !privateReading }?.let {
                                    setScanAnchor(ctx, comicId, ch.id, p.originalPage(pageNo), it)
                                }
                                val now = System.currentTimeMillis()
                                if (now - lastAt >= PROGRESS_MIN_GAP_MS) {
                                    lastAt = now
                                    saveProgress(chapterIndex, pageNo)
                                }
                            }
                        }
                    }
                    // 换章时把缩放复位，避免上一话的放大状态带到新的一话
                    // 尾写：位置停稳 1.2s 后再写一次（领先写被 2s 间隔挡掉时靠它兜底）
                    LaunchedEffect(ch.id, pageNo, chapterIndex) {
                        delay(1200)
                        saveProgress(chapterIndex, pageNo)
                    }
                    // 切后台/锁屏也要保存（Android 可能在之后随时冻结进程）
                    val lifecycleOwner = androidx.lifecycle.compose.LocalLifecycleOwner.current
                    DisposableEffect(lifecycleOwner) {
                        val obs = androidx.lifecycle.LifecycleEventObserver { _, ev ->
                            if (ev == androidx.lifecycle.Lifecycle.Event.ON_STOP) {
                                scope.launch { saveProgress(chapterIndex, pageNo) }
                            }
                        }
                        lifecycleOwner.lifecycle.addObserver(obs)
                        onDispose { lifecycleOwner.lifecycle.removeObserver(obs) }
                    }
                    LaunchedEffect(ch.id) { zoom = 1f; panOffset = Offset.Zero }
                    val reversedOnScreen = rtl != (LocalLayoutDirection.current == LayoutDirection.Rtl)
                    val visible by remember(listState, pagerState, reversedOnScreen) {
                        derivedStateOf {
                            if (paged) pagerState.layoutInfo.visibleMangaSlots(spreads, zoom, panOffset, reversedOnScreen)
                            else listState.layoutInfo.visibleMangaSlots(p.count, zoom, panOffset)
                        }
                    }
                    val reportLocalRepair: ((String) -> Unit)? = if (localCatalog && source == "jm") ({ reason ->
                        if (!leaving && openRequest == renderedRequest && loadedChapterId == ch.id) {
                            staleReason = "$reason，可联网重新获取本章"
                        }
                    }) else null
                    fun retryPage(index: Int, attempt: Int, model: ImageRequest) {
                        if (leaving || openRequest != renderedRequest || index !in visible) return
                        val key = "${ch.id}:${p.originalPage(index + 1)}"
                        if ((retryTick[key] ?: 0) == attempt && pageCooldowns.allowRetry(model)) {
                            retryTick[key] = attempt + 1
                        }
                    }
                    val settled = remember { mutableStateMapOf<Int, Boolean>() }
                    val pageVisible = if (guide.slot >= 0) guide.displayed[guide.slot] != null else visible.any { settled[it] == true }
                    val chapterVisible = gapPrompt == null && !leaving && !loading && loadedChapterId == ch.id &&
                        !halfOpen && !showTimeline && !showToc && !showPageMarks && !toolsOpen && !turnDialog && !stripSettingsOpen &&
                        !choosingBackground && !choosingPrefetch && !choosingDirection && !handsFree.menu &&
                        scan.slot < 0 && !imageControls.open && pageVisible
                    VisibleReading("manga", chapterVisible && !reserveOpen)
                    if (chapterVisible && !reserveOpen && renderedRequest == openRequest &&
                        !progressSliderDragging && readerSeekPage == 0 && guide.slot < 0) {
                        val slot = if (paged) {
                            val spread = spreads[pagerState.settledPage]
                            spread.first.takeIf { !pagerState.isScrollInProgress &&
                                spread.any { i -> i in visible && settled[i] == true } }
                        } else (pageNo - 1).takeIf {
                            !listState.isScrollInProgress && it in visible && settled[it] == true
                        }
                        EinkPageDisplayed(imageControls.refresh, ch.id, slot?.let { p.originalPage(it + 1) })
                    }
                    if (chapterVisible && !reserveOpen && !privateReading && !localCatalog && !d.localOnly &&
                        source != "local_cbz" && !p.staleProcessing && renderedRequest == openRequest) {
                        AdvanceMangaReserve(gateway, ep.port, d, chapterIndex) { reserveNotice = it }
                    }
                    if (onVisibleDecodedChapter != null && chapterVisible) {
                        ReadListPageDisplayed(ch.id, onVisibleDecodedChapter)
                    }
                    val window by remember(listState, pagerState, reversedOnScreen) {
                        derivedStateOf {
                            if (leaving || loading || openRequest != renderedRequest || loadedChapterId != ch.id || progressSliderDragging || readerSeekPage != 0 ||
                                guide.slot >= 0 || !visible.all { it in settled }) IntRange.EMPTY
                            else mangaPrefetchWindow(visible, p.count, prefs.mangaPrefetchPages)
                        }
                    }
                    // Wait for the visible painters, then use one cancellable request at a time.
                    // Both paths use the same Coil loader and cache keys. A seek or smaller
                    // window cancels the old work before any more pages can enter its queue.
                    LaunchedEffect(window, loader) {
                        val viewport = if (paged) pagerState.layoutInfo.viewportSize else listState.layoutInfo.viewportSize
                        for (i in window) {
                            // The range iterator captures its original bounds. After a suspended
                            // Coil load, the setting or viewport can change before recomposition
                            // cancels this effect. Read the live window before each dispatch.
                            coroutineContext.ensureActive()
                            if (i !in window) break
                            val model = pageRequest(d.source, d.comicId, ch.id, p, i)
                            if (pageCooldowns[model] != null) continue
                            val request = model.newBuilder()
                            if (paged) {
                                val range = spreads[screenForPage[i]]
                                val width = if (range.first == range.last) viewport.width else (viewport.width + 1) / 2
                                request.size(width, viewport.height).scale(coil.size.Scale.FIT)
                            } else {
                                request.size(coil.size.Dimension(viewport.width), coil.size.Dimension.Undefined)
                            }
                            val result = loader.execute(request.build())
                            coroutineContext.ensureActive()
                            if (result is coil.request.ErrorResult) pageCooldowns.record(model, result.throwable)
                        }
                    }
                    val transformState = rememberTransformableState { zoomChange, panChange, _ ->
                        val next = (zoom * zoomChange).coerceIn(1f, 5f)
                        zoom = next
                        panOffset = if (next > 1f) panOffset + panChange else Offset.Zero
                    }
                    fun turnPage(step: Int, animate: Boolean = false) {
                        handsFree.stop()
                        pageScope.launch {
                            if (paged) {
                                val target = pagerState.currentPage + step
                                if (target in spreads.indices) {
                                    userNavigated = true
                                    if (animate) pagerState.animateScrollToPage(target) else pagerState.scrollToPage(target)
                                }
                            } else if (if (step > 0) listState.canScrollForward else listState.canScrollBackward) {
                                userNavigated = true
                                listState.scrollReaderPage(step)
                            }
                        }
                    }
                    val tapPage by rememberUpdatedState<(Int) -> Unit> { if (zoom == 1f) turnPage(it, animate = true) }
                    MangaMagnifierViewport(magnifierEnabled, loader, imageFilter = imageControls.filter, pigment = imageControls.pigment,
                        contentModifier = Modifier.fillMaxSize()
                            .interruptMangaHandsFree(handsFree)
                            .semantics {
                                if (!controlsVisible && !showToc && !showPageMarks) {
                                    customActions = listOf(CustomAccessibilityAction("显示阅读工具") {
                                        openAccessibleControls()
                                        true
                                    })
                                }
                            }
                            .readerController(gapPrompt == null && guide.slot < 0 && !showTimeline && !showToc && !showPageMarks && !choosingBackground && !choosingPrefetch &&
                                !choosingDirection && !handsFree.menu && !imageControls.open && !toolsOpen && !turnDialog && !stripSettingsOpen,
                                paged = paged, rtl = rtl, requestFocus = !controlsVisible, shortcuts = turnSettings,
                                onPage = { turnPage(it) },
                                onChapter = ::stepChapter,
                                onMenu = {
                                    inputMode.requestInputMode(InputMode.Keyboard)
                                    openAccessibleControls()
                                },
                            )
                            .graphicsLayer {
                                scaleX = zoom; scaleY = zoom
                                translationX = panOffset.x; translationY = panOffset.y
                            }
                            // 只有放大状态才接管手势，否则让 LazyColumn 正常滚动
                            .transformable(state = transformState, enabled = zoom > 1f)
                            .pointerInput(ch.id, paged) {
                                // Continuous scrolling owns its tap detector on LazyColumn:
                                // its scrollable consumes DOWN before this parent can accept it.
                                if (!paged) return@pointerInput
                                // Horizontal pages own single taps below.
                                detectTapGestures(onDoubleTap = {
                                    if (zoom > 1f) { zoom = 1f; panOffset = Offset.Zero } else { zoom = 2f }
                                })
                            },
                    ) { lensPages ->
                    if (paged) {
                        // 横向翻页：一屏一页，整页可见（ContentScale.Fit），左右滑动翻页
                        HorizontalPager(
                            state = pagerState, reverseLayout = rtl,
                            modifier = Modifier.fillMaxSize().testTag("manga_pager"),
                        ) { screen ->
                            Box(
                                Modifier.fillMaxSize().pointerInput(ch.id, screen, rtl, turnSettings) {
                                    detectTapGestures { offset ->
                                        when (turnSettings.tap(offset.x, offset.y, size.width.toFloat(),
                                            size.height.toFloat(), density, paged = true, rtl = rtl)) {
                                            ReaderKeyAction.MENU -> toggleTouchControls()
                                            ReaderKeyAction.PREVIOUS_PAGE -> tapPage(-1)
                                            ReaderKeyAction.NEXT_PAGE -> tapPage(1)
                                            else -> Unit
                                        }
                                    }
                                },
                            ) {
                                Row(Modifier.fillMaxSize()) {
                                    val range = spreads[screen]
                                    val order = if (rtl) range.reversed() else range
                                    for (i in order) key(i) {
                                        if (i !in visible) {
                                            Spacer(Modifier.weight(1f).fillMaxHeight())
                                        } else RetryableMangaPage(
                                            model = displayPage(d.source, d.comicId, ch.id, p, i),
                                            imageLoader = loader,
                                            contentDescription = p.pageDescription(i),
                                            contentScale = ContentScale.Fit,
                                            modifier = Modifier.weight(1f).fillMaxHeight().background(WnColors.bg),
                                            success = { state ->
                                                guide.Track(i, state.result)
                                                MarkMangaPageSettled(i, settled, ::pageShown)
                                                if (canSuggestStrip) strip.TrackPage(p.originalPage(i + 1), state.result.drawable)
                                                val matte = rememberMangaMatte(background, state.result.drawable)
                                                SubcomposeAsyncImageContent(Modifier.fillMaxSize().background(matte)
                                                    .mangaLensPage(lensPages, state.result, fit = true),
                                                    painter = pigmentPagePainter(state, imageControls.pigment), colorFilter = imageControls.filter)
                                            },
                                            loading = {
                                                Box(Modifier.fillMaxSize(), Alignment.Center) {
                                                    CircularProgressIndicator(strokeWidth = 2.dp)
                                                }
                                            },
                                            failureModifier = Modifier.fillMaxSize(),
                                            index = i,
                                            attempt = retryTick["${ch.id}:${p.originalPage(i + 1)}"] ?: 0,
                                            cooldowns = pageCooldowns,
                                            onLocalRepair = reportLocalRepair,
                                            onRetry = { attempt, model -> retryPage(i, attempt, model) },
                                            markFailed = { MarkMangaPageSettled(i, settled) },
                                        )
                                    }
                                }
                            }   // 点按翻页 Box 结束
                        }
                    } else {
                    val pageRatios = remember { mutableMapOf<Int, Float>() }
                    val scrollColors = remember { mutableStateMapOf<Int, Color>() }
                    LazyColumn(
                        state = listState,
                        modifier = Modifier.fillMaxSize().drawBehind {
                            drawRect(if (background == MangaPageBackground.Adaptive)
                                scrollColors[listState.firstVisibleItemIndex] ?: WnColors.bg else fixedMatte)
                        }.testTag("manga_pages")
                            .pointerInput(ch.id, turnSettings) {
                                detectContinuousReaderTaps(onTap = { offset ->
                                    when (turnSettings.tap(offset.x, offset.y, size.width.toFloat(),
                                        size.height.toFloat(), density, paged = false, rtl = false)) {
                                        ReaderKeyAction.MENU -> toggleTouchControls()
                                        ReaderKeyAction.PREVIOUS_PAGE -> tapPage(-1)
                                        ReaderKeyAction.NEXT_PAGE -> tapPage(1)
                                        else -> Unit
                                    }
                                }, onDoubleTap = {
                                    if (zoom > 1f) {
                                        zoom = 1f
                                        panOffset = Offset.Zero
                                    } else zoom = 2f
                                })
                            },
                        contentPadding = PaddingValues(bottom = 12.dp),
                    ) {
                        items(p.count) { i ->
                            val knownRatio = pageRatios[i]
                            // Reserve a viewport for an unmeasured last page. Otherwise a seek
                            // to the end can backfill the preceding placeholder, anchor on it,
                            // and push the requested page offscreen when that image decodes.
                            val placeholder = if (i == p.count - 1 && knownRatio == null)
                                Modifier.fillMaxWidth().fillParentMaxHeight()
                            else Modifier.fillMaxWidth().aspectRatio(knownRatio ?: 0.7f)
                            if (i !in visible) {
                                Spacer(placeholder)
                            } else RetryableMangaPage(
                                model = displayPage(d.source, d.comicId, ch.id, p, i),
                                imageLoader = loader,
                                contentDescription = p.pageDescription(i),
                                contentScale = ContentScale.FillWidth,
                                // 不强制宽高比：页面按**图片原始比例**排版。
                                // 以前写死 aspectRatio(0.7f)，长图会被裁掉一截（实测比例断言已覆盖）。
                                modifier = Modifier.fillMaxWidth().background(WnColors.bg),
                                success = { state ->
                                    guide.Track(i, state.result)
                                    MarkMangaPageSettled(i, settled, ::pageShown)
                                    val matte = rememberMangaMatte(background, state.result.drawable)
                                    if (background == MangaPageBackground.Adaptive) DisposableEffect(i, matte) {
                                        scrollColors[i] = matte
                                        onDispose { scrollColors.remove(i) }
                                    }
                                    SubcomposeAsyncImageContent(Modifier.fillMaxWidth().onSizeChanged { size ->
                                        if (size.width > 0 && size.height > 0) pageRatios[i] = size.width.toFloat() / size.height
                                    }.background(matte).mangaLensPage(lensPages, state.result, fit = false),
                                        painter = pigmentPagePainter(state, imageControls.pigment), colorFilter = imageControls.filter)
                                },
                                loading = {
                                    Box(placeholder, Alignment.Center) {
                                        CircularProgressIndicator(strokeWidth = 2.dp)
                                    }
                                },
                                failureModifier = Modifier.fillMaxWidth().padding(8.dp),
                                index = i,
                                attempt = retryTick["${ch.id}:${p.originalPage(i + 1)}"] ?: 0,
                                cooldowns = pageCooldowns,
                                onLocalRepair = reportLocalRepair,
                                onRetry = { attempt, model -> retryPage(i, attempt, model) },
                                markFailed = { MarkMangaPageSettled(i, settled) },
                            )
                        }
                        item {
                            Spacer(Modifier.height(16.dp))
                            Row(Modifier.fillMaxWidth().background(bg), horizontalArrangement = Arrangement.Center) {
                                OutlinedButton(
                                    onClick = { stepChapter(1) },
                                    enabled = chapterIndex + 1 < d.readingChapters.size,
                                ) { Text("下一话") }
                                OutlinedButton(onClick = ::openNextUnread, enabled = unreadEnabled,
                                    modifier = Modifier.testTag("manga_tail_next_unread")) { Text(unreadLabel) }
                            }
                            Spacer(Modifier.height(24.dp))
                        }
                    }
                    }   // 横向翻页分支 else 结束：LazyColumn（纵向连续）
                    }   // 缩放层与放大镜视口
                    val shapeChapter = remember(p, ch.id, localCatalog) {
                        "$localCatalog:${p.count}:${p.originalPage(1)}:${p.originalPage(p.count)}:${ch.id}"
                    }
                    val confirmedAtAnchor = stripPrefs.automatic && stripPrefs.confirmedChapter == shapeChapter &&
                        strip.isTallBody(p.originalPage(pageNo))
                    if (guide.slot < 0 && canSuggestStrip && (strip.reason.isNotEmpty() || confirmedAtAnchor) && !pagerState.isScrollInProgress &&
                        pageNo - 1 in spreads[pagerState.currentPage] &&
                        spreads[pagerState.currentPage].all { strip.isDisplayed(p.originalPage(it + 1)) } &&
                        !showToc && !showPageMarks &&
                        !handsFree.running && !progressSliderDragging && readerSeekPage == 0 && zoom == 1f) {
                        fun chooseStrip(scroll: Boolean) {
                            if (loading || leaving || renderedRequest != openRequest) return
                            if (!privateReading && scroll && stripPrefs.automatic && strip.geometryConfirmed && !strip.tagged) {
                                stripPrefs.rememberGeometry(shapeChapter)
                            }
                            stripChoice = scroll
                        }
                        if (stripPrefs.automatic) {
                            if (!stripSettingsOpen) LaunchedEffect(renderedRequest, pageNo) { chooseStrip(true) }
                        } else MangaStripHint(strip.reason, Modifier.align(Alignment.BottomCenter), ::chooseStrip)
                    }
                }
            }

            if (stripSettingsOpen) {
                MangaStripSettings(stripPrefs, onBookChoice = {
                    val release = stripPrefs.fixedPaged != null
                    stripPrefs.fixLayout(if (release) null else paged)
                    stripChoice = if (release) null else false
                }, close = { stripSettingsOpen = false })
            }

            // 续读定位说明（0.64.0）：服务端按章节身份定位失败/近似时会给出说明，
            // 必须显示出来——否则用户只会看到"怎么又从头开始了"，无从判断。
            if (saveNote.isNotBlank() && !loading) {
                Surface(
                    color = WnColors.surface,
                    border = BorderStroke(1.dp, WnColors.accent),
                    modifier = Modifier.fillMaxWidth().align(Alignment.TopCenter)
                        .testTag("manga_resume_note_banner"),
                ) {
                    Text(
                        saveNote,
                        color = WnColors.ink,
                        style = MaterialTheme.typography.labelSmall,
                        modifier = Modifier.padding(horizontal = WnSpace.md, vertical = 6.dp),
                    )
                }
            }
            // Keep ordinary local reads offline. Only the confirmation starts an upstream transfer.
            val localRefetch = localCatalog && source == "jm"
            if (confirmRefetch.isNotEmpty() && confirmRefetch == loadedChapterId) {
                AlertDialog(
                    onDismissRequest = { confirmRefetch = "" },
                    title = { Text("联网重新获取本章？") },
                    text = { Text("将从原站下载本章所有图片。全部校验通过后替换本地图片，获取中断时可重试。") },
                    dismissButton = { TextButton({ confirmRefetch = "" }) { Text("取消") } },
                    confirmButton = { TextButton(onClick = {
                        val id = confirmRefetch
                        confirmRefetch = ""
                        rebuilding = true
                        refetchError = ""
                        handsFree.stop()
                        scope.launch {
                            try {
                                val result = gateway.httpPost(ep.port,
                                    mangaPath(source, comicId, "/chapter/${Uri.encode(id)}/refetch"),
                                    JSONObject().put("confirmed", true).toString())
                                val body = runCatching { JSONObject(result.body) }.getOrNull()
                                val job = body?.optString("job").orEmpty()
                                if (result.ok && job.isNotBlank()) {
                                    refetchChapter = id
                                    refetchJob = job
                                } else if (loadedChapterId == id) {
                                    refetchError = body?.optString("error").orEmpty().ifBlank { "未能开始联网获取，请重试" }
                                }
                            } finally { rebuilding = false }
                        }
                    }, modifier = Modifier.testTag("chapter_refetch_confirm")) { Text("联网获取") } },
                )
            }
            LaunchedEffect(refetchJob) {
                if (refetchJob.isEmpty()) return@LaunchedEffect
                val id = refetchChapter
                while (true) {
                    val result = gateway.httpText(ep.port, mangaPath(source, comicId,
                        "/chapter/${Uri.encode(id)}/refetch?job=${Uri.encode(refetchJob)}"))
                    val body = runCatching { JSONObject(result.body) }.getOrNull()
                    val state = body?.optString("state")
                    if (result.ok && state == "running") {
                        delay(750)
                        continue
                    }
                    if (result.ok && state == "ready") {
                        cache.remove(id)
                        MangaReadCache.invalidateChapterUrls(source, detail?.comicId ?: comicId, id)
                        if (loadedChapterId == id && !leaving && detail?.readingChapters?.getOrNull(chapterIndex)?.id == id) {
                            loadChapter(chapterIndex)
                        }
                    } else if (loadedChapterId == id) {
                        refetchError = body?.optString("error").orEmpty().ifBlank { "获取状态暂不可用，请重试" }
                    }
                    refetchJob = ""
                    break
                }
            }
            // 旧版图片缓存提示条：说明原因 + 一键"重新获取本章"（只重建本章图片缓存）
            if (staleReason.isNotBlank() && !loading) {
                Surface(
                    color = WnColors.surface,
                    border = BorderStroke(1.dp, WnColors.accent),
                    modifier = Modifier.fillMaxWidth().align(Alignment.TopCenter)
                        .testTag("stale_cache_banner"),
                ) {
                    Row(
                        Modifier.fillMaxWidth().padding(horizontal = WnSpace.md, vertical = WnSpace.sm),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            refetchError.ifBlank { staleReason },
                            color = WnColors.ink,
                            style = MaterialTheme.typography.labelSmall,
                            modifier = Modifier.weight(1f),
                        )
                        TextButton(
                            enabled = !rebuilding && refetchJob.isEmpty(),
                            modifier = Modifier.testTag("stale_cache_rebuild"),
                            onClick = {
                                if (localRefetch) {
                                    confirmRefetch = loadedChapterId
                                    return@TextButton
                                }
                                scope.launch {
                                    handsFree.stop()
                                    rebuilding = true
                                    val request = openRequest
                                    val cur = d?.readingChapters?.getOrNull(chapterIndex)?.id.orEmpty()
                                    val r = gateway.httpPost(
                                        ep.port,
                                        mangaPath(d!!.source, d.comicId,
                                            "/rebuild-images?chapter=${Uri.encode(cur)}"),
                                    )
                                    rebuilding = false
                                    if (request != openRequest) return@launch
                                    if (!r.ok) {
                                        error = "重新获取失败：HTTP ${r.code} " + r.body.take(120)
                                    } else {
                                        cache.remove(cur)
                                        MangaReadCache.invalidateChapterUrls(d.source, d.comicId, cur)
                                        loadChapter(chapterIndex)
                                    }
                                }
                            },
                        ) { Text(if (rebuilding || refetchJob.isNotEmpty()) "获取中…" else "重新获取") }
                    }
                }
            }

            if (handsFree.running) {
                Surface(modifier = Modifier.align(Alignment.TopEnd), shape = MaterialTheme.shapes.small) {
                    TextButton(onClick = { handsFree.stop() }) { Text("停止免手持") }
                }
            } else if (handsFree.atEnd) {
                Surface(modifier = Modifier.align(Alignment.TopEnd), shape = MaterialTheme.shapes.small) {
                    val partial = p != null && p.expectedCount > p.count
                    Text(if (partial) "已到本地可读末页" else "已到本章末尾",
                        modifier = Modifier.padding(WnSpace.sm))
                }
                LaunchedEffect(handsFree) { delay(2000); handsFree.stop() }
            }

            if (showTimeline && d != null && p != null && !loading) {
                val id = loadedChapterId
                ReadingTimelineDialog(id, p.originalPage(pageNo), load = {
                    engineMangaTimeline(gateway, ep.port, source, comicId, d.readingChapters, id, p)
                }, close = { showTimeline = false }) { stop ->
                    val idx = d.readingChapters.indices.singleOrNull { d.readingChapters[it].id == stop.chapter.id }
                    checkNotNull(idx) { "章节已变化，请重新打开时间线。" }
                    val original = stop.mark?.unit ?: 1
                    if (stop.chapter.id == id) {
                        val slot = checkNotNull(p.slotForPage(original)) { "原第 ${original} 页当前不可读，已保留当前位置。" }
                        userNavigated = true
                        pages = p.anchored(original)
                        liveOriginalPage = original
                        seekPage(slot)
                        showTimeline = false
                    } else if (loadChapter(idx, explicitPage = original, saveCurrent = true, verifyBeforeMoving = true)) {
                        showTimeline = false
                    }
                }
            }
            if (showPageMarks && d != null) {
                val current = d.readingChapters.getOrNull(chapterIndex)?.takeIf {
                    it.id == loadedChapterId && !loading && error == null && missingOriginal == null && p != null
                }
                val visible = remember(p, pageNo, showSpreads) {
                    if (p == null || pageNo !in 1..p.count) emptyList()
                    else if (!showSpreads) listOf(p.originalPage(pageNo))
                    else mangaSpreads(p.count, true, p.doublePages).first { pageNo - 1 in it }
                        .map { p.originalPage(it + 1) }
                }
                MangaPageMarks(gateway, ep, source, comicId, current, visible, onRead = { id, page ->
                    val target = d.readingChapters.indices.singleOrNull { d.readingChapters[it].id == id }
                    when {
                        loading -> "章节正在加载，请稍后再试"
                        target == null -> "当前目录无法唯一定位这枚书签的章节"
                        else -> {
                            awaitingBookmarkedPage = true
                            showPageMarks = false
                            userNavigated = true
                            controlsVisible = false
                            scope.launch { loadChapter(target, explicitPage = page) }
                            null
                        }
                    }
                }, onDismiss = { showPageMarks = false; showToc = true })
            }
            if (showToc && d != null) {
                Surface(Modifier.fillMaxSize().readerPanelFocus(), color = bg) {
                    Column(Modifier.fillMaxSize()) {
                        Row(Modifier.fillMaxWidth().padding(WnSpace.sm), verticalAlignment = Alignment.CenterVertically) {
                            TextButton(onClick = {
                                showToc = false
                            }, modifier = Modifier.readerInitialFocus()) { Text("关闭") }
                            Text("目录（${d.readingChapters.size} 个单元）", color = WnColors.ink,
                                 style = MaterialTheme.typography.titleMedium, modifier = Modifier.weight(1f))
                            TextButton(onClick = { showToc = false; showPageMarks = true }) { Text("页书签") }
                        }
                        HorizontalDivider(color = WnColors.line)
                        readListControls?.invoke()
                        // 重开目录时直接回到当前阅读单元附近，长目录无需反复从卷首找进度。
                        // 每个章节占一个 LazyColumn item（卷标题包含在对应章节 item 内），
                        // 所以章节索引可直接作为初始列表位置。
                        val tocListState = rememberLazyListState(
                            initialFirstVisibleItemIndex = chapterIndex.coerceIn(
                                0, d.readingChapters.lastIndex.coerceAtLeast(0)),
                        )
                        LaunchedEffect(chapterIndex, d.readingChapters.size) {
                            if (d.readingChapters.isNotEmpty()) {
                                tocListState.scrollToItem(
                                    chapterIndex.coerceIn(0, d.readingChapters.lastIndex),
                                )
                            }
                        }
                        BoxWithConstraints(Modifier.weight(1f).fillMaxWidth()) {
                            LazyColumn(
                                Modifier.fillMaxSize().testTag("manga_toc"),
                                state = tocListState,
                            ) {
                                itemsIndexed(d.readingChapters) { i, c ->
                                    if (c.group.isNotBlank() &&
                                        (i == 0 || d.readingChapters[i - 1].group != c.group)) {
                                        Text(c.group, color = WnColors.ink,
                                             style = MaterialTheme.typography.titleSmall,
                                             fontWeight = FontWeight.Bold,
                                             modifier = Modifier.padding(start = WnSpace.lg, top = WnSpace.md))
                                    }
                                    Row(
                                        Modifier.fillMaxWidth().clickable {
                                            showToc = false
                                            controlsVisible = false
                                            userNavigated = true
                                            scope.launch { loadChapter(i, explicitPage = 1, saveCurrent = true) }
                                        }.padding(horizontal = WnSpace.lg, vertical = WnSpace.md)
                                            .then(if (i == chapterIndex)
                                                Modifier.testTag("manga_toc_current_chapter") else Modifier),
                                        verticalAlignment = Alignment.CenterVertically,
                                    ) {
                                        Text(
                                            c.catalogLabel,
                                            color = if (i == chapterIndex) MaterialTheme.colorScheme.primary else WnColors.ink,
                                            style = MaterialTheme.typography.bodyMedium,
                                            maxLines = if (c.releaseLabel.isEmpty()) 1 else 3, overflow = TextOverflow.Ellipsis,
                                            modifier = Modifier.weight(1f),
                                        )
                                        if (d.downloaded.contains(c.id)) {
                                            Text("已下载", color = WnColors.inkDim,
                                                 style = MaterialTheme.typography.labelSmall)
                                        }
                                    }
                                    HorizontalDivider(color = WnColors.line)
                                }
                                // Give even the final chapter enough scroll room to align near
                                // the top, instead of being clamped to the viewport bottom.
                                item(key = "manga_toc_tail_space") {
                                    Spacer(Modifier.height(maxHeight))
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    if (reserveOpen) MangaReserveDialog(gateway, ep.port, source, comicId, reserveNotice) {
        reserveOpen = false
        reserveNotice = ""
    }
    if (controlsVisible && toolsOpen) {
        MangaToolbarDialog(handPrefs, dismiss = { toolsOpen = false }, onTurnSettings = { turnDialog = true }) {
            chapterControls()
            readingTools()
        }
    }
    if (turnDialog) MangaTurnDialog(turnPrefs) { turnDialog = false }
}
