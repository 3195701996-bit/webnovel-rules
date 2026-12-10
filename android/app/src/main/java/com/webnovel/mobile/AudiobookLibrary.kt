package com.webnovel.mobile

import android.content.ContentResolver
import android.net.Uri
import android.provider.OpenableColumns
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okio.BufferedSink
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

internal data class AudioChapter(val title: String, val start: Long, val end: Long)
internal data class AudioClip(val track: Int, val start: Long, val begin: Long, val end: Long)
internal data class AudioHeading(val title: String, val level: Int, val start: Long?, val error: String, val breadcrumb: String)
internal data class Audiobook(val id: String, val title: String, val filename: String, val format: String,
                              val duration: Long, val chapters: List<AudioChapter>, val position: Long,
                              val speed: Float, val revision: Long, val clips: List<AudioClip> = emptyList(),
                              val headings: List<AudioHeading> = emptyList()) {
    companion object {
        fun parse(value: JSONObject): Audiobook {
            val id = value.getString("id")
            require(id.matches(Regex("[0-9a-f]{64}"))) { "有声书身份无效" }
            val chapters = value.getJSONArray("chapters")
            val clips = value.optJSONArray("segments")
            val headings = value.optJSONArray("navigation")
            return Audiobook(id, value.getString("title"), value.getString("filename"), value.getString("format"),
                value.getLong("duration_ms"), List(chapters.length()) { index ->
                    val row = chapters.getJSONObject(index)
                    AudioChapter(row.getString("title"), row.getLong("start_ms"), row.getLong("end_ms"))
                }, value.getLong("position_ms"), value.getDouble("speed").toFloat(), value.getLong("revision"),
                List(clips?.length() ?: 0) { i ->
                    val c = requireNotNull(clips).getJSONObject(i)
                    AudioClip(c.getInt("track"), c.getLong("start_ms"), c.getLong("begin_ms"), c.getLong("end_ms"))
                }, List(headings?.length() ?: 0) { i ->
                    val h = requireNotNull(headings).getJSONObject(i)
                    AudioHeading(h.getString("title"), h.getInt("level"), h.optLong("start_ms", -1).takeIf { it >= 0 }, h.optString("error"), h.optString("breadcrumb"))
                })
        }
    }
}

internal fun audioTime(ms: Long): String {
    val seconds = ms.coerceAtLeast(0) / 1000
    return if (seconds >= 3600) "%d:%02d:%02d".format(seconds / 3600, seconds / 60 % 60, seconds % 60)
        else "%d:%02d".format(seconds / 60, seconds % 60)
}

private val audioUploader = OkHttpClient.Builder().followRedirects(false).retryOnConnectionFailure(false)
    .writeTimeout(120, TimeUnit.SECONDS).readTimeout(300, TimeUnit.SECONDS).build()
private const val MAX_AUDIO = 2L * 1024 * 1024 * 1024

internal suspend fun previewAudio(resolver: ContentResolver, ep: EngineEndpoint, uri: Uri): JSONObject =
    withContext(Dispatchers.IO) {
        require(uri.scheme == ContentResolver.SCHEME_CONTENT) { "请通过系统文件选择器打开有声书。" }
        val (name, size) = resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE),
            null, null, null)?.use { cursor ->
            check(cursor.moveToFirst()) { "所选文件已移除。" }
            cursor.getString(0).orEmpty() to if (cursor.isNull(1)) -1L else cursor.getLong(1)
        } ?: error("无法读取文件信息。")
        require(name.endsWith(".mp3", true) || name.endsWith(".m4b", true) || name.endsWith(".zip", true)) { "请选择 MP3、M4B 或 DAISY ZIP。" }
        require(size <= MAX_AUDIO) { "有声书超过 2 GiB 上限。" }
        val job = currentCoroutineContext()
        val body = object : RequestBody() {
            override fun contentType() = "application/octet-stream".toMediaType()
            override fun contentLength() = size
            override fun writeTo(sink: BufferedSink) {
                val input = resolver.openInputStream(uri) ?: throw IOException("无法打开所选文件。")
                input.use {
                    val buffer = ByteArray(65536)
                    var total = 0L
                    while (true) {
                        job.ensureActive()
                        val count = it.read(buffer)
                        if (count < 0) break
                        total += count
                        require(total <= MAX_AUDIO) { "有声书超过 2 GiB 上限。" }
                        sink.write(buffer, 0, count)
                    }
                }
            }
        }
        val form = MultipartBody.Builder().setType(MultipartBody.FORM).addFormDataPart("file", name, body).build()
        val request = Request.Builder().url(ep.origin + "/api/audiobooks/preview").header("X-Mobile-Token", ep.token)
            .post(form).build()
        audioUploader.newCall(request).execute().use { response -> HttpText(response.code, response.body?.string().orEmpty()).parsed() }
    }

internal suspend fun confirmAudioImport(gateway: EngineGateway, ep: EngineEndpoint, token: String): Audiobook {
    val data = gateway.httpPost(ep.port, "/api/audiobooks/import", JSONObject().put("token", token).toString()).parsed()
    return Audiobook.parse(data.getJSONObject("book"))
}

internal suspend fun loadAudiobooks(gateway: EngineGateway, ep: EngineEndpoint): List<Audiobook> {
    val rows = gateway.httpText(ep.port, "/api/audiobooks").parsed().getJSONArray("books")
    return List(rows.length()) { Audiobook.parse(rows.getJSONObject(it)) }
}
