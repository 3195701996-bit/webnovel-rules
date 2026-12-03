package com.webnovel.mobile

import android.annotation.SuppressLint
import android.net.Uri
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties

internal fun translationFragment(book: String, source: ChapterContent, paragraph: Int, privateReading: Boolean): String =
    Uri.Builder().appendQueryParameter("key", book).appendQueryParameter("url", source.url)
        .appendQueryParameter("revision", source.revision).appendQueryParameter("paragraph", paragraph.toString())
        .appendQueryParameter("private", if (privateReading) "1" else "0").build().encodedQuery.orEmpty()

@SuppressLint("SetJavaScriptEnabled")
@Composable
internal fun NovelTranslation(gateway: EngineGateway, ep: EngineEndpoint, fragment: String, close: () -> Unit) {
    var ready by remember(ep) { mutableStateOf<Boolean?>(null) }
    LaunchedEffect(ep) { ready = gateway.installCookie(ep) }
    Dialog(onDismissRequest = close, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize()) {
            Column {
                TextButton(onClick = close) { Text("返回原文") }
                when (ready) {
                    null -> CircularProgressIndicator()
                    false -> Text("本机阅读服务连接失败，请返回后重试。")
                    true -> AndroidView(factory = { context ->
                        WebView(context).apply {
                            settings.javaScriptEnabled = true
                            settings.domStorageEnabled = true
                            settings.allowFileAccess = false
                            settings.allowContentAccess = false
                            webViewClient = object : WebViewClient() {
                                override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = true
                            }
                            loadUrl(ep.origin + "/paragraph-translation#" + fragment)
                        }
                    }, onRelease = { it.stopLoading(); it.destroy() }, modifier = Modifier.fillMaxSize())
                }
            }
        }
    }
}
