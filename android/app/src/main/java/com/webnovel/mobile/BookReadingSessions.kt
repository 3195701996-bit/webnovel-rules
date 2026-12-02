package com.webnovel.mobile

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.util.UUID

internal fun Dest.startBookSession(): Dest = when (this) {
    is Dest.OfflineNovel -> copy(sessionId = UUID.randomUUID().toString())
    is Dest.OfflineManga -> copy(sessionId = UUID.randomUUID().toString())
    else -> this
}

internal data class BookSession(val book: ActivityBook, val id: String, val at: Long, val mode: String)

/** Persist the first visible instant before attempting delivery. ACK loss replays the same payload. */
internal class BookSessionQueue private constructor(ctx: Context) : SQLiteOpenHelper(ctx, "book-sessions.db", null, 1) {
    private val sending = Mutex()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    val changes = MutableStateFlow(0L)
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE pending(id TEXT PRIMARY KEY, kind TEXT NOT NULL, book_key TEXT NOT NULL, source TEXT NOT NULL, at_ms INTEGER NOT NULL, mode TEXT NOT NULL)")
        db.execSQL("CREATE INDEX by_book ON pending(kind,book_key,source)")
    }
    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) = error("未知会话格式")

    fun enqueue(event: BookSession) {
        scope.launch {
            // A transient disk error must not turn this first-visible time into a later timestamp.
            while (isActive) {
                try {
                    writableDatabase.insertWithOnConflict("pending", null, ContentValues().apply {
                        put("id", event.id); put("kind", event.book.kind); put("book_key", event.book.key)
                        put("source", event.book.source); put("at_ms", event.at); put("mode", event.mode)
                    }, SQLiteDatabase.CONFLICT_IGNORE)
                    changes.update { it + 1 }
                    return@launch
                } catch (_: android.database.sqlite.SQLiteException) { delay(5000) }
            }
        }
    }
    suspend fun count(book: ActivityBook): Int = withContext(Dispatchers.IO) {
        readableDatabase.rawQuery("SELECT count(*) FROM pending WHERE kind=? AND book_key=? AND source=?",
            arrayOf(book.kind, book.key, book.source)).use { it.moveToFirst(); it.getInt(0) }
    }
    suspend fun flush(gateway: MangaSearchGateway, port: Int, only: ActivityBook? = null) = withContext(Dispatchers.IO) {
        sending.withLock {
            var after = 0L
            var failure: Int? = null
            while (true) {
                val where = if (only == null) "" else " AND kind=? AND book_key=? AND source=?"
                val args = if (only == null) arrayOf(after.toString()) else arrayOf(after.toString(), only.kind, only.key, only.source)
                val row = readableDatabase.rawQuery("SELECT rowid,id,kind,book_key,source,at_ms,mode FROM pending WHERE rowid>?$where ORDER BY rowid LIMIT 1", args).use { c ->
                    if (!c.moveToFirst()) null else {
                        after = c.getLong(0)
                        BookSession(ActivityBook(c.getString(2), c.getString(3), c.getString(4)), c.getString(1), c.getLong(5), c.getString(6))
                    }
                } ?: break
                val reply = gateway.httpPost(port, "/api/book-activity/sessions", JSONObject().put("kind", row.book.kind)
                    .put("key", row.book.key).put("source", row.book.source).put("session_id", row.id)
                    .put("at_ms", row.at).put("mode", row.mode).toString())
                if (reply.ok && JSONObject(reply.body).opt("ok") == true) {
                    writableDatabase.delete("pending", "id=?", arrayOf(row.id))
                } else {
                    failure = reply.code
                    if (reply.code !in 400..499) break
                }
            }
            check(failure == null) { "会话尚未同步（HTTP $failure）" }
        }
    }

    suspend fun deliver(gateway: MangaSearchGateway, port: Int) {
        changes.collect {
            while (true) {
                try { flush(gateway, port); break }
                catch (e: CancellationException) { throw e }
                catch (_: Exception) { delay(30_000) }
            }
        }
    }
    companion object {
        @Volatile private var instance: BookSessionQueue? = null
        fun get(ctx: Context): BookSessionQueue = instance ?: synchronized(this) {
            instance ?: BookSessionQueue(ctx.applicationContext).also { instance = it }
        }
    }
}

@Composable
internal fun androidx.compose.runtime.saveable.SaveableStateHolder.BookReaderEntry(key: String, dest: Dest, close: () -> Unit, controls: PageControls?, content: @Composable () -> Unit) {
    SaveableStateProvider(key) {
        CompositionLocalProvider(LocalPageControls provides controls) {
            if (dest is PrivateReading) PrivateReaderFrame(close, content) else BookSessionOwner(dest, content)
        }
    }
}

internal val LocalBookVisible = staticCompositionLocalOf<(() -> Unit)?> { null }

@Composable
internal fun BookSessionOwner(dest: Dest, content: @Composable () -> Unit) {
    val work = remember(dest) { when (dest) {
        is Dest.Novel -> ActivityBook("novel", dest.key)
        is Dest.OfflineNovel -> ActivityBook("novel", dest.key)
        is Dest.TopicOriginal -> ActivityBook("novel", dest.key)
        is Dest.ShortChapter -> ActivityBook("novel", dest.key)
        is Dest.Manga -> ActivityBook.manga(dest.source, dest.comicId)
        is Dest.OfflineManga -> ActivityBook.manga(dest.source, dest.comicId)
        is ReadListVolume -> ActivityBook.manga(dest.target.source, dest.target.comic)
        else -> null
    } }
    if (work == null) { content(); return }
    val fallback = rememberSaveable { UUID.randomUUID().toString() }
    val id = when (dest) {
        is Dest.Novel -> dest.sessionId
        is Dest.Manga -> dest.sessionId
        is Dest.OfflineNovel -> dest.sessionId.ifBlank { fallback }
        is Dest.OfflineManga -> dest.sessionId.ifBlank { fallback }
        else -> fallback
    }
    val reread = when (dest) {
        is Dest.Novel -> dest.reread
        is Dest.Manga -> dest.reread
        is Dest.OfflineNovel -> dest.reread
        is Dest.OfflineManga -> dest.reread
        else -> false
    }
    val ctx = LocalContext.current.applicationContext
    var savedId by rememberSaveable { mutableStateOf("") }
    var at by rememberSaveable { mutableLongStateOf(0L) }
    val onVisible = remember(id, work, ctx) {
        var queued = false
        {
            if (!queued) {
                if (savedId != id) { at = System.currentTimeMillis(); savedId = id }
                BookSessionQueue.get(ctx).enqueue(BookSession(work, id, at, if (reread) "reread" else "read"))
                queued = true
            }
        }
    }
    CompositionLocalProvider(LocalBookVisible provides onVisible, content = content)
}
