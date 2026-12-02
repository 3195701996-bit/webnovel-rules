package com.webnovel.mobile

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.util.UUID

internal data class ChapterNotice(
    val id: String, val cursor: String, val source: String, val comic: String, val chapter: String, val title: String, val label: String, val hasCover: Boolean,
) {
    companion object {
        fun read(row: JSONObject): ChapterNotice {
            fun field(name: String) = (row.get(name) as String).also { require(it.isNotBlank()) }
            return ChapterNotice(field("event_id"),field("cursor"),field("source"),field("comic_id"),field("chapter_id"),
                field("title"),field("label"),row.optString("cover").isNotBlank()).also {
                require(validReadingSegment(it.source) && validReadingSegment(it.comic))
            }
        }
    }

    fun notification(c: Context, cover: Bitmap?): Notification {
        val anchor = JSONObject().put("source",source).put("comic",comic).put("chapter",chapter).toString()
        val intent = Intent(ChapterNotices.OPEN).setComponent(ChapterNotices.component(c.packageName))
            .setData(Uri.Builder().scheme("reader-update").authority("event").appendPath(id).build())
            .putExtra(ChapterNotices.ANCHOR,anchor)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        val open = PendingIntent.getActivity(c,0,intent,PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        @Suppress("DEPRECATION")
        val builder = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(c, ChapterNotices.CHANNEL) else Notification.Builder(c)
        builder.setContentTitle(title).setContentText("新章 · $label")
            .setSmallIcon(R.drawable.ic_chapter_notice).setContentIntent(open)
            .setAutoCancel(true).setOnlyAlertOnce(true).setVisibility(Notification.VISIBILITY_PRIVATE)
        if (cover != null) builder.setLargeIcon(cover)
        return builder.build()
    }
}

internal fun chapterNoticeDestination(root: File, anchor: String?, online: Boolean): ShortcutResult {
    val invalid = ShortcutResult.Unavailable("无法确认通知中的原章节，请返回书架。")
    val row = runCatching { JSONObject(anchor.orEmpty()) }.getOrNull() ?: return invalid
    val source = row.optString("source")
    val comic = row.optString("comic")
    val chapter = row.optString("chapter")
    if (!validReadingSegment(source) || !validReadingSegment(comic) || chapter.isBlank()) return invalid
    if (online) return ShortcutResult.Open(Dest.Manga(source, comic, 0, 1, startChapterId = chapter, requireChapterId = true))
    return when (val result = offlineManga(root,source,comic,MangaShortcutPosition(chapter,"",1))) {
        is ShortcutResult.Open -> result
        else -> ShortcutResult.Unavailable("原章节没有可读的本地页图，请在引擎可用时重试。",Dest.MangaDetail(source,comic,true))
    }
}

internal object ChapterNotices {
    const val CHANNEL = "favorite_chapter_updates"
    const val ANCHOR = "favorite_chapter_anchor"
    const val OPEN = "com.webnovel.mobile.notice.CHAPTER"
    private const val NOTICE = 20
    private const val PREFIX = "favorite-chapter:"
    const val FEED = "/api/manga/favorites/notifications"
    private val changes = MutableStateFlow(0L)
    val updates: kotlinx.coroutines.flow.StateFlow<Long> get() = changes
    fun refresh() = changes.update { it + 1 }
    private fun prefs(c: Context) = c.getSharedPreferences("chapter_notices",Context.MODE_PRIVATE)
    fun component(pkg: String) = ComponentName(pkg,"com.webnovel.mobile.ChapterNoticeOpen")
    fun systemBlocked(c: Context) = prefs(c).getBoolean("system_blocked",false)
    fun enabled(c: Context) = prefs(c).contains("subscription")
    fun allowed(c: Context): Boolean {
        val manager = c.getSystemService(NotificationManager::class.java)
        return manager.areNotificationsEnabled() && (Build.VERSION.SDK_INT < 33 ||
            ContextCompat.checkSelfPermission(c,Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) &&
            (Build.VERSION.SDK_INT < 26 || manager.getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE)
    }
    fun channel(c: Context) {
        if (Build.VERSION.SDK_INT >= 26) c.getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CHANNEL,"收藏作品新章",NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "已收藏漫画确认新增章节时通知"
            })
    }
    @Synchronized fun enable(c: Context,cursor: String) {
        check(allowed(c)) { "请先允许作品更新通知。" }
        check(prefs(c).edit().putString("subscription",UUID.randomUUID().toString())
            .putString("cursor",cursor).remove("system_blocked").commit())
        refresh()
    }
    @Synchronized fun disable(c: Context, systemBlocked: Boolean = false) {
        check(prefs(c).edit().clear().putBoolean("system_blocked",systemBlocked).commit())
        withdrawVisible(c)
        refresh()
    }
    @Synchronized fun withdrawVisible(c: Context) {
        val manager = c.getSystemService(NotificationManager::class.java)
        manager.activeNotifications.filter { it.id == NOTICE && it.tag?.startsWith(PREFIX) == true }.forEach {
            manager.cancel(it.tag,it.id)
        }
    }
    data class Position(val subscription: String,val cursor: String)
    @Synchronized fun position(c: Context): Position? {
        if (BorrowShelf.isActive(c)) return null
        val state = prefs(c)
        return Position(state.getString("subscription",null) ?: return null,state.getString("cursor",null) ?: return null)
    }
    @Synchronized fun deliver(c: Context,from: Position,event: ChapterNotice,notice: Notification): Boolean {
        if (position(c) != from || !allowed(c)) return false
        c.getSystemService(NotificationManager::class.java).notify(PREFIX + event.id,NOTICE,notice)
        advance(c,from,event.cursor)
        return true
    }
    @Synchronized fun advance(c: Context,from: Position,next: String) {
        if (position(c) == from) check(prefs(c).edit().putString("cursor",next).commit())
    }
    @Synchronized fun suspendIfBlocked(c: Context,from: Position) {
        if (position(c) == from && !allowed(c)) disable(c,systemBlocked = true)
    }
}

