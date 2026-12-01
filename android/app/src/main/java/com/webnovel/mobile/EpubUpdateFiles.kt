package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.UUID

internal const val EPUB_MIME = "application/epub+zip"
internal const val EPUB_INPUT_LIMIT = 128L * 1024 * 1024
private val shaPattern = Regex("[0-9a-f]{64}")
internal class EpubConflict(message: String) : IOException(message)
internal data class UpdateRow(val index: Int, val name: String)
internal data class EpubChanges(val sha: String, val revision: String, val changed: Boolean,
    val added: List<UpdateRow>, val revised: List<UpdateRow>, val removed: List<UpdateRow>,
    val reordered: Boolean, val metadata: Boolean, val history: Int)

private fun rows(array: JSONArray): List<UpdateRow> = List(array.length()) {
    val item = array.getJSONObject(it)
    UpdateRow(item.getInt("index").also { n -> require(n > 0) }, item.getString("name"))
}

internal data class StagedEpub(val file: File, val sha: String)

private suspend fun transfer(input: InputStream, output: OutputStream?, limit: Long = Long.MAX_VALUE): String {
    val digest = MessageDigest.getInstance("SHA-256")
    val buffer = ByteArray(65536)
    var total = 0L
    while (true) {
        currentCoroutineContext().ensureActive()
        val n = input.read(buffer)
        if (n < 0) break
        total += n
        if (total > limit) throw IOException("原 EPUB 超过 128 MiB（HTTP 413）")
        digest.update(buffer, 0, n)
        output?.write(buffer, 0, n)
    }
    return digest.digest().joinToString("") { "%02x".format(it) }
}

internal class EpubUpdateFiles(private val context: Context, private val key: String, private val options: String) {
    private val resolver get() = context.contentResolver
    private val receipts = context.getSharedPreferences("epub_copy_receipts", Context.MODE_PRIVATE)

    fun interrupted(): Map<String, String> = receipts.all.mapNotNull { (id, encoded) ->
        val row = (encoded as? String)?.let { runCatching { JSONObject(it) }.getOrNull() }
        if (row != null && row.optString("book") == key && row.optString("process") != processId)
            id to row.getString("file") else null
    }.toMap()

    fun acknowledge(ids: Set<String>) {
        receipts.edit().apply { ids.forEach(::remove) }.apply()
    }

