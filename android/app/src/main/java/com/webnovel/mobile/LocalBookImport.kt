package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

@Composable
internal fun LocalBookImportButton(endpoint: EngineEndpoint, gateway: EngineGateway, onImported: (Dest) -> Unit,
                                  refreshShelf: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) scope.launch {
            busy = true
            message = ""
            try {
                onImported(importDocument(context, endpoint, uri))
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                message = error.message ?: "无法读取文件"
            } finally {
                busy = false
            }
        }
    }
    Column {
        OutlinedButton(onClick = { picker.launch(arrayOf("application/pdf", "text/plain", "application/epub+zip", "application/vnd.comicbook+zip",
            "application/x-cbz", "application/vnd.comicbook-rar", "application/x-cbr", "application/vnd.rar",
            "application/x-rar", "application/x-rar-compressed", "application/rar", "application/zip", "application/octet-stream")) }, enabled = !busy) {
            Text(if (busy) "正在导入…" else "导入 TXT、EPUB 或 CBZ / CBR、PDF")
        }
        Text("CBR 会生成本地 CBZ 阅读副本。")
        LicensedBookButton()
        MediaFolderEntry(context, endpoint, gateway, onImported, refreshShelf)
        OpdsCatalogButton(gateway, endpoint, onImported)
        BookTransferButton(gateway, endpoint, onImported = onImported)
        if (message.isNotEmpty()) Text("导入失败：$message")
    }
}

internal suspend fun importDocument(context: Context, endpoint: EngineEndpoint, uri: Uri): Dest =
    withContext(Dispatchers.IO) {
        val resolver = context.contentResolver
        val displayName = resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use {
            if (it.moveToFirst()) it.getString(0) else null
        } ?: throw IOException("文件提供方未返回文件名")
        importNamedDocument(context, endpoint, uri, displayName)
    }

// Providers may append the extension associated with the container MIME type.
internal fun localImportName(displayName: String): String {
    val unwrapped = displayName.substringBeforeLast('.', displayName)
    val zipAlias = displayName.endsWith(".zip", ignoreCase = true) &&
        (unwrapped.endsWith(".cbz", ignoreCase = true) || unwrapped.endsWith(".epub", ignoreCase = true))
    val rarAlias = displayName.endsWith(".rar", ignoreCase = true) && unwrapped.endsWith(".cbr", ignoreCase = true)
    return if (zipAlias || rarAlias) unwrapped else displayName
}

internal suspend fun importNamedDocument(context: Context, endpoint: EngineEndpoint, uri: Uri, displayName: String): Dest {
    val name = localImportName(displayName)
    val isComic = name.endsWith(".cbz", ignoreCase = true) || name.endsWith(".cbr", ignoreCase = true)
    val collection = if (isComic) "manga" else "books"
    val data = uploadDocument(context, endpoint, uri, "/api/$collection/import?filename=${Uri.encode(name)}")
    if (!data.optBoolean("ok")) throw IOException(data.optString("error", "导入失败"))
    val key = data.getString("key")
    return if (isComic) Dest.MangaDetail(data.getString("source"), key, localCatalog = true) else Dest.Detail(key)
}

internal suspend fun uploadDocument(context: Context, endpoint: EngineEndpoint, uri: Uri, path: String): JSONObject =
    withContext(Dispatchers.IO) {
        val resolver = context.contentResolver
        val url = URL("http://127.0.0.1:${endpoint.port}$path")
        val connection = url.openConnection() as HttpURLConnection
        try {
            connection.instanceFollowRedirects = false
            connection.connectTimeout = 8000
            connection.readTimeout = if (path.startsWith("/api/transfer/")) 600_000 else 120_000
            connection.requestMethod = "POST"
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/octet-stream")
            connection.setRequestProperty("X-Mobile-Token", endpoint.token)
            connection.setChunkedStreamingMode(64 * 1024)
            val input = resolver.openInputStream(uri) ?: throw IOException("无法打开文件")
            input.use { source -> connection.outputStream.use { sink -> source.copyTo(sink, 64 * 1024) } }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val data = stream?.bufferedReader(Charsets.UTF_8)?.use { JSONObject(it.readText()) }
            if (code !in 200..299 || data == null || data.opt("ok") == false) {
                throw IOException(data?.optString("error") ?: "HTTP $code")
            }
            data
        } finally {
            connection.disconnect()
        }
    }
