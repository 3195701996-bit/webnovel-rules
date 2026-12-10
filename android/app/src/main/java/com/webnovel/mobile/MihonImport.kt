package com.webnovel.mobile

import android.content.ContentResolver
import android.net.Uri
import android.provider.OpenableColumns
import androidx.compose.runtime.*
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID

private const val MAX_BACKUP = 32L * 1024 * 1024

internal enum class MihonOption(val field: String, val label: String) {
    Favorites("favorites", "收藏"), Groups("groups", "分组"), Read("read", "已读章节"), Resume("resume", "续读位置")
}

internal data class MihonRow(
    val id: String, val version: Any, val title: String, val sourceName: String, val source: String, val key: String,
    val ready: Boolean, val reason: String, val favorite: Boolean, val groups: List<String>,
    val read: Int, val unmatchedRead: Int, val resume: Boolean,
)
internal data class MihonOutcome(val id: String, val title: String, val status: String, val message: String)

private suspend fun backupName(resolver: ContentResolver, uri: Uri) = withContext(Dispatchers.IO) {
    require(uri.scheme == ContentResolver.SCHEME_CONTENT) { "请通过系统文件选择器打开备份。" }
    resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use {
        check(it.moveToFirst()) { "文件已移除，请重新选择。" }
        val name = it.getString(0).orEmpty()
        require(name.endsWith(".tachibk", true) || name.endsWith(".proto.gz", true)) {
            "请选择 .tachibk 或 .proto.gz 格式的阅读器备份。"
        }
        require(it.isNull(1) || it.getLong(1) <= MAX_BACKUP) { "备份超过 32 MiB，请选择较小的文件。" }
        name
    } ?: error("无法读取文件信息，请重新选择。")
}

private suspend fun uploadBackup(resolver: ContentResolver, ep: EngineEndpoint, uri: Uri, name: String,
                                 fields: Map<String, String>): JSONObject = withContext(Dispatchers.IO) {
    val path = if ("revision" !in fields) "/api/imports/mihon/preview" else "/api/imports/mihon/apply"
    val connection = URL("http://127.0.0.1:${ep.port}$path").openConnection() as HttpURLConnection
    val boundary = "reader-" + UUID.randomUUID()
    val wireName = name.map { if (it.isISOControl() || it in "\"/\\") '_' else it }.joinToString("")
    try {
        connection.requestMethod = "POST"
        connection.instanceFollowRedirects = false
        connection.connectTimeout = 8_000
        connection.readTimeout = 120_000
        connection.doOutput = true
        connection.setChunkedStreamingMode(64 * 1024)
        connection.setRequestProperty("Content-Type", "multipart/form-data; boundary=$boundary")
        connection.setRequestProperty("X-Mobile-Token", ep.token)
        val input = resolver.openInputStream(uri) ?: error("无法打开备份，请重新选择。")
        input.use { source -> connection.outputStream.use { output ->
            fun text(value: String) = output.write(value.toByteArray(Charsets.UTF_8))
            for ((field, value) in fields) {
                text("--$boundary\r\nContent-Disposition: form-data; name=\"$field\"\r\n\r\n$value\r\n")
            }
            text("--$boundary\r\nContent-Disposition: form-data; name=\"backup\"; filename=\"$wireName\"\r\n" +
                "Content-Type: application/octet-stream\r\n\r\n")
            val buffer = ByteArray(65536)
            var size = 0L
            while (true) {
                currentCoroutineContext().ensureActive()
                val n = source.read(buffer)
                if (n < 0) break
                size += n
                require(size <= MAX_BACKUP) { "备份超过 32 MiB，请选择较小的文件。" }
                output.write(buffer, 0, n)
            }
            text("\r\n--$boundary--\r\n")
        } }
        val code = connection.responseCode
        val stream = if (code in 200..299) connection.inputStream else connection.errorStream
        val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
        val json = runCatching { JSONObject(body) }.getOrNull()
        if (code !in 200..299 || json == null || json.opt("ok") == false) {
            throw IOException(json?.optString("error")?.takeIf { it.isNotBlank() } ?: "导入服务返回 HTTP $code，请重新预览。")
        }
        json
    } finally { connection.disconnect() }
}

private fun previewRows(data: JSONObject): List<MihonRow> {
    check(data.getString("format") == "Mihon") { "无法识别服务返回的备份格式。" }
    val rows = data.getJSONArray("rows")
    val parsed = List(rows.length()) { index ->
        val row = rows.getJSONObject(index)
        val groups = row.getJSONArray("groups")
        MihonRow(row.getString("id"), row.get("version"), row.getString("title"),
            row.optString("source_name"), row.optString("source"), row.optString("key"),
            row.getString("status") == "ready", row.optString("reason"), row.getBoolean("favorite"),
            List(groups.length()) { groups.getString(it) }, row.getInt("read_count"),
            row.getInt("unmatched_read_count"), row.getBoolean("can_resume"))
    }
    val ready = parsed.filter { it.ready }
    check(ready.distinctBy { it.id }.size == ready.size) { "预览含有重复作品标识，请重新选择文件。" }
    return parsed
}

