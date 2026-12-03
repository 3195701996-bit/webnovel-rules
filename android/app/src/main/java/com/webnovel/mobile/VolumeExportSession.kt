package com.webnovel.mobile

import android.app.Application
import android.net.Uri
import androidx.compose.runtime.*
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.util.zip.ZipFile

internal data class ExportVolume(val id: String, val label: String, val chapters: List<String>,
    val pages: Int, val missing: Int)

internal data class VolumeReview(val revision: String, val body: String, val rows: List<String>,
    val ready: Boolean, val filename: String, val fileCount: Int)

private fun JSONArray.indices() = 0 until length()
private fun HttpText.volumeJson(): JSONObject {
    if (!ok) throw ExportHttpException(code, EngineData.httpErrorMessage(body).ifBlank { "HTTP $code" })
    return JSONObject(body)
}

internal class VolumeExportSession(app: Application) : AndroidViewModel(app) {
    private val gateway = EngineGateway(app)
    private lateinit var path: String
    private var version = ""
    private var bookKey: String? = null
    val novel get() = bookKey != null
    var volumes by mutableStateOf(emptyList<ExportVolume>())
        private set
    var formats by mutableStateOf(emptyMap<String, String>())
        private set
    var selected by mutableStateOf(emptySet<String>())
        private set
    var outputs by mutableStateOf(emptySet<String>())
        private set
    var clean by mutableStateOf(true)
    var omit by mutableStateOf(false)
    var keepMissing by mutableStateOf(false)
    var vertical by mutableStateOf(false)
    var review by mutableStateOf<VolumeReview?>(null)
        private set
    var message by mutableStateOf("")
        private set
    var busy by mutableStateOf(false)
        private set
    var picking by mutableStateOf(false)
        private set

    fun initialize(apiPath: String, novelKey: String?) {
        if (::path.isInitialized) return
        path = apiPath
        bookKey = novelKey
        reload()
    }

    private suspend fun endpoint() = (gateway.connect() as? EngineState.Ready)?.endpoint
        ?: error("本机引擎未就绪，请重试。")

    private fun operate(label: String, action: suspend () -> Unit) {
        if (busy || picking) return
        busy = true
        message = label
        viewModelScope.launch {
            try { action() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) {
                if (e is ExportHttpException && e.code == 409) {
                    version = ""
                    review = null
                    volumes = emptyList()
                }
                message = e.localizedMessage ?: "导出失败，请重试。"
            } finally { busy = false }
        }
    }

    fun reload() = operate("正在读取本地卷册…") {
        val data = gateway.httpText(endpoint().port, path).volumeJson()
        val entries = data.getJSONArray("volumes")
        val scopes = entries.indices().map { i ->
            val v = entries.getJSONObject(i)
            val names = v.getJSONArray("chapters")
            val chapters = names.indices().map { j ->
                if (novel) "第${v.getInt("start") + j}项 · ${names.getString(j)}"
                else names.getJSONObject(j).let { ch ->
                    "${ch.getString("name")} · ${ch.getString("id")}" + if (ch.getBoolean("available")) "" else "（缺少下载）"
                }
            }
            ExportVolume(v.getString("id"), v.getString("label"), chapters, v.optInt("pages"), v.optInt("missing"))
        }
        formats = if (novel) linkedMapOf("txt" to "TXT", "epub" to "EPUB") else {
            val supported = data.getJSONObject("formats")
            supported.keys().asSequence().associateWith { supported.getString(it) }
        }
        selected = selected.intersect(scopes.filter { it.missing == 0 }.map { it.id }.toSet())
        outputs = outputs.intersect(formats.keys)
        version = data.getString(if (novel) "catalog" else "revision")
        volumes = scopes
        message = if (scopes.isEmpty()) "本地目录没有可导出的卷册。" else ""
    }

    fun toggleVolume(id: String) { selected = if (id in selected) selected - id else selected + id }
    fun toggleFormat(id: String) { outputs = if (id in outputs) outputs - id else outputs + id }
    fun edit() { if (!busy && !picking) { review = null; message = "" } }

