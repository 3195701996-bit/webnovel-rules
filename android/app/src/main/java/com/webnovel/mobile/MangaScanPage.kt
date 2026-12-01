package com.webnovel.mobile

import android.content.Context
import coil.ImageLoader
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.io.IOException
import java.util.UUID
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import okhttp3.Call
import okhttp3.Callback
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.Response
import org.json.JSONObject

/** Files belong only to the comparison, or to one applied page in the current manifest. */
internal class ScanCopies(cache: File, val slot: Int) {
    private val stem = "scan-preview-${UUID.randomUUID()}"
    val original = File(cache, "$stem.original")
    val enhanced = File(cache, "$stem.png")
    @Volatile private var discarded = false
    fun discard() {
        discarded = true
        cleanIfDiscarded()
    }
    fun cleanIfDiscarded() {
        if (!discarded) return
        original.delete()
        enhanced.delete()
    }
}

private const val PAGE_LIMIT = 48L * 1024 * 1024
private val scanClient = OkHttpClient.Builder().followRedirects(false)
    .followSslRedirects(false).callTimeout(45, TimeUnit.SECONDS).build()

private suspend fun Request.copyImageTo(file: File) = suspendCancellableCoroutine<Unit> { cont ->
    val call = scanClient.newCall(this)
    cont.invokeOnCancellation { call.cancel() }
    call.enqueue(object : Callback {
        override fun onFailure(call: Call, e: IOException) { cont.resumeWithException(e) }
        override fun onResponse(call: Call, response: Response) {
            try {
                response.use { r ->
                    val body = requireNotNull(r.body) { "图片响应为空" }
                    if (!r.isSuccessful) {
                        val message = runCatching { JSONObject(r.peekBody(4096).string()).optString("error") }.getOrNull()
                        throw IOException(message?.takeIf { it.isNotBlank() } ?: "读取失败（HTTP ${r.code}）")
                    }
                    check(body.contentType()?.type == "image") { "返回内容不是图片" }
                    check(body.contentLength() <= PAGE_LIMIT) { "单页文件过大" }
                    body.byteStream().use { input ->
                        file.outputStream().use { output ->
                            val buf = ByteArray(64 * 1024)
                            var size = 0L
                            while (true) {
                                val n = input.read(buf)
                                if (n < 0) break
                                size += n
                                check(size <= PAGE_LIMIT) { "单页文件过大" }
                                if (call.isCanceled()) throw IOException("已关闭预览")
                                output.write(buf, 0, n)
                            }
                        }
                    }
                }
                cont.resume(Unit)
            } catch (e: Exception) {
                cont.resumeWithException(e)
            } finally {
                if (call.isCanceled()) file.delete()
            }
        }
    })
}

@OptIn(coil.annotation.ExperimentalCoilApi::class)
internal suspend fun readScanOriginal(ep: EngineEndpoint, loader: ImageLoader, displayUrl: String,
                                      localUrl: String, file: File) = withContext(Dispatchers.IO) {
    loader.diskCache?.openSnapshot(displayUrl)?.use { snapshot ->
        val cached = snapshot.data.toFile()
        check(cached.length() <= PAGE_LIMIT) { "单页文件过大" }
        cached.inputStream().use { input -> file.outputStream().use { input.copyTo(it) } }
        return@withContext
    }
    // CDN entries are fetched through the engine's page handler. Tokens stay on loopback.
    require(localUrl.startsWith(ep.imageOrigin + "/api/manga/"))
    Request.Builder().url(localUrl).header("X-Mobile-Token", ep.token).build().copyImageTo(file)
}

internal suspend fun enhanceScan(ep: EngineEndpoint, copies: ScanCopies) = withContext(Dispatchers.IO) {
    val header = ByteArray(12)
    copies.original.inputStream().use { it.read(header) }
    val type = when {
        header.take(8).toByteArray().contentEquals(byteArrayOf(-119,80,78,71,13,10,26,10)) -> "image/png"
        header[0] == (-1).toByte() && header[1] == (-40).toByte() -> "image/jpeg"
        String(header, 0, 4, Charsets.US_ASCII) == "RIFF" &&
            String(header, 8, 4, Charsets.US_ASCII) == "WEBP" -> "image/webp"
        else -> throw IOException("此页格式暂不支持增强，可继续看原画")
    }
    Request.Builder().url(ep.origin + "/api/manga/scan-enhancement")
        .header("X-Mobile-Token", ep.token).post(copies.original.asRequestBody(type.toMediaType()))
        .build().copyImageTo(copies.enhanced)
}

internal suspend fun copyOfflineScan(file: File, out: File) = withContext(Dispatchers.IO) {
    require(file.length() in 1..PAGE_LIMIT) { "原页为空或过大" }
    file.inputStream().use { input -> out.outputStream().use { input.copyTo(it) } }
    Unit
}

private val offlineScanLock = Mutex()

internal suspend fun enhanceOfflineScan(ctx: Context, copies: ScanCopies) =
    withContext(Dispatchers.IO) {
        offlineScanLock.withLock {
            synchronized(Python::class.java) {
                if (!Python.isStarted()) Python.start(AndroidPlatform(ctx.applicationContext))
            }
            Python.getInstance().getModule("android_scan_preview")
                .callAttr("enhance", copies.original.path, copies.enhanced.path)
            Unit
        }
    }
