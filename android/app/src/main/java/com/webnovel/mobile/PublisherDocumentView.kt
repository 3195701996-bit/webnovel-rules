package com.webnovel.mobile

import android.annotation.SuppressLint
import android.content.Context
import android.net.Uri
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebView
import android.webkit.WebViewClient
import java.io.FilterInputStream
import java.net.HttpURLConnection
import java.net.URL

private const val ORIGIN = "https://publisher.invalid"
private val illustrationName = Regex("[0-9a-f]{64}\\.(png|jpg|gif|webp)")

/** Only the native HTTP client sees the engine credential. The document can load this edition's raster assets. */
@SuppressLint("SetJavaScriptEnabled")
internal fun publisherDocumentView(ctx: Context, ep: EngineEndpoint, bookKey: String,
                                  follow: (Uri) -> Unit, ready: (WebView) -> Unit): WebView {
    val assetRoute = listOf("api", "books", bookKey, "assets")
    return WebView(ctx).apply {
        settings.javaScriptEnabled = true
        settings.allowFileAccess = false
        settings.allowContentAccess = false
        settings.domStorageEnabled = false
        settings.cacheMode = android.webkit.WebSettings.LOAD_NO_CACHE
        webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                val url = request.url
                if (request.isForMainFrame && url.scheme == "https" && url.encodedAuthority == "publisher.invalid" &&
                    url.encodedPath in setOf("/follow", "/narrate")) follow(url)
                return true
            }
            override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse {
                val url = request.url
                fun blocked() = WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", emptyMap(), null)
                if (request.method != "GET" || url.scheme != "https" || url.encodedAuthority != "publisher.invalid" ||
                    url.encodedQuery != null) return blocked()
                val path = url.encodedPath ?: return blocked()
                when (path) {
                    "/layout" -> return WebResourceResponse("text/html", "UTF-8", ctx.resources.openRawResource(R.raw.publisher_document_html))
                    "/reader.js" -> return WebResourceResponse("text/javascript", "UTF-8", ctx.resources.openRawResource(R.raw.publisher_document_js))
                }
                val segments = url.pathSegments
                if (segments.size != 5 || segments.take(4) != assetRoute || !illustrationName.matches(segments.last())) return blocked()
                val connection = URL(ep.origin + path).openConnection() as HttpURLConnection
                return try {
                    connection.instanceFollowRedirects = false
                    connection.connectTimeout = 5_000
                    connection.readTimeout = 15_000
                    connection.setRequestProperty("X-Mobile-Token", ep.token)
                    if (connection.responseCode != 200) {
                        connection.disconnect()
                        blocked()
                    } else {
                        val stream = object : FilterInputStream(connection.inputStream) {
                            override fun close() { try { super.close() } finally { connection.disconnect() } }
                        }
                        WebResourceResponse(connection.contentType, null, stream)
                    }
                } catch (_: java.io.IOException) {
                    connection.disconnect()
                    blocked()
                }
            }
            override fun onPageFinished(view: WebView, url: String) {
                if (url == "$ORIGIN/layout") ready(view)
            }
        }
        loadUrl("$ORIGIN/layout")
    }
}