    fun preview(title: String) = operate("正在核对所选范围…") {
        val body = JSONObject().put("volumes", JSONArray(selected.toList())).put("formats", JSONArray(outputs.toList()))
        val count = selected.size * outputs.size
        val scopeNames = volumes.mapIndexed { i, v -> v.id to "${i + 1}. ${v.label}" }.toMap()
        var partial = false
        if (novel) {
            body.put("catalog", version).put("clean", clean).put("omit_promotions", omit)
                .put("vertical", vertical && "epub" in outputs).put("keep_missing", keepMissing)
            val result = gateway.httpPost(endpoint().port, bookPath(checkNotNull(bookKey), "/volume-export/preview"),
                body.toString()).volumeJson()
            val files = result.getJSONArray("files")
            check(files.length() == count) { "预览文件数量与选择不符，请重试。" }
            val rows = buildList {
                for (i in files.indices()) {
                    val f = files.getJSONObject(i)
                    val label = scopeNames.getValue(f.getString("volume"))
                    add("$label · ${f.getString("format").uppercase()} · ${f.getInt("exported_count")} 章")
                    add(f.editionCounts(keepMissing).label)
                    if (f.getJSONArray("missing").length() > 0) partial = true
                    for ((key, detail) in listOf("missing" to "缺正文", "omitted" to "已略过", "auto_retained" to "保留原文")) {
                        val chapters = f.optJSONArray(key) ?: continue
                        for (j in chapters.indices()) {
                            val chapter = chapters.getJSONObject(j)
                            val status = if (key == "missing") chapter.missingLabel(keepMissing) else detail
                            add("$status · 第${chapter.getInt("source_index")}项 ${chapter.getString("name")}")
                        }
                    }
                }
            }
            review = VolumeReview(result.getString("revision"), body.toString(), rows, result.getBoolean("ready"),
                result.getString("filename"), count)
        } else {
            val rows = volumes.filter { it.id in selected }.flatMap { v ->
                outputs.map { "${scopeNames.getValue(v.id)} · ${formats.getValue(it)} · ${v.chapters.size} 章 · ${v.pages} 页" }
            }
            review = VolumeReview(version, body.toString(), rows, true, Export.safeFileName(title, "漫画") + "-分卷.zip", count)
        }
        message = when {
            review?.ready != true -> "有卷册没有可导出的正文，请调整范围。"
            partial -> "部分导出，缺正文的章节已列在相应文件下。"
            else -> ""
        }
    }

    fun startPicker() { picking = true }
    fun cancelPicker(reason: String = "已取消保存，可重新选择位置。") { picking = false; message = reason }

    fun save(uri: Uri?) {
        if (!picking) return
        if (uri == null) { cancelPicker(); return }
        picking = false
        val checked = review ?: return
        operate("正在生成并保存组合包…") {
            val ep = endpoint()
            val size = withContext(Dispatchers.IO) { writePackage(ep, checked, uri) }
            review = null
            message = "已保存 ${checked.fileCount} 个分卷文件 · ${Export.human(size)}"
        }
    }

    private fun writePackage(ep: EngineEndpoint, checked: VolumeReview, uri: Uri): Long {
        val ctx = getApplication<Application>()
        val c = Export.openLocalGet(ep.port, ep.token, path, 600_000)
        val tmp = File.createTempFile("volume-export-", ".zip", ctx.cacheDir)
        try {
            val bytes = JSONObject(checked.body).put("revision", checked.revision).toString().toByteArray()
            c.instanceFollowRedirects = false
            c.requestMethod = "POST"
            c.doOutput = true
            c.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            c.setFixedLengthStreamingMode(bytes.size)
            c.outputStream.use { it.write(bytes) }
            val code = c.responseCode
            if (code != 200) throw ExportHttpException(code, c.errorStream?.bufferedReader()?.use {
                EngineData.httpErrorMessage(it.readText())
            } ?: "导出失败 HTTP $code")
            check(c.contentType?.substringBefore(';') == "application/zip" &&
                (!novel || c.getHeaderField("X-Export-Revision") == checked.revision)) { "成品与预览不符，请重新核对。" }
            val size = c.inputStream.use { input -> tmp.outputStream().use { input.copyTo(it) } }
            check(size > 0 && size == c.getHeaderField("Content-Length")?.toLongOrNull()) { "成品传输中断，请重新导出。" }
            ZipFile(tmp).use { check(it.size() == checked.fileCount) { "组合包文件数与预览不符。" } }
            val out = ctx.contentResolver.openOutputStream(uri, "wt") ?: throw IOException("所选位置无法写入。")
            out.use { stream -> tmp.inputStream().use { it.copyTo(stream) } }
            return size
        } finally { c.disconnect(); tmp.delete() }
    }

    override fun onCleared() { gateway.close() }
}
