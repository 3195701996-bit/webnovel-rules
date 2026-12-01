package com.webnovel.mobile

import android.content.Context
import android.database.DatabaseErrorHandler
import android.database.sqlite.SQLiteDatabase
import android.net.Uri
import android.provider.OpenableColumns
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.text.Normalizer
import java.util.Locale
import java.util.UUID

internal data class InstalledDictionary(val id: String, val name: String, val words: Int, val aliases: Int)
internal data class DictionaryMeaning(val id: String, val name: String, val ordinal: Int, val word: String, val definition: String)
internal data class MeaningPage(val entries: List<DictionaryMeaning>, val nextOffset: Int?)

internal class ReaderDictionaries(private val ctx: Context) {
    private val file get() = File(OfflineStore.runtimeDir(ctx), "offline-dictionaries.sqlite3")
    private val prefs = ctx.getSharedPreferences("reader_dictionary", Context.MODE_PRIVATE)
    var preferred: String
        get() = prefs.getString("dictionary","").orEmpty()
        set(value) { prefs.edit().putString("dictionary",value).apply() }

    private fun <T> read(empty: T, block: (SQLiteDatabase) -> T): T {
        if (!file.exists()) return empty
        // A lookup must never repair, delete or create the library, including on corruption.
        val guard = DatabaseErrorHandler { throw IOException("词典索引损坏，无法读取。") }
        val flags = SQLiteDatabase.OPEN_READONLY or SQLiteDatabase.NO_LOCALIZED_COLLATORS
        return SQLiteDatabase.openDatabase(file.path, null, flags, guard).use { db ->
            check(db.version == 1) { "不支持此版本的词典索引。" }
            block(db)
        }
    }

    suspend fun list() = withContext(Dispatchers.IO) {
        read(emptyList<InstalledDictionary>()) { db ->
            db.rawQuery("SELECT id,name,word_count,synonym_count FROM dictionaries ORDER BY name,id", null).use { rows ->
                buildList { while (rows.moveToNext()) add(InstalledDictionary(rows.getString(0),rows.getString(1),rows.getInt(2),rows.getInt(3))) }
            }
        }
    }

    suspend fun lookup(query: String, id: String, offset: Int) = withContext(Dispatchers.IO) {
        val term = Normalizer.normalize(query.trim(), Normalizer.Form.NFKC).lowercase(Locale.ROOT)
        require(query.trim().codePointCount(0,query.trim().length) in 1..255) { "请选择 1 至 255 个字符。" }
        require(offset >= 0)
        val only = if (id.isEmpty()) "" else " AND d.id=?"
        val args = if (id.isEmpty()) arrayOf(term,offset.toString()) else arrayOf(term,id,offset.toString())
        val sql = """SELECT d.id,d.name,e.ordinal,e.word,e.definition FROM terms t
            JOIN entries e USING(dict_id,ordinal) JOIN dictionaries d ON d.id=t.dict_id
            WHERE t.term=?$only ORDER BY d.name,d.id,e.ordinal LIMIT 21 OFFSET ?"""
        val entries = read(emptyList<DictionaryMeaning>()) { db ->
            db.rawQuery(sql,args).use { rows -> buildList {
                while (rows.moveToNext()) add(DictionaryMeaning(rows.getString(0),rows.getString(1),
                    rows.getInt(2),rows.getString(3),rows.getString(4)))
            } }
        }
        MeaningPage(entries.take(20), if (entries.size > 20) offset + 20 else null)
    }

    suspend fun install(ep: EngineEndpoint, uris: List<Uri>): String = withContext(Dispatchers.IO) {
        require(uris.size in 3..4) { "请一次选择同一本词典的 3 个必需文件，可附 1 个 .syn 文件。" }
        val resolver = ctx.contentResolver
        val parts = uris.map { uri ->
            require(uri.scheme == "content") { "请选择系统文件。" }
            val name = resolver.query(uri,arrayOf(OpenableColumns.DISPLAY_NAME),null,null,null)?.use {
                if (it.moveToFirst()) it.getString(0) else null
            }
            require(!name.isNullOrBlank() && name.none { it.isISOControl() || it in "\"/\\" }) { "文件名无效。" }
            name to uri
        }
        val boundary = "wn-dict-" + UUID.randomUUID()
        val c = connection(ep,"/api/offline-dictionaries/import","POST")
        try {
            c.doOutput = true
            c.setChunkedStreamingMode(65536)
            c.setRequestProperty("Content-Type","multipart/form-data; boundary=$boundary")
            var total = 0L
            c.outputStream.use { output ->
                val buffer = ByteArray(65536)
                for ((name,uri) in parts) {
                    output.write(("--$boundary\r\nContent-Disposition: form-data; name=\"files\"; filename=\"$name\"\r\n" +
                        "Content-Type: application/octet-stream\r\n\r\n").toByteArray())
                    val input = resolver.openInputStream(uri) ?: throw IOException("无法打开 $name")
                    input.use {
                        while (true) {
                            currentCoroutineContext().ensureActive()
                            val n = it.read(buffer)
                            if (n < 0) break
                            total += n
                            require(total <= 256L * 1024 * 1024) { "所选文件超过 256 MiB。" }
                            output.write(buffer,0,n)
                        }
                    }
                    output.write("\r\n".toByteArray())
                }
                output.write("--$boundary--\r\n".toByteArray())
            }
            val data = result(c)
            val name = data.getJSONObject("dictionary").getString("name")
            if (data.getBoolean("created")) "已安装《$name》。" else "《$name》已安装，无需重复导入。"
        } finally { c.disconnect() }
    }

    suspend fun remove(ep: EngineEndpoint, id: String) = withContext(Dispatchers.IO) {
        require(Regex("[0-9a-f]{64}").matches(id))
        val c = connection(ep,"/api/offline-dictionaries/$id","DELETE")
        try { result(c).getBoolean("removed") } finally { c.disconnect() }
    }

    private fun connection(ep: EngineEndpoint, path: String, method: String) =
        (URL("http://127.0.0.1:${ep.port}$path").openConnection() as HttpURLConnection).apply {
            instanceFollowRedirects = false
            connectTimeout = 8000
            readTimeout = 300_000
            requestMethod = method
            setRequestProperty("X-Mobile-Token",ep.token)
        }
    private fun result(c: HttpURLConnection): JSONObject {
        val code = c.responseCode
        val ok = code in 200..299
        val b = (if (ok) c.inputStream else c.errorStream)?.bufferedReader()?.use { it.readText() }
        val obj = b?.let { runCatching { JSONObject(it) }.getOrNull() }
        if (!ok || obj?.opt("ok") != true) throw IOException(obj?.optString("error").orEmpty().ifBlank { "本机引擎未能完成请求（HTTP $code）。" })
        return obj
    }
}
