package com.webnovel.mobile

import android.system.Os
import android.util.AtomicFile
import android.util.JsonReader
import android.util.JsonToken
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.filterNotNull
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.FileNotFoundException

/** Keep only the last manifest revision. Atomic replacement can preserve both timestamp and size. */
internal object WidgetBookTitle {
    private data class Revision(val path: String, val inode: Long, val time: Long, val size: Long)
    private var cached: Pair<Revision, String?>? = null

    @Synchronized fun read(file: File, manga: Boolean): String? {
        if (!file.isFile) return null
        val revision = Revision(file.path, Os.stat(file.path).st_ino, file.lastModified(), file.length())
        cached?.takeIf { it.first == revision }?.let { return it.second }
        val title = OfflineStore.openNovelUtf8(file).use { readTitle(JsonReader(it), manga) }
        cached = revision to title
        return title
    }

    internal fun readTitle(reader: JsonReader, manga: Boolean): String {
        if (manga) return reader.stringField("title")
        reader.beginObject()
        while (reader.hasNext()) {
            if (reader.nextName() == "book" && reader.peek() == JsonToken.BEGIN_OBJECT) {
                return reader.stringField("name")
            }
            reader.skipValue()
        }
        return ""
    }

    private fun JsonReader.stringField(field: String): String {
        beginObject()
        while (hasNext()) {
            if (nextName() == field && peek() == JsonToken.STRING) return nextString()
            skipValue()
        }
        return ""
    }
}

/** Single cross-book cursor used by the launcher widget. */
internal object WidgetDiskReading {
    const val FILENAME = "recent_widget_position.json"
    private fun storage(root: File) = AtomicFile(File(root, FILENAME))

    @Synchronized fun latest(root: File): DiskCursor? {
        val json = try {
            storage(root).openRead().bufferedReader().use { JSONObject(it.readText()) }
        } catch (_: FileNotFoundException) { return null }
        if (json.optBoolean("restored")) return null
        return DiskCursor(json.getString("key"), json.getJSONObject("record"), json.getDouble("ts"),
            json.getBoolean("manga"))
    }

    @Synchronized fun save(root: File, key: String, manga: Boolean, record: JSONObject) {
        val file = storage(root)
        val stream = file.startWrite()
        try {
            stream.write(JSONObject().put("key", key).put("manga", manga).put("record", record)
                .put("ts", System.currentTimeMillis() / 1000.0).toString().toByteArray())
            file.finishWrite(stream)
        } catch (error: Exception) {
            file.failWrite(stream)
            throw error
        }
    }
}

@Composable
internal fun RememberOfflineWidgetPosition(
    key: String, manga: Boolean, chapter: String, label: String, list: LazyListState, count: Int,
    chapterIndex: Int = 0, originalPage: (Int) -> Int = { it + 1 }, bookTitle: String = "",
    retry: Int = 0, onSaveFailure: (Boolean) -> Unit = {}, decodedSlot: (Int) -> Boolean = { true },
    selectedSlot: () -> Int? = { null },
) {
    if (LocalPrivateReading.current) return
    val ctx = LocalContext.current
    val original = androidx.compose.runtime.rememberUpdatedState(originalPage)
    val failure = androidx.compose.runtime.rememberUpdatedState(onSaveFailure)
    val decoded = androidx.compose.runtime.rememberUpdatedState(decodedSlot)
    val selected = androidx.compose.runtime.rememberUpdatedState(selectedSlot)
    LaunchedEffect(ctx, key, chapter, list, count, chapterIndex, retry) {
        if (count == 0) return@LaunchedEffect
        snapshotFlow {
            val guided = selected.value()
            val slot = if (list.isScrollInProgress || list.layoutInfo.visibleItemsInfo.isEmpty()) null
            else if (guided != null) guided.takeIf { it in 0 until count }
            else if (manga && key.startsWith("komga:") && !list.canScrollForward &&
                (list.firstVisibleItemIndex > 0 || list.firstVisibleItemScrollOffset > 0)) count - 1
            else list.firstVisibleItemIndex.takeIf { it in 0 until count }
            slot?.takeIf(decoded.value)?.let { if (manga) original.value(it) else it }
        }.filterNotNull().collect { index ->
            // Round up to reproduce this paragraph under the reader's floor(pct * count / 100).
            val row = if (manga) JSONObject().put("chapter_id", chapter).put("chapter_label", label)
                .put("pos", EngineData.mangaPos(label, index))
            else JSONObject().put("chapter_url", chapter).put("name", label)
                .put("pct", ((index * 100L + count - 1) / count).coerceAtMost(100).toInt())
            val failed = withContext(Dispatchers.IO) {
                try {
                    val root = OfflineStore.runtimeDir(ctx)
                    if (manga && key.startsWith("komga:")) {
                        val work = key.removePrefix("komga:")
                        val title = WidgetBookTitle.read(File(root, "manga/downloads/komga/$work/_info.json"), manga = true)
                        HomeLibraryProgress.get(ctx).fromDisk(work, chapterIndex, row, title.orEmpty())
                    }
                    if (manga) OfflineMangaReads.record(root, key.substringBefore(':'), key.substringAfter(':'), chapterIndex, row, bookTitle)
                    WidgetDiskReading.save(root, key, manga, row)
                    RecentReadingWidget.refresh(ctx)
                    false
                } catch (e: java.io.IOException) {
                    android.util.Log.w("RecentReadingWidget", "无法记录离线阅读位置", e)
                    true
                }
            }
            failure.value(failed)
        }
    }
}
