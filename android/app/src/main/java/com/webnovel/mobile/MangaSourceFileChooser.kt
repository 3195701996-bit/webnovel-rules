package com.webnovel.mobile

import android.net.Uri
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebView
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember

/** Give only the local package management page access to a single user-selected document. */
@Composable
internal fun rememberMangaSourceFileChooser(origin: String): WebChromeClient {
    class Selection(val page: WebView, val path: String?, val callback: ValueCallback<Array<Uri>>)
    class Pending { var selection: Selection? = null }
    val pending = remember(origin) { Pending() }
    val endpoint = Uri.parse(origin)
    fun packagePage(view: WebView): Boolean {
        val uri = view.url?.let(Uri::parse) ?: return false
        return uri.scheme == endpoint.scheme && uri.encodedAuthority == endpoint.encodedAuthority &&
            uri.path in setOf("/manga-source-packages", "/settings/reading-sync")
    }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        val selection = pending.selection
        pending.selection = null
        if (selection != null) {
            val selected = uri?.takeIf { it.scheme == "content" && packagePage(selection.page) && selection.page.url?.let(Uri::parse)?.path == selection.path }
            selection.callback.onReceiveValue(selected?.let { arrayOf(it) })
        }
    }
    DisposableEffect(pending) {
        onDispose {
            pending.selection?.callback?.onReceiveValue(null)
            pending.selection = null
        }
    }
    return remember(pending, launcher) {
        object : WebChromeClient() {
            override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>,
                                           params: FileChooserParams): Boolean {
                if (!packagePage(view) || params.mode != FileChooserParams.MODE_OPEN) return false
                if (pending.selection != null) {
                    callback.onReceiveValue(null)
                    return true
                }
                pending.selection = Selection(view, view.url?.let(Uri::parse)?.path, callback)
                try {
                    launcher.launch(if (pending.selection?.path == "/settings/reading-sync") arrayOf("*/*")
                                    else arrayOf("application/json", "text/plain", "application/octet-stream"))
                } catch (_: android.content.ActivityNotFoundException) {
                    pending.selection = null
                    callback.onReceiveValue(null)
                }
                return true
            }
        }
    }
}
