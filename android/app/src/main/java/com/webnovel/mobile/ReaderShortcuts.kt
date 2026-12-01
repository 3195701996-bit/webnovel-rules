package com.webnovel.mobile

import android.content.Context
import android.content.Intent
import android.content.pm.ShortcutInfo
import android.content.pm.ShortcutManager
import android.graphics.drawable.Icon
import android.os.Build
import android.util.Log
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File

internal const val VAULT_OPEN = "com.webnovel.mobile.shortcut.EXCERPT_VAULT"
private const val RECENT = "com.webnovel.mobile.shortcut.RECENT"
private const val SEARCH = "com.webnovel.mobile.shortcut.NOVEL_SEARCH"

// Each delivery gets its own identity, including two consecutive taps on the same shortcut.
internal class ReaderShortcutRequest private constructor(val action: String, val anchor: String? = null) {
    companion object {
        fun fromIntent(intent: Intent): ReaderShortcutRequest? {
            if (intent.action == Intent.ACTION_VIEW) return from(VAULT_OPEN, intent.dataString)
            if (intent.action == RecentReadingWidget.OPEN &&
                intent.component != RecentReadingWidget.entryComponent(intent.component?.packageName.orEmpty())) return null
            if (intent.action == ChapterNotices.OPEN) {
                if (intent.component != ChapterNotices.component(intent.component?.packageName.orEmpty())) return null
                return from(intent.action, intent.getStringExtra(ChapterNotices.ANCHOR))
            }
            return from(intent.action, intent.getStringExtra(RecentReadingWidget.ANCHOR))
        }

        fun from(action: String?, anchor: String? = null) = when (action) {
            ChapterNotices.OPEN, RecentReadingWidget.OPEN -> ReaderShortcutRequest(action, anchor)
            VAULT_OPEN -> anchor?.let { raw ->
                val uri = android.net.Uri.parse(raw)
                val valid = uri.scheme == "webnovel" && uri.authority == "annotation" &&
                    uri.query == null && uri.fragment == null && uri.pathSegments.size == 2 &&
                    uri.pathSegments.all { it.isNotBlank() && it != "." && !it.contains("..") &&
                        it.none { c -> c == '/' || c == '\\' || c.isISOControl() } }
                if (valid) ReaderShortcutRequest(VAULT_OPEN, raw) else null
            }
            RECENT -> ReaderShortcutRequest(RECENT)
            SEARCH -> ReaderShortcutRequest(SEARCH)
            else -> null
        }
    }
}

internal suspend fun publishReaderShortcuts(context: Context) {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N_MR1) return
    withContext(Dispatchers.IO) {
        val manager = context.getSystemService(ShortcutManager::class.java) ?: return@withContext
        fun shortcut(id: String, action: String, label: Int, icon: Int, rank: Int) =
            ShortcutInfo.Builder(context, id)
                .setShortLabel(context.getText(label))
                .setRank(rank)
                .setIcon(Icon.createWithResource(context, icon))
                .setIntent(Intent(context, MainActivity::class.java).setAction(action)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP))
                .build()
        try {
            val entries = listOf(
                shortcut("recent_reading", RECENT, R.string.shortcut_recent, R.drawable.shortcut_book, 0),
                shortcut("novel_search", SEARCH, R.string.shortcut_search, R.drawable.shortcut_search, 1),
            )
            val published = manager.dynamicShortcuts.associateBy { it.id }
            val changed = entries.filter { entry ->
                val old = published[entry.id]
                old == null || old.shortLabel.toString() != entry.shortLabel.toString() ||
                    old.intent?.filterEquals(entry.intent) != true
            }
            if (changed.isNotEmpty()) manager.addDynamicShortcuts(changed)
        } catch (e: IllegalStateException) {
            // Credential storage can be locked; the next ordinary launch publishes again.
            Log.w("ReaderShortcuts", "快捷方式暂不可用", e)
        }
    }
}

internal sealed interface ShortcutResult {
    data class Open(val dest: Dest) : ShortcutResult
    data class Unavailable(val message: String, val catalog: Dest? = null) : ShortcutResult
}

