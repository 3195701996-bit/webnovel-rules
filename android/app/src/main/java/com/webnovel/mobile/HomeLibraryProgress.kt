package com.webnovel.mobile

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteException
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONObject

internal data class MangaHistoryPosition(
    val source: String, val work: String, val index: Int, val chapter: String,
    val label: String, val position: String, val title: String,
) {
    fun json(): JSONObject = JSONObject().put("source", source).put("comic_id", work).put("idx", index)
        .put("chapter_id", chapter).put("chapter_label", label).put("pos", position).put("title", title)

    companion object {
        fun decode(row: JSONObject) = MangaHistoryPosition(row.getString("source"), row.getString("comic_id"),
            row.getInt("idx"), row.getString("chapter_id"), row.getString("chapter_label"), row.getString("pos"), row.getString("title"))
    }
}

internal suspend fun postMangaPosition(gateway: MangaSearchGateway, port: Int, wirePosition: MangaHistoryPosition): Boolean {
    val reply = gateway.httpPost(port, "/api/manga/history", wirePosition.json().toString())
    return reply.ok && runCatching { JSONObject(reply.body).opt("ok") == true }.getOrDefault(false)
}

/** The engine owns remote delivery. This private queue bridges a stopped embedded engine. */
internal class HomeLibraryProgress(context: Context, name: String = "home_library_progress.db") :
    SQLiteOpenHelper(context, name, null, 1) {
    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("""CREATE TABLE pages(
            seq INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT NOT NULL, work TEXT NOT NULL,
            book TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(work,book))""")
    }
    override fun onUpgrade(db: SQLiteDatabase, old: Int, new: Int) = error("Unknown progress schema")

    private val delivery = Mutex()
    val changes = MutableStateFlow(0L)
    val storageProblem = MutableStateFlow(false)
    private val file = context.getDatabasePath(name)

    private inline fun <T> useStorage(fallback: T, block: () -> T): T = try {
        block().also { storageProblem.value = false }
    } catch (_: SQLiteException) {
        storageProblem.value = true
        fallback
    }

    private fun put(row: MangaHistoryPosition): Long {
        val work = row.work
        val values = ContentValues().apply {
            put("account", work.substringBefore('~'))
            put("work", work)
            put("book", row.chapter)
            put("payload", row.json().toString())
        }
        return writableDatabase.replaceOrThrow("pages", null, values)
    }

    // Already called on the disk reader's IO dispatcher, after a page settles.
    fun fromDisk(work: String, index: Int, row: JSONObject, title: String) {
        useStorage(Unit) {
            put(MangaHistoryPosition("komga", work, index, row.getString("chapter_id"), row.getString("chapter_label"),
                row.getString("pos"), title))
            changes.update { it + 1 }
        }
    }

    suspend fun count(account: String): Int = withContext(Dispatchers.IO) {
        if (!file.exists()) 0 else useStorage(0) {
            readableDatabase.rawQuery("SELECT count(*) FROM pages WHERE account=?", arrayOf(account)).use {
                it.moveToFirst(); it.getInt(0)
            }
        }
    }

    private data class Page(val seq: Long, val work: String, val payload: String)

    // Use one writer for the normal reader and replay. A delayed disk request cannot
    // overwrite a newer online page. A failed work does not block other accounts.
    suspend fun online(gateway: MangaSearchGateway, port: Int, body: MangaHistoryPosition): Boolean = withContext(Dispatchers.IO) {
        delivery.withLock {
            useStorage(false) {
                val seq = put(body)
                try { send(gateway, port, body.work.substringBefore('~'), seq) }
                finally { changes.update { it + 1 } }
            }
        }
    }

    suspend fun handoff(gateway: MangaSearchGateway, port: Int, account: String? = null) = withContext(Dispatchers.IO) {
        if (file.exists()) delivery.withLock { useStorage(false) { send(gateway, port, account, null) } }
    }

    private suspend fun send(gateway: MangaSearchGateway, port: Int, account: String?, expected: Long?): Boolean {
        val rows = readableDatabase.query("pages", arrayOf("seq","work","payload"), account?.let { "account=?" },
            account?.let { arrayOf(it) }, null, null, "seq").use { cursor ->
            buildList { while (cursor.moveToNext()) add(Page(cursor.getLong(0), cursor.getString(1), cursor.getString(2))) }
        }
        val failed = mutableSetOf<String>()
        var acknowledged = false
        for (row in rows) {
            if (row.work in failed) continue
            val accepted = try {
                postMangaPosition(gateway, port, MangaHistoryPosition.decode(JSONObject(row.payload)))
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { false }
            if (accepted) {
                // A later disk observation can replace this row during the HTTP call.
                if (writableDatabase.delete("pages", "seq=?", arrayOf(row.seq.toString())) != 0) changes.update { it + 1 }
                if (row.seq == expected) acknowledged = true
            } else failed.add(row.work)
        }
        return acknowledged
    }

    companion object {
        @Volatile private var instance: HomeLibraryProgress? = null
        fun get(context: Context): HomeLibraryProgress = instance ?: synchronized(this) {
            instance ?: HomeLibraryProgress(context.applicationContext).also { instance = it }
        }
    }
}
