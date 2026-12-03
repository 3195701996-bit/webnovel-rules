package com.webnovel.mobile

import android.annotation.SuppressLint
import android.net.Uri
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties

/** The paired reader uses the same exact text, clock and editor as the desktop reader. */
@SuppressLint("SetJavaScriptEnabled")
@Composable
internal fun NovelAudioPair(gateway: EngineGateway, ep: EngineEndpoint, book: String, url: String, revision: String, close: () -> Unit) {
    val page = remember(ep.origin, book, url, revision) {
        Uri.parse(ep.origin).buildUpon().path("/novel-audio-pair").appendQueryParameter("key", book)
            .appendQueryParameter("chapter_url", url).appendQueryParameter("revision", revision)
            .appendQueryParameter("mobile", "1").build().toString()
    }
    var allowed by remember(page) { mutableStateOf<Boolean?>(null) }
    LaunchedEffect(page) { allowed = gateway.installCookie(ep) }
    var selection by remember { mutableStateOf<ValueCallback<Array<Uri>>?>(null) }
    val chooser = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        selection?.onReceiveValue(uri?.takeIf { it.scheme == "content" }?.let { arrayOf(it) })
        selection = null
    }
    Dialog(onDismissRequest = close, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize()) {
            Column {
                TextButton(onClick = close) { Text("返回本章") }
                when (allowed) {
                    null -> CircularProgressIndicator()
                    false -> Text("本机阅读服务连接失败，请返回后重试。")
                    true -> AndroidView(factory = { context ->
                        WebView(context).apply {
                            settings.javaScriptEnabled = true
                            settings.allowFileAccess = false
                            settings.allowContentAccess = false
                            webViewClient = object : WebViewClient() {
                                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true
                            }
                            webChromeClient = object : WebChromeClient() {
                                override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>,
                                                               params: FileChooserParams): Boolean {
                                    if (view.url != page || params.mode != FileChooserParams.MODE_OPEN) return false
                                    if (selection != null) { callback.onReceiveValue(null); return true }
                                    selection = callback
                                    val vtt = params.acceptTypes.any { it.contains("vtt") }
                                    val types = if (params.acceptTypes.any { it.contains("json") }) arrayOf("application/json", "text/plain", "application/octet-stream")
                                        else if (vtt) arrayOf("text/vtt", "text/plain", "application/octet-stream")
                                        else arrayOf("audio/*", "video/mp4", "application/octet-stream")
                                    try { chooser.launch(types) } catch (_: android.content.ActivityNotFoundException) {
                                        selection = null
                                        callback.onReceiveValue(null)
                                    }
                                    return true
                                }
                            }
                            loadUrl(page)
                        }
                    }, onRelease = { view ->
                        selection?.onReceiveValue(null)
                        selection = null
                        view.stopLoading()
                        view.destroy()
                    }, modifier = Modifier.fillMaxSize())
                }
            }
        }
    }
}