private fun noticeCover(context: Context,event: ChapterNotice): Bitmap? {
    if (!event.hasCover) return null
    val bytes = mangaCover(OfflineStore.runtimeDir(context),DetailCover.Manga(event.source,event.comic)) ?: return null
    val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(bytes,0,bytes.size,options)
    if (options.outWidth <= 0 || options.outHeight <= 0) return null
    while (maxOf(options.outWidth,options.outHeight) / options.inSampleSize.coerceAtLeast(1) > 192) {
        options.inSampleSize = options.inSampleSize.coerceAtLeast(1) * 2
    }
    options.inJustDecodeBounds = false
    return BitmapFactory.decodeByteArray(bytes,0,bytes.size,options)
}

private class ExpiredNoticeCursor : IOException()

internal suspend fun noticePage(api: MangaSearchGateway,port: Int,after: String? = null): JSONObject {
    val path = if (after == null) ChapterNotices.FEED else "${ChapterNotices.FEED}?after=${Uri.encode(after)}&limit=20"
    val r = api.httpText(port,path)
    if (r.code == 409 && after != null) throw ExpiredNoticeCursor()
    if (!r.ok) throw IOException("读取作品更新失败（HTTP ${r.code}）。")
    return JSONObject(r.body).also { check(it.getBoolean("ok")); it.getJSONArray("items"); it.getString("cursor"); it.getBoolean("has_more") }
}

/** Observe the local journal only for the lifetime of the existing embedded service. */
internal class ChapterNoticeMonitor(private val context: Context,private val ep: EngineEndpoint) {
    private val api = EngineGateway.requestClient(context,ep)
    private val job: Job = CoroutineScope(Dispatchers.IO).launch {
        ChapterNotices.updates.collectLatest {
            while (currentCoroutineContext().isActive) {
                val from = ChapterNotices.position(context) ?: break
                if (!ChapterNotices.allowed(context)) {
                    ChapterNotices.suspendIfBlocked(context,from)
                    break
                }
                try {
                    val page = try {
                        noticePage(api,ep.port,from.cursor)
                    } catch (_: ExpiredNoticeCursor) {
                        // A restore can replace the event journal. Start at its current head.
                        noticePage(api,ep.port)
                    }
                    var position = from
                    val rows = page.getJSONArray("items")
                    for (index in 0 until rows.length()) {
                        val event = ChapterNotice.read(rows.getJSONObject(index))
                        val cover = try { noticeCover(context,event) } catch (_: Exception) { null }
                        try {
                            if (!ChapterNotices.deliver(context,position,event,event.notification(context,cover))) break
                            position = position.copy(cursor = event.cursor)
                        }
                        finally { cover?.recycle() }
                    }
                    val cursor = page.getString("cursor")
                    if (cursor != position.cursor && ChapterNotices.allowed(context)) {
                        ChapterNotices.advance(context,position,cursor)
                    }
                    if (page.getBoolean("has_more") && cursor != from.cursor) continue
                } catch (e: CancellationException) { throw e }
                catch (_: Exception) { /* Retry the same page when the local engine is available. */ }
                delay(30_000)
            }
        }
    }
    fun close() {
        job.cancel()
        api.close()
    }
}
