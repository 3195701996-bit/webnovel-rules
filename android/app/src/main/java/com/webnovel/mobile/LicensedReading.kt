package com.webnovel.mobile

import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private const val epubType = "application/epub+zip"
private val readers = mapOf("org.geometerplus.zlibrary.ui.android" to "FBReader", "com.aldiko.android" to "Cantook")
private object LocalEpubPicker : ActivityResultContracts.OpenDocument() {
    override fun createIntent(context: Context, input: Array<String>): Intent =
        super.createIntent(context, input).putExtra(Intent.EXTRA_LOCAL_ONLY, true)
}

internal fun licensedBookIntent(context: Context, uri: Uri, pkg: String): Intent? {
    if (pkg !in readers || uri.scheme != "content") return null
    val view = Intent(Intent.ACTION_VIEW).setDataAndType(uri, epubType)
    val send = Intent(Intent.ACTION_SEND).setType(epubType).putExtra(Intent.EXTRA_STREAM, uri)
    return listOf(view, send).firstOrNull { intent ->
        intent.setPackage(pkg)
        intent.resolveActivity(context.packageManager) != null
    }?.apply {
        clipData = ClipData.newRawUri("EPUB", uri)
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
}

internal fun licensedBookPreflight(context: Context, uri: Uri): String {
    if (uri.scheme != "content") return "请选择本机文件。"
    return context.contentResolver.openFileDescriptor(uri, "r")?.use { file ->
        synchronized(Python::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
        }
        Python.getInstance().getModule("engine.licensed_epub")
            .callAttr("preflight", file.fd).toString()
    } ?: "请先把 EPUB 保存到本机再选择。"
}

@Composable
internal fun LicensedBookButton() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var message by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var selected by remember { mutableStateOf<Uri?>(null) }
    val picker = rememberLauncherForActivityResult(LocalEpubPicker) { uri ->
        if (uri != null) scope.launch {
            busy = true
            message = ""
            try {
                message = withContext(Dispatchers.IO) { licensedBookPreflight(context, uri) }
                if (message.isEmpty()) selected = uri
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                message = "无法检查这份文件，请选择本机保存的完整 EPUB。"
            } finally {
                busy = false
            }
        }
    }
    Column {
        OutlinedButton(onClick = {
            message = ""
            picker.launch(arrayOf(epubType, "application/vnd.readium.lcp.license.v1.0+json", "application/octet-stream"))
        }, enabled = !busy) { Text(if (busy) "正在检查许可信息…" else "打开本地授权书") }
        if (message.isNotEmpty()) Text(message)
    }
    selected?.let { uri ->
        val targets = remember(context, uri) {
            readers.mapNotNull { (pkg, name) -> licensedBookIntent(context, uri, pkg)?.let { name to it } }
        }
        AlertDialog(onDismissRequest = { selected = null }, title = { Text("选择授权阅读器") },
            text = {
                Column {
                    if (targets.isEmpty()) Text("请先安装支持 Readium LCP 的 FBReader（3.7 或更高版本）或 Cantook，再重新选择此书。")
                    else Text("请只打开本人获许可的 EPUB。所选阅读器会收到这一本书的临时只读访问权，并核验许可。离线复读请返回该阅读器的书库。")
                    targets.forEach { (name, intent) ->
                        OutlinedButton(onClick = {
                            selected = null
                            message = try {
                                context.startActivity(intent)
                                "已交给 $name 核验许可。"
                            } catch (_: RuntimeException) {
                                "未能打开 $name，请检查安装情况并重新选择文件。"
                            }
                        }) { Text("用 $name 打开") }
                    }
                }
            }, confirmButton = { TextButton(onClick = { selected = null }) { Text("关闭") } })
    }
}
