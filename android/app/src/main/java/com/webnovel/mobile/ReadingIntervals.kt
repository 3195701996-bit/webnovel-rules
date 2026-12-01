package com.webnovel.mobile

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.database.sqlite.SQLiteException
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID
import java.util.concurrent.Executors
import kotlin.math.abs

/** Only close observed intervals. A missed checkpoint or a changed wall clock starts a new baseline. */
internal class ReadingIntervalClock(private val emit: (Long, Long) -> Unit) {
    private var elapsed: Long? = null
    private var wall = 0L

    fun observe(active: Boolean, elapsedMs: Long, wallMs: Long) {
        elapsed?.let { prior ->
            val duration = elapsedMs - prior
            val wallDuration = wallMs - wall
            if (duration in 1..12_000 && wallDuration > 0 && abs(wallDuration - duration) <= 250)
                emit(wall, wall + minOf(wallDuration, duration))
        }
        elapsed = elapsedMs.takeIf { active }
        wall = wallMs
    }
}

/** Private on-device outbox. A lost HTTP acknowledgement replays the same immutable IDs. */
internal class ReadingIntervals private constructor(context: Context) :
    SQLiteOpenHelper(context, "reading-intervals.db", null, 1) {
    private val disk = Executors.newSingleThreadExecutor().asCoroutineDispatcher()
    private val scope = CoroutineScope(SupervisorJob() + disk)
    private val sending = Mutex()
    val changes = MutableStateFlow(0L)
    val writeFailure = MutableStateFlow(false)

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL("CREATE TABLE spans(id TEXT PRIMARY KEY, kind TEXT NOT NULL, start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, old: Int, new: Int) = error("Unknown interval schema")

    fun record(kind: String, start: Long, end: Long) {
        scope.launch {
            try {
                writableDatabase.insertOrThrow("spans", null, ContentValues().apply {
                    put("id", UUID.randomUUID().toString())
                    put("kind", kind)
                    put("start_ms", start)
                    put("end_ms", end)
                })
                changes.update { it + 1 }
            } catch (_: SQLiteException) {
                writeFailure.value = true
            }
        }
    }

    suspend fun count() = withContext(disk) {
        readableDatabase.rawQuery("SELECT count(*) FROM spans", null).use { it.moveToFirst(); it.getInt(0) }
    }

    suspend fun flush(gateway: MangaSearchGateway, port: Int) = sending.withLock {
        while (true) {
            val batch = withContext(disk) {
                // A clock correction can leave future rows. Keep them for later without blocking current rows.
                readableDatabase.rawQuery("SELECT id,kind,start_ms,end_ms FROM spans WHERE end_ms<=? ORDER BY rowid LIMIT 128",
                    arrayOf((System.currentTimeMillis() + 300_000).toString())).use { cursor ->
                    buildList {
                        while (cursor.moveToNext()) add(JSONObject().put("id", cursor.getString(0))
                            .put("kind", cursor.getString(1)).put("start_ms", cursor.getLong(2)).put("end_ms", cursor.getLong(3)))
                    }
                }
            }
            if (batch.isEmpty()) break
            val reply = gateway.httpPost(port, "/api/reading-stats/intervals",
                JSONObject().put("intervals", JSONArray(batch)).toString())
            check(reply.ok && JSONObject(reply.body).opt("ok") == true) { "阅读时长尚未同步" }
            withContext(disk) {
                val ids = batch.map { it.getString("id") }.toTypedArray()
                writableDatabase.delete("spans", "id IN (" + ids.joinToString(",") { "?" } + ")", ids)
            }
        }
    }

    suspend fun deliver(gateway: MangaSearchGateway, port: Int) {
        changes.collect {
            do {
                try {
                    flush(gateway, port)
                    break
                } catch (e: CancellationException) {
                    throw e
                } catch (_: Exception) {
                    delay(30_000)
                }
            } while (true)
            delay(25_000)
        }
    }

    companion object {
        @Volatile private var instance: ReadingIntervals? = null
        fun get(context: Context): ReadingIntervals = instance ?: synchronized(this) {
            instance ?: ReadingIntervals(context.applicationContext).also { instance = it }
        }
    }
}
