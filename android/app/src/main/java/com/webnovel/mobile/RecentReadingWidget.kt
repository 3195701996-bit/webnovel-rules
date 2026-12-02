package com.webnovel.mobile

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.SizeF
import android.util.TypedValue
import android.view.View
import android.util.Log
import android.widget.RemoteViews
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

internal class WidgetRefreshGate(private val schedule: (Runnable) -> Unit) {
    private val queued = AtomicBoolean()

    fun request(refresh: () -> Unit) {
        if (!queued.compareAndSet(false, true)) return
        schedule(Runnable {
            queued.set(false)
            refresh()
        })
    }
}

private data class WidgetReading(val title: String, val position: String, val anchor: String? = null)

private fun widgetReading(context: Context): WidgetReading {
    if (BorrowShelf.isActive(context)) return WidgetReading("临时借阅书架", "打开借阅书架")
    val root = OfflineStore.runtimeDir(context)
    val saved = latestReadingCursor(root)
    val offline = WidgetDiskReading.latest(root)
    val cursor = (if (offline != null && (saved == null || offline.ts > saved.ts)) offline else saved) ?: return WidgetReading("还没有阅读记录", "打开书架")
    val record = cursor.record
    val unavailable = WidgetReading("上次阅读的作品暂不可用", "打开书架")
    val title: String
    val position: String
    if (cursor.manga) {
        val source = cursor.key.substringBefore(':')
        val id = cursor.key.substringAfter(':', "")
        if (!validReadingSegment(source) || !validReadingSegment(id)) return unavailable
        val localTitle = if (cursor === offline || record.optString("title").isBlank()) {
            OfflineStore.mangaSourceAliases(source).asSequence().flatMap { alias ->
                mangaMediaRoots(root).asSequence().map { File(it, "$alias/$id/_info.json") }
            }.firstNotNullOfOrNull { WidgetBookTitle.read(it, manga = true) }
        } else null
        if (cursor === offline && localTitle == null && !OfflineStore.mangaSourceAliases(source).any {
                File(root, "manga/downloads/$it/$id").isDirectory }) return unavailable
        title = localTitle ?: record.optString("title").ifBlank { id }
        val spot = MangaShortcutPosition.from(record)
        position = listOf("第 ${spot.page} 页", spot.label.ifBlank { spot.id })
            .filter { it.isNotBlank() }.joinToString(" · ")
    } else {
        if (!validReadingSegment(cursor.key)) return unavailable
        title = WidgetBookTitle.read(File(root, "books/${cursor.key}/_state.json"), manga = false)
            ?.ifBlank { cursor.key } ?: return unavailable
        val label = record.optString("name").ifBlank { "上次阅读的章节" }
        position = "${record.optInt("pct").coerceIn(0, 100)}% · $label"
    }
    val fields = if (cursor.manga) listOf("transport_source", "chapter_id", "chapter_label", "pos")
        else listOf("chapter_url", "name", "pct")
    val anchor = JSONObject().put("disk", cursor === offline).put("manga", cursor.manga).put("key", cursor.key)
        .put("record", JSONObject(record, fields.filter(record::has).toTypedArray())).toString()
    return WidgetReading(title, position, anchor)
}

internal suspend fun openWidgetReading(root: File, anchor: String?, get: (suspend (String) -> HttpText)?): ShortcutResult =
    withContext(Dispatchers.IO) {
        val payload = anchor?.let { runCatching { JSONObject(it) }.getOrNull() }
        val key = payload?.opt("key") as? String
        val record = payload?.optJSONObject("record")
        val manga = payload?.opt("manga") as? Boolean
        if (key == null || record == null || manga == null) {
            return@withContext ShortcutResult.Unavailable("小组件的阅读位置已失效，可返回书架选择。")
        }
        resolveReadingCursor(root, DiskCursor(key, record, 0.0, manga),
            if (payload.optBoolean("disk")) null else get, frozen = true)
    }

class RecentReadingWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, appWidgetIds: IntArray) {
        val pending = goAsync()
        worker.execute {
            try {
                update(context.applicationContext, manager, appWidgetIds)
            } finally {
                pending.finish()
            }
        }
    }

    override fun onAppWidgetOptionsChanged(context: Context, manager: AppWidgetManager,
                                           appWidgetId: Int, newOptions: Bundle) {
        onUpdate(context, manager, intArrayOf(appWidgetId))
    }

    companion object {
        internal const val OPEN = "com.webnovel.mobile.widget.OPEN_READING"
        internal const val ANCHOR = "recent_reading_widget_anchor"
        private val worker = Executors.newSingleThreadScheduledExecutor()
        private val refreshGate = WidgetRefreshGate { worker.schedule(it, 250, TimeUnit.MILLISECONDS) }
        internal fun entryComponent(pkg: String) = ComponentName(pkg, "com.webnovel.mobile.RecentReadingWidgetOpen")

        private val novel = Regex("/api/books/[^/]+")
        private val comic = Regex("/api/manga/library/[^/]+/[^/]+")
        private val media = Regex("/api/manga/[^/]+/[^/]+/downloads")
        internal fun affectsReading(method: String, path: String): Boolean {
            val route = path.substringBefore('?')
            return when (method) {
                "POST" -> route == "/api/manga/history" ||
                    (route.endsWith("/progress") && novel.matches(route.removeSuffix("/progress"))) ||
                    route.endsWith("/chapters/delete") && route.startsWith("/api/manga/")
                "DELETE" -> novel.matches(route) || comic.matches(route) || media.matches(route)
                else -> false
            }
        }

        internal fun refresh(context: Context) {
            val app = context.applicationContext
            // At most one pending refresh in addition to the running one. Every pass reads
            // the latest committed position; hundreds of scroll writes need no event backlog.
            refreshGate.request {
                val manager = AppWidgetManager.getInstance(app)
                val ids = manager.getAppWidgetIds(ComponentName(app, RecentReadingWidget::class.java))
                if (ids.isNotEmpty()) update(app, manager, ids)
            }
        }

        internal fun concealForBorrow(context: Context) {
            val manager = AppWidgetManager.getInstance(context)
            val ids = manager.getAppWidgetIds(ComponentName(context, RecentReadingWidget::class.java))
            if (ids.isNotEmpty()) update(context, manager, ids)
        }

        @Synchronized private fun update(context: Context, manager: AppWidgetManager, ids: IntArray) {
            val reading = try {
                widgetReading(context)
            } catch (e: Exception) {
                Log.w("RecentReadingWidget", "无法读取桌面续读记录", e)
                WidgetReading("本地阅读记录无法读取", "打开书架")
            }
            // PendingIntent identity includes the published cursor: an old host view can still
            // open its own edition and page after newer progress is written or another host updates.
            val token = MessageDigest.getInstance("SHA-256").digest(reading.anchor.orEmpty().toByteArray())
                .joinToString("") { "%02x".format(it) }
            val intent = Intent(OPEN).setComponent(entryComponent(context.packageName))
                .setData(Uri.fromParts("recent-reading", token, null))
                .putExtra(ANCHOR, reading.anchor)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            val click = PendingIntent.getActivity(context, 0, intent, PendingIntent.FLAG_IMMUTABLE)
            fun card(tall: Boolean): RemoteViews = RemoteViews(context.packageName, R.layout.recent_reading_widget).apply {
                setTextViewText(R.id.recent_widget_title, reading.title)
                setTextViewText(R.id.recent_widget_position, reading.position)
                setViewVisibility(R.id.recent_widget_heading, if (tall) View.VISIBLE else View.GONE)
                setInt(R.id.recent_widget_title, "setMaxLines", if (tall) 2 else 1)
                setOnClickPendingIntent(R.id.recent_widget_card, click)
            }

            val metrics = context.resources.displayMetrics
            fun spInDp(sp: Float) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, sp, metrics) / metrics.density
            // A single launcher row can be about 105 dp tall. Show the extra heading
            // after expansion, with enough room for two title lines at the current font size.
            val tallHeight = maxOf(120f, 6f + 1.25f * (spInDp(12f) + 2 * spInDp(16f) + spInDp(14f)))
            for (id in ids) {
                try {
                    val options = manager.getAppWidgetOptions(id)
                    // The framework attaches size/orientation variants as children. A child
                    // cannot then be sent as another host's standalone RemoteViews parcel.
                    val views = if (Build.VERSION.SDK_INT >= 31 && options.containsKey(AppWidgetManager.OPTION_APPWIDGET_SIZES)) {
                        RemoteViews(mapOf(SizeF(1f, 1f) to card(false), SizeF(1f, tallHeight) to card(true)))
                    } else {
                        val landscape = options.getInt(AppWidgetManager.OPTION_APPWIDGET_MIN_HEIGHT) >= tallHeight
                        val portrait = options.getInt(AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT) >= tallHeight
                        if (landscape == portrait) card(portrait) else RemoteViews(card(landscape), card(portrait))
                    }
                    manager.updateAppWidget(id, views)
                } catch (error: RuntimeException) {
                    Log.e("RecentReadingWidget", "系统未能更新小组件 id=$id", error)
                }
            }
        }
    }
}