@Composable
internal fun ReaderShortcutEntry(gateway: EngineGateway, ep: EngineEndpoint?, request: ReaderShortcutRequest,
                                 onFinish: (Dest?) -> Unit) {
    val root = OfflineStore.runtimeDir(LocalContext.current)
    val finish by rememberUpdatedState(onFinish)
    var fallback by remember(request, ep) { mutableStateOf<ShortcutResult.Unavailable?>(null) }
    BackHandler { finish(null) }
    LaunchedEffect(request, ep) {
        if (request.action == RecentReadingWidget.OPEN && request.anchor == null) {
            finish(null)
            return@LaunchedEffect
        }
        val result = when {
            request.action == VAULT_OPEN && ep != null -> {
                val path = android.net.Uri.parse(request.anchor).pathSegments
                try {
                    val note = AnnotationApi(gateway, ep.port, path[0]).topicMark(path[1])
                    ShortcutResult.Open(Dest.TopicOriginal(path[0], note.id, note.revision))
                } catch (e: kotlinx.coroutines.CancellationException) { throw e }
                catch (_: Exception) { ShortcutResult.Unavailable("原书或摘录暂不可用，请核对书库后重试。") }
            }
            request.action == ChapterNotices.OPEN -> chapterNoticeDestination(root, request.anchor, ep != null)
            request.action == RecentReadingWidget.OPEN -> openWidgetReading(root, request.anchor, ep?.let {
                { path -> gateway.httpText(it.port, path) }
            })
            ep == null && request.action == RECENT -> resolveRecentShortcut(root)
            ep == null -> ShortcutResult.Unavailable("本机引擎未就绪，可返回书架阅读已下载的内容。")
            request.action == SEARCH -> ShortcutResult.Open(Dest.NovelSearch)
            else -> resolveRecentShortcut(root) { gateway.httpText(ep.port, it) }
        }
        when (result) {
            is ShortcutResult.Open -> finish(result.dest)
            is ShortcutResult.Unavailable -> fallback = result
        }
    }
    Column(Modifier.fillMaxSize().padding(24.dp), verticalArrangement = Arrangement.Center) {
        val notice = fallback
        if (notice == null) {
            CircularProgressIndicator()
            Text("正在打开快捷方式…")
        } else {
            Text(notice.message)
            notice.catalog?.let { catalog ->
                Button(onClick = { finish(catalog) }) { Text("从目录选择章节") }
            }
            TextButton(onClick = { finish(null) }) { Text("返回书架") }
        }
    }
}

private val missingWork = ShortcutResult.Unavailable("最近阅读的作品已移除或暂时无法打开。")

internal suspend fun recentNovel(root: File, key: String, original: JSONObject,
                                 get: suspend (String) -> HttpText): ShortcutResult {
    val catalog = OfflineStore.novelCatalogFrom(root, key)
    if (catalog.total == 0) return missingWork
    val select = ShortcutResult.Unavailable("原章节已变化或本地正文不可用，请从目录选择。", Dest.Detail(key))
    val originalUrl = (original.opt("chapter_url") as? String).orEmpty()
    if (originalUrl.isBlank() && (original.opt("name") as? String).isNullOrBlank()) return select
    val response = get(bookPath(key, "/progress"))
    val record = if (response.ok) EngineData.readProgress(response.body) else null
    if (record == null || record.note.isNotBlank()) return select
    val row = catalog.downloaded[record.idx] ?: return select
    if (row.url != record.url || (originalUrl.isNotBlank() && originalUrl != row.url)) return select
    val pct = record.pct.coerceIn(0, 100)
    // A uniquely owned legacy .cache has no URL to recheck in the engine reader.
    if (row.url.isBlank()) return if (row.title.isBlank()) select
        else ShortcutResult.Open(Dest.OfflineNovel(key, row.index, row, pct))
    return ShortcutResult.Open(Dest.Novel(key, row.index, pct, row.url))
}

internal suspend fun recentManga(source: String, comic: String, cursor: MangaShortcutPosition,
                                 get: suspend (String) -> HttpText): ShortcutResult {
    suspend fun detail(local: Boolean): MangaDetail? {
        val response = get(mangaPath(source, comic, if (local) "?catalog=local" else ""))
        if (!response.ok) return null
        return EngineData.mangaDetail(response.body)?.takeIf {
            OfflineStore.matchesMangaHistoryKey("$source:$comic", it.source, it.comicId)
        }
    }
    val local = detail(true) ?: return missingWork
    fun select(catalog: MangaDetail) = ShortcutResult.Unavailable(
        "无法唯一确认上次阅读的章节，请从目录选择。", Dest.MangaDetail(source, catalog.comicId, catalog.localOnly))
    fun exact(catalog: MangaDetail, id: String): Int? =
        catalog.readingChapters.indices.singleOrNull { catalog.readingChapters[it].id == id && id.isNotBlank() }
    fun open(catalog: MangaDetail, index: Int, localOnly: Boolean): ShortcutResult {
        val row = catalog.readingChapters[index]
        MangaReadCache.putDetail(source, catalog.comicId, catalog, localOnly)
        return ShortcutResult.Open(Dest.Manga(source, catalog.comicId, index, cursor.page,
            startChapterId = row.id, startLabel = row.label, localCatalog = localOnly, requireChapterId = true))
    }
    fun localChapter(id: String): ShortcutResult? =
        exact(local, id)?.takeIf { id in local.downloaded || id in local.partialDownloaded }
            ?.let { open(local, it, true) }
    localChapter(cursor.id)?.let { return it }
    if (cursor.id.isBlank() && cursor.label.isBlank()) {
        return if (local.readingChapters.isEmpty()) ShortcutResult.Unavailable(
            "旧记录只有章节序号，请返回书架重新选择作品。") else select(local)
    }

    val full = detail(false)
    if (full == null || full.readingChapters.isEmpty()) {
        return if (local.readingChapters.isEmpty()) missingWork else select(local)
    }
    // A unique name in a downloaded subset can still collide in the complete catalog.
    if (cursor.id.isBlank() && full.localOnly) return select(full)
    val index = if (cursor.id.isNotBlank()) exact(full, cursor.id)
        else MangaResumeResolver.resolve(full.readingChapters, "", cursor.label, -1).takeIf { it >= 0 }
    if (index == null) return select(full)
    val id = full.readingChapters[index].id
    if (exact(full, id) == null) return select(full)
    return localChapter(id) ?: open(full, index, full.localOnly)
}
