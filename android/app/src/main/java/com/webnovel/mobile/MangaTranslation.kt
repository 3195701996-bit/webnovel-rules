package com.webnovel.mobile

import android.annotation.SuppressLint
import android.content.Context
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.chaquo.python.Python
import java.io.File
import java.io.InputStream
import java.util.zip.ZipInputStream
import org.json.JSONArray
import org.json.JSONObject

private const val ORIGIN = "https://manga-translation.invalid"
private val resources = mapOf(
    "/static/manga-translation/index.html" to "text/html",
    "/static/manga-translation/page.css" to "text/css",
    "/static/manga-translation/page.js" to "text/javascript",
    "/static/js/local_translation.js" to "text/javascript",
    "/static/vendor/bergamot/worker/translator-worker.js" to "text/javascript",
    "/static/vendor/bergamot/worker/bergamot-translator-worker.js" to "text/javascript",
    "/static/vendor/bergamot/worker/bergamot-translator-worker.wasm" to "application/wasm",
)

private fun packaged(context: Context, name: String): InputStream? {
    val stream = ZipInputStream(context.assets.open("chaquopy/app.imy").buffered())
    try {
        while (true) {
            val entry = stream.nextEntry ?: break
            if (entry.name == name) return stream
        }
    } catch (e: Exception) { stream.close(); throw e }
    stream.close()
    return null
}

// Only this view owns the bitmap and the OCR boxes. No local files or JS/native bridge are exposed.
private class DialogueResources(context: Context, val page: DialoguePage, number: Int, vertical: Boolean) : WebViewClient() {
    val app = context.applicationContext
    val data = File(app.filesDir, "runtime").absolutePath
    val py = Python.getInstance()
    private val packs by lazy { py.getModule("engine.translation_packs") }
    val input = JSONObject().put("number", number)
        .put("source", if (vertical || page.lines.count { it.language == "zh" } > page.lines.size / 2) "zh" else "en")
        .put("items", JSONArray(page.lines.map {
            JSONObject().put("text", it.text).put("x", it.x.toDouble()).put("y", it.y.toDouble())
                .put("w", it.w.toDouble()).put("h", it.h.toDouble())
        })).toString()

    private fun reply(type: String, body: InputStream, code: Int = 200) =
        WebResourceResponse(type, if (type.startsWith("text/") || type == "application/json") "UTF-8" else null,
            code, if (code == 200) "OK" else "Unavailable", mapOf("Cache-Control" to "no-store"), body)
    private fun error(code: Int) = reply("application/json",
        """{"error":"本地资源不可用，请检查语言包或重试"}""".byteInputStream(), code)

    override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true
    override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
        val uri = request.url
        if (uri.scheme != "https" || uri.encodedAuthority != "manga-translation.invalid" || uri.encodedQuery != null) return error(404)
        val path = uri.encodedPath ?: return error(404)
        return try {
            if (request.method == "GET") {
                resources[path]?.let { mime -> return reply(mime, packaged(app, path.drop(1)) ?: return error(404)) }
                when (path) {
                    "/static/manga-translation/input.json" -> return reply("application/json", input.byteInputStream())
                    "/static/manga-translation/page.png" -> return reply("image/png", page.png.inputStream())
                    "/api/translation-models" -> {
                        val json = py.getModule("json").callAttr("dumps", packs.callAttr("inventory", data))
                        return reply("application/json", json.toString().byteInputStream())
                    }
                }
            }
            val parts = uri.pathSegments
            if (parts.size != 4 || parts.take(2) != listOf("api", "translation-models")) return error(404)
            if (request.method == "POST" && parts[3] == "install") {
                packs.callAttr("install", data, parts[2])
                return reply("application/json", """{"ok":true}""".byteInputStream())
            }
            if (request.method != "GET") return error(404)
            val file = packs.callAttr("verified_path", data, parts[2], parts[3]).toString()
            if (file.isEmpty()) error(404) else reply("application/octet-stream", File(file).inputStream())
        } catch (_: Exception) { error(503) }
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
internal fun MangaTranslationDialog(page: DialoguePage, number: Int, vertical: Boolean, close: () -> Unit) {
    Dialog(onDismissRequest = close, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize()) {
            Column {
                TextButton(onClick = close) { Text("返回对白") }
                AndroidView(factory = { context ->
                    WebView(context).apply {
                        settings.javaScriptEnabled = true
                        settings.cacheMode = android.webkit.WebSettings.LOAD_NO_CACHE
                        settings.allowFileAccess = false
                        settings.allowContentAccess = false
                        webViewClient = DialogueResources(context, page, number, vertical)
                        loadUrl("$ORIGIN/static/manga-translation/index.html")
                    }
                }, onRelease = { it.stopLoading(); it.destroy() }, modifier = Modifier.fillMaxSize())
            }
        }
    }
}
