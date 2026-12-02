package com.webnovel.mobile

import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties

@Composable
internal fun ReaderMailDialog(path: String, close: () -> Unit) {
    val ctx = LocalContext.current.applicationContext
    val gateway = remember(ctx) { EngineGateway(ctx) }
    DisposableEffect(gateway) { onDispose { gateway.close() } }
    var page by remember(path) { mutableStateOf<String?>(null) }
    var error by remember(path) { mutableStateOf(false) }
    LaunchedEffect(path) {
        val ep = (gateway.connect() as? EngineState.Ready)?.endpoint
        if (ep != null && gateway.installCookie(ep)) page = ep.origin + path else error = true
    }
    Dialog(onDismissRequest = close, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize()) {
            Column {
                TextButton(onClick = close) { Text("返回导出") }
                val url = page
                if (url != null) AndroidView(factory = { context ->
                    WebView(context).apply {
                        settings.allowFileAccess = false
                        settings.allowContentAccess = false
                        val allowed = android.net.Uri.parse(url)
                        webViewClient = object : WebViewClient() {
                            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                                val uri = request.url
                                return uri.scheme != allowed.scheme || uri.authority != allowed.authority || uri.path != allowed.path
                            }
                        }
                        loadUrl(url)
                    }
                }, onRelease = { it.stopLoading(); it.destroy() }, modifier = Modifier.fillMaxSize())
                else if (error) Text("无法连接本机引擎，请返回重试。") else CircularProgressIndicator()
            }
        }
    }
}