    fun displayName(uri: Uri): String = resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
        if (it.moveToFirst()) it.getString(0) else null
    } ?: "电子书.epub"

    private fun open(uri: Uri): InputStream {
        require(uri.scheme == "content") { "请使用系统文件选择器选择 EPUB。" }
        return resolver.openInputStream(uri) ?: throw IOException("无法重新读取文件，请重新选择。")
    }

    suspend fun recheck(source: Uri, expected: String) {
        if (open(source).use { transfer(it, null, EPUB_INPUT_LIMIT) } != expected)
            throw EpubConflict("原 EPUB 已被修改，请重新预览。")
    }

    private suspend fun <T> withSource(source: Uri, action: suspend (File, String) -> T): T {
        val file = temporary("source")
        try {
            val sha = open(source).use { input -> file.outputStream().use { transfer(input, it, EPUB_INPUT_LIMIT) } }
            return action(file, sha)
        } finally { file.delete() }
    }

    private suspend fun <T> post(ep: EngineEndpoint, path: String, source: File,
        read: suspend (HttpURLConnection) -> T): T {
        val c = URL("http://127.0.0.1:${ep.port}$path").openConnection() as HttpURLConnection
        try {
            c.instanceFollowRedirects = false
            c.connectTimeout = 8_000
            c.readTimeout = 300_000
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Content-Type", EPUB_MIME)
            c.setRequestProperty("X-Mobile-Token", ep.token)
            c.setFixedLengthStreamingMode(source.length())
            c.outputStream.use { out -> source.inputStream().use { it.copyTo(out, 65536) } }
            val status = c.responseCode
            if (status !in 200..299) {
                val message = c.errorStream?.bufferedReader()?.use { reader ->
                    val chars = CharArray(8192)
                    val n = reader.read(chars)
                    if (n <= 0) null else runCatching { JSONObject(String(chars, 0, n)).optString("error") }.getOrNull()
                }.orEmpty().ifBlank { "无法更新电子书" } + "（HTTP $status）"
                if (status == 409) throw EpubConflict(message)
                throw IOException(message)
            }
            return read(c)
        } finally { c.disconnect() }
    }

    suspend fun preview(source: Uri, ep: EngineEndpoint): EpubChanges = withSource(source) { file, sha ->
        post(ep, bookPath(key, "/epub/update/preview?$options"), file) { c ->
            val data = JSONObject(c.inputStream.bufferedReader().use { it.readText() })
            val rev = data.getString("revision")
            require(data.getBoolean("ok") && rev.matches(shaPattern) && sha == data.getString("file_sha256")) {
                "预览与所选文件不符，请重新选择。"
            }
            EpubChanges(sha, rev, data.getBoolean("changed"), rows(data.getJSONArray("added")),
                rows(data.getJSONArray("revised")), rows(data.getJSONArray("removed")),
                data.getBoolean("reordered"), data.getBoolean("metadata_changed"), data.getInt("history_count"))
        }
    }

    suspend fun prepare(source: Uri, changes: EpubChanges, ep: EngineEndpoint): StagedEpub = withSource(source) { file, sha ->
        if (sha != changes.sha) throw EpubConflict("原 EPUB 已被修改，请重新预览。")
        post(ep, bookPath(key, "/epub/update?$options&revision=${changes.revision}"), file) { c ->
            require(c.contentType?.substringBefore(';') == EPUB_MIME && c.getHeaderField("X-Export-Revision") == changes.revision) {
                "成品格式或版本与预览不符，请重新预览。"
            }
            val result = temporary("updated")
            try {
                val outputSha = c.inputStream.use { input -> result.outputStream().use { out ->
                    transfer(input, out).also { out.fd.sync() }
                } }
                val length = c.getHeaderField("Content-Length")?.toLongOrNull()
                require(length == null || result.length() == length) { "成品传输不完整。" }
                ManagedEpubs.verifyEpub(result)
                StagedEpub(result, outputSha)
            } catch (e: Throwable) { result.delete(); throw e }
        }
    }

    // The tree grant lets us create one new document. Never open a user-selected existing
    // file for output. Standard SAF flags do not provide compare-and-replace.
    suspend fun saveCopy(tree: Uri, source: Uri, originalSha: String, name: String, result: StagedEpub): Uri {
        recheck(source, originalSha)
        val managed = ManagedEpubs(context)
        if (managed.tree(tree)) {
            val copy = managed.createCopy(name.substringBeforeLast('.', name) + "-更新版.epub", result)
            try {
                recheck(source, originalSha)
            } catch (e: EpubConflict) {
                throw EpubConflict("${e.message} 请核对已另存的 ${displayName(copy)}。")
            }
            return copy
        }
        val parent = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))
        val stem = Export.safeFileName(name.substringBeforeLast('.', name), "电子书") + "-更新版"
        val unique = UUID.randomUUID().toString()
        val filename = "$stem-$unique.epub"
        // Journal the new name before the provider can create any bytes. After process death the
        // user can identify the unfinished copy without granting durable access or guessing a URI.
        val receipt = JSONObject().put("book", key).put("process", processId).put("file", filename)
        check(receipts.edit().putString(unique, receipt.toString()).commit()) { "无法记录另存状态，请检查本机空间。" }
        val fresh = DocumentsContract.createDocument(resolver, parent, EPUB_MIME, filename)
            ?: throw IOException("提供方未能创建新副本。")
        if (source == fresh || (source.authority == fresh.authority && DocumentsContract.isDocumentUri(context, source) &&
            DocumentsContract.getDocumentId(source) == DocumentsContract.getDocumentId(fresh)))
            throw IOException("提供方返回了原件，已中止保存。")
        check(open(fresh).use { it.read() < 0 }) { "提供方返回了已有内容的文件，已中止保存。" }
        try {
            val out = resolver.openOutputStream(fresh, "wa") ?: throw IOException("无法写入新副本。")
            out.use { output -> result.file.inputStream().use { input -> transfer(input, output) } }
            check(open(fresh).use { transfer(it, null) } == result.sha) { "保存后的副本校验失败。" }
            recheck(source, originalSha)
            receipts.edit().remove(unique).commit()
            return fresh
        } catch (e: Exception) {
            // A provider may have changed or reused this URI during the write. Leave cleanup
            // to its owner rather than deleting a possible third-party edit.
            if (e is kotlinx.coroutines.CancellationException) throw e
            val reason = "${e.message ?: "保存失败"} 请检查新建副本 $stem-$unique.epub。"
            if (e is EpubConflict) throw EpubConflict(reason)
            throw IOException(reason, e)
        }
    }

    private fun temporary(prefix: String): File = synchronized(cacheGuard) {
        val dir = File(context.cacheDir, "epub-updates")
        check(dir.isDirectory || dir.mkdirs()) { "无法准备本机临时空间。" }
        if (!cleaned) {
            // One app process owns these private files. Process death leaves only disposable bytes.
            dir.listFiles()?.filter { it.isFile && it.name.endsWith(".tmp") }?.forEach(File::delete)
            cleaned = true
        }
        File.createTempFile(prefix, ".tmp", dir)
    }
    companion object {
        private val processId = UUID.randomUUID().toString()
        private val cacheGuard = Any()
        private var cleaned = false
    }
}
