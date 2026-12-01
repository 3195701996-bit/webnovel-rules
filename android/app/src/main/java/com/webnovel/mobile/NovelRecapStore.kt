package com.webnovel.mobile

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest

internal data class RecapSpan(val paragraph: Int, val start: Int, val end: Int)
internal data class RecapAddress(val revision: String, val paragraphShift: Int)

// The disk reader has its own layout revision and removes repeated chapter headings.
// Only map paragraphs that are identical to the engine's canonical suffix.
internal fun diskRecapAddress(raw: String, name: String, index: Int, shown: List<String>): RecapAddress? {
    val clean = { s: String -> s.trim { it.isWhitespace() || it == '\u0085' } }
    val title = clean(name).ifEmpty { "第${index}章" }
    val body = clean(raw.replace("\r\n", "\n").replace('\r', '\n'))
    val lines = body.lineSequence().map(clean).filter(String::isNotEmpty).toList()
    val canonical = if (lines.firstOrNull()?.let { NovelReadingTime.isHeading(it, title) } == true) lines.drop(1) else lines
    val shift = canonical.size - shown.size
    if (shown.isEmpty() || canonical.isEmpty() || shown.indices.any { i ->
            val row = i + shift
            row >= 0 && shown[i] != canonical[row]
        }) return null
    val hash = MessageDigest.getInstance("SHA-256").digest((title + "\u0000" + body).toByteArray(Charsets.UTF_8))
    return RecapAddress(hash.joinToString("") { "%02x".format(it) }, shift)
}

internal data class RecapPage(val key: String, val chapter: ChapterContent, val gateway: EngineGateway? = null, val port: Int = 0)
internal data class RecapPacket(val seq: Long, val url: String, val revision: String, val spans: JSONArray)

internal class NovelRecapStore(private val ctx: Context, val key: String) {
    // A directory reused for another edition must never inherit queued passages.
    fun edition(): String {
        val dir = File(File(OfflineStore.runtimeDir(ctx), "books").canonicalFile, key)
        val file = File(dir, "_state.json")
        check(file.canonicalFile == file.absoluteFile && file.isFile) { "无法核对本地书籍版本" }
        val state = JSONObject(file.readText())
        fun metadata(field: String): JSONObject? {
            if (state.isNull(field)) return null
            return checkNotNull(state.optJSONObject(field)) { "无法核对本地书籍版本" }
        }
        val book = metadata("book")
        return JSONArray().put(key).put(book?.opt("source_uid") ?: JSONObject.NULL)
            .put(book?.opt("book_url") ?: JSONObject.NULL)
            .put(metadata("local_import")?.opt("sha256") ?: JSONObject.NULL).toString()
    }

    private val queueFile get() = File(ctx.filesDir, "recap_pending.db")

    private fun <T> database(action: (SQLiteDatabase) -> T): T = synchronized(lock) {
        SQLiteDatabase.openOrCreateDatabase(queueFile, null).use { db ->
            db.execSQL("""CREATE TABLE IF NOT EXISTS frames
                (seq INTEGER PRIMARY KEY, edition TEXT NOT NULL, url TEXT NOT NULL, revision TEXT NOT NULL, spans TEXT NOT NULL)""")
            db.execSQL("CREATE INDEX IF NOT EXISTS frames_edition ON frames(edition,seq)")
            action(db)
        }
    }

    fun append(edition: String, url: String, revision: String, frame: List<RecapSpan>) {
        val spans = JSONArray()
        for (s in frame) spans.put(JSONObject().put("paragraph", s.paragraph).put("start", s.start).put("end", s.end))
        database { it.execSQL("INSERT INTO frames(edition,url,revision,spans) VALUES(?,?,?,?)",
            arrayOf(edition, url, revision, spans.toString())) }
    }

    fun count(edition: String): Int = if (!queueFile.exists()) 0 else database {
        it.rawQuery("SELECT COUNT(*) FROM frames WHERE edition=?", arrayOf(edition)).use { r ->
            r.moveToFirst(); r.getInt(0)
        }
    }

    private fun next(edition: String): RecapPacket? = if (!queueFile.exists()) null else database {
        it.rawQuery("SELECT seq,url,revision,spans FROM frames WHERE edition=? ORDER BY seq LIMIT 1",
            arrayOf(edition)).use { r ->
            if (r.moveToFirst()) RecapPacket(r.getLong(0), r.getString(1), r.getString(2), JSONArray(r.getString(3))) else null
        }
    }

    suspend fun flush(edition: String, gateway: EngineGateway, port: Int) = withContext(Dispatchers.IO) {
        writer.withLock {
            check(edition == edition()) { "书籍版本已变化，请重新打开。" }
            // Preserve viewport order, including revisits. Replaying after a lost reply is idempotent.
            while (true) {
                val packet = next(edition) ?: break
                var offset = 0
                while (offset < packet.spans.length()) {
                    val batch = JSONArray()
                    repeat(minOf(64, packet.spans.length() - offset)) { batch.put(packet.spans.getJSONObject(offset++)) }
                    val body = JSONObject().put("chapter_url", packet.url).put("revision", packet.revision).put("passages", batch)
                    val reply = gateway.httpPost(port, bookPath(key, "/recap/passages"), body.toString())
                    if (reply.code == 409 && count(edition) > 1) break // Later actual viewports can establish a fresh cursor.
                    recapResult(reply)
                }
                database { it.delete("frames", "seq=? AND edition=?", arrayOf(packet.seq.toString(), edition)) }
            }
        }
    }

    companion object {
        private val lock = Any()
        private val writer = Mutex()
    }
}

internal fun recapResult(reply: HttpText): JSONObject {
    val data = runCatching { JSONObject(reply.body) }.getOrNull()
    check(reply.ok && data?.optBoolean("ok") == true) {
        val reason = data?.optString("error").orEmpty().ifBlank { "本机引擎暂时无法核对阅读记录" }
        "$reason（HTTP ${reply.code}）"
    }
    return checkNotNull(data)
}