internal class MihonImportSession : ViewModel() {
    var file by mutableStateOf<Uri?>(null)
        private set
    var name by mutableStateOf("")
        private set
    var busy by mutableStateOf(false)
        private set
    var error by mutableStateOf("")
        private set
    var review by mutableStateOf<List<MihonRow>?>(null)
        private set
    private var revision by mutableStateOf("")
    val canApply get() = !busy && !showingResult && revision.isNotEmpty() && selected.isNotEmpty() && options.isNotEmpty()
    var selected by mutableStateOf(emptySet<String>())
    var options by mutableStateOf(MihonOption.entries.toSet())
    var outcomes by mutableStateOf(emptyMap<String, MihonOutcome>())
        private set
    var showingResult by mutableStateOf(false)
        private set
    var unmatchedSources by mutableStateOf(emptyMap<String, String>())
        private set
    var sourceOptions by mutableStateOf(emptyMap<String, String>())
        private set
    var sourceMap by mutableStateOf(emptyMap<String, String>())
        private set
    private var retryIds: Set<String>? = null

    fun reset() {
        if (busy) return
        file = null
        name = ""
        review = null
        revision = ""
        selected = emptySet()
        options = MihonOption.entries.toSet()
        outcomes = emptyMap()
        retryIds = null
        showingResult = false
        unmatchedSources = emptyMap()
        sourceOptions = emptyMap()
        sourceMap = emptyMap()
        error = ""
    }

    private fun run(progress: suspend () -> Unit) {
        if (busy) return
        busy = true
        error = ""
        viewModelScope.launch {
            try { progress() }
            catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { error = failure.localizedMessage ?: "无法读取导入结果，请重新预览。" }
            finally { busy = false }
        }
    }

    fun choose(resolver: ContentResolver, ep: EngineEndpoint, uri: Uri) {
        if (busy) return
        reset()
        file = uri
        preview(resolver, ep)
    }

    fun preview(resolver: ContentResolver, ep: EngineEndpoint) {
        val uri = file ?: return
        if (busy) return
        if (showingResult) retryIds = outcomes.values.filter { it.status == "failed" }.mapTo(mutableSetOf()) { it.id }
        val initialSelection = if (showingResult) retryIds.orEmpty() else selected
        val previous = review.orEmpty().associateBy { it.id }
        revision = ""
        run {
            val filename = backupName(resolver, uri)
            name = filename
            val data = uploadBackup(resolver, ep, uri, filename, mappingFields())
            val candidates = withContext(Dispatchers.Default) { previewRows(data) }
            fun sourceRows(field: String): Map<String, String> {
                val array = data.optJSONArray(field) ?: return emptyMap()
                return (0 until array.length()).associate { i ->
                    val row = array.getJSONObject(i)
                    row.getString("id") to row.getString("name")
                }
            }
            unmatchedSources = sourceRows("unmatched_sources")
            sourceOptions = sourceRows("source_options")
            val rows = retryIds?.let { ids -> candidates.filter { it.id in ids } } ?: candidates
            revision = data.getString("revision")
            review = rows
            selected = rows.filter { row ->
                val old = previous[row.id]
                row.ready && row.id in initialSelection && old?.source == row.source && old.key == row.key
            }.mapTo(mutableSetOf()) { it.id }
            showingResult = false
            val missing = retryIds.orEmpty() - rows.map { it.id }.toSet()
            if (missing.isNotEmpty()) error = "这次预览中已找不到 ${missing.size} 项，请核对备份文件。"
        }
    }

    private fun mappingFields(): Map<String, String> = if (sourceMap.isEmpty()) emptyMap()
        else mapOf("source_map" to JSONObject(sourceMap).toString())

    fun bindSource(id: String, source: String, resolver: ContentResolver, ep: EngineEndpoint) {
        if (busy || id !in unmatchedSources || (source.isNotEmpty() && source !in sourceOptions)) return
        sourceMap = if (source.isEmpty()) sourceMap - id else sourceMap + (id to source)
        selected = emptySet()
        outcomes = emptyMap()
        retryIds = null
        showingResult = false
        preview(resolver, ep)
    }

    fun apply(resolver: ContentResolver, ep: EngineEndpoint) {
        val uri = file ?: return
        val rows = review.orEmpty().filter { it.ready && it.id in selected }
        if (!canApply || rows.isEmpty()) return
        val fields = mappingFields() + mapOf("revision" to revision,
            "selected" to JSONArray(rows.map { JSONObject().put("id", it.id).put("version", it.version) }).toString(),
            "options" to JSONObject().apply { MihonOption.entries.forEach { put(it.field, it in options) } }.toString())
        run {
            val results = try {
                val result = uploadBackup(resolver, ep, uri, name, fields)
                check(result.getBoolean("ok"))
                val array = result.getJSONArray("rows")
                val received = (0 until array.length()).map { i ->
                    val row = array.getJSONObject(i)
                    val status = row.getString("status")
                    check(status in setOf("imported", "unchanged", "failed")) { "无法确认导入结果，请重新预览。" }
                    MihonOutcome(row.getString("id"), row.getString("title"), status, row.getString("message"))
                }
                check(received.size == rows.size && received.map { it.id }.toSet() == rows.map { it.id }.toSet()) {
                    "返回的作品与确认范围不一致，请重新预览。"
                }
                received
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) {
                val message = failure.localizedMessage ?: "无法确认写入结果，请重新预览。"
                rows.map { MihonOutcome(it.id, it.title, "failed", message) }
            }
            outcomes = outcomes + results.associateBy { it.id }
            showingResult = true
        }
    }
}
