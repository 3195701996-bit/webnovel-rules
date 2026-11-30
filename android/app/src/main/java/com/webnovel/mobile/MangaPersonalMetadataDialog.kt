package com.webnovel.mobile

import android.content.ContentResolver
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okio.BufferedSink
import okio.source
import org.json.JSONObject
import java.io.IOException

private val metadataClient = OkHttpClient.Builder().followRedirects(false)
    .retryOnConnectionFailure(false).build()

internal suspend fun saveMangaMetadata(
    resolver: ContentResolver, ep: EngineEndpoint, path: String, revision: Long,
    title: String, description: String, coverFile: Uri?, removeCover: Boolean,
): HttpText = withContext(Dispatchers.IO) {
    val form = MultipartBody.Builder().setType(MultipartBody.FORM)
        .addFormDataPart("revision", revision.toString())
        .addFormDataPart("title", title)
        .addFormDataPart("description", description)
    if (coverFile != null) {
        val mime = resolver.getType(coverFile)?.toMediaTypeOrNull()
        val body = object : RequestBody() {
            override fun contentType() = mime
            override fun writeTo(sink: BufferedSink) {
                val input = resolver.openInputStream(coverFile) ?: throw IOException("无法打开所选图片")
                input.source().use { sink.writeAll(it) }
            }
        }
        form.addFormDataPart("cover_file", "cover", body)
    } else if (removeCover) {
        form.addFormDataPart("remove_cover", "1")
    }
    val request = Request.Builder().url(ep.origin + path).header("X-Mobile-Token", ep.token)
        .post(form.build()).build()
    metadataClient.newCall(request).execute().use { HttpText(it.code, it.body?.string().orEmpty()) }
}

private fun HttpText.metadataError(): String = "HTTP $code · " +
    EngineData.httpErrorMessage(body, fallback = "请重试")

@Composable
internal fun MangaPersonalMetadataDialog(
    gateway: EngineGateway, ep: EngineEndpoint, source: String, comicId: String,
    detail: MangaDetail, loader: coil.ImageLoader, localCatalog: Boolean, onDismiss: () -> Unit, onSaved: () -> Unit,
) {
    val path = mangaPath(source, comicId, "/personal-metadata")
    val resolver = LocalContext.current.contentResolver
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    var revision by rememberSaveable(path) { mutableStateOf<Long?>(null) }
    var title by rememberSaveable(path) { mutableStateOf("") }
    var description by rememberSaveable(path) { mutableStateOf("") }
    var titleHint by rememberSaveable(path) { mutableStateOf("") }
    var descriptionHint by rememberSaveable(path) { mutableStateOf("") }
    var customCover by rememberSaveable(path) { mutableStateOf("") }
    val hasCover = customCover.isNotEmpty()
    var file by rememberSaveable(path) { mutableStateOf<Uri?>(null) }
    var removeCover by rememberSaveable(path) { mutableStateOf(false) }
    var conflict by rememberSaveable(path) { mutableStateOf(false) }
    var message by rememberSaveable(path) { mutableStateOf("") }
    var loading by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    var attempt by remember { mutableIntStateOf(0) }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) {
            file = uri
            removeCover = false
        }
    }
    LaunchedEffect(path, attempt) {
        if (revision != null) return@LaunchedEffect
        loading = true
        message = ""
        try {
            val response = gateway.httpText(ep.port, path)
            if (!response.ok) throw IOException(response.metadataError())
            val data = JSONObject(response.body)
            val loadedRevision = data.getLong("revision")
            title = data.getString("title")
            description = data.getString("description")
            titleHint = detail.originalTitle ?: detail.title.takeIf { title.isEmpty() }.orEmpty()
            descriptionHint = detail.originalDescription?.ifBlank { null } ?: detail.intro.takeIf { description.isEmpty() }.orEmpty()
            customCover = data.getString("cover")
            file = null
            removeCover = false
            conflict = false
            revision = loadedRevision
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = "读取失败 · ${e.message}" }
        finally { loading = false }
    }
    val editable = revision != null && !saving && !conflict
    AlertDialog(
        onDismissRequest = { if (!saving) onDismiss() },
        title = { Text("编辑漫画资料") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                if (loading || saving) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (revision != null) Column(
                    Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    OutlinedTextField(title, { title = it }, singleLine = true, enabled = editable,
                        label = { Text("显示名") }, placeholder = { Text(titleHint.ifBlank { "沿用原名" }) },
                        modifier = Modifier.fillMaxWidth().testTag("manga_metadata_title"))
                    OutlinedTextField(description, { description = it }, enabled = editable, maxLines = 4,
                        label = { Text("简介") }, placeholder = { Text(descriptionHint.ifBlank { "沿用原简介" }, maxLines = 3) },
                        modifier = Modifier.fillMaxWidth().testTag("manga_metadata_description"))
                    val preview = file ?: if (hasCover && !removeCover) ep.imageOrigin + customCover
                        else ep.imageOrigin + mangaDetailCoverUrl(mangaPath(source, comicId, "/cover?original=1"), localCatalog)
                    coil.compose.AsyncImage(model = preview, imageLoader = loader, contentDescription = "封面预览",
                        modifier = Modifier.size(64.dp, 84.dp))
                    Text(when {
                        file != null -> "已选择新封面，保存后生效"
                        removeCover -> "保存后恢复原封面"
                        hasCover -> "当前使用自设封面"
                        else -> "当前使用原封面"
                    })
                    TextButton(enabled = editable, onClick = { picker.launch(arrayOf("image/*")) }) { Text("选择封面图片") }
                    if (hasCover || file != null) {
                        TextButton(enabled = editable && !removeCover, onClick = { file = null; removeCover = hasCover }) {
                            Text("恢复原封面")
                        }
                    }
                    TextButton(enabled = editable, onClick = {
                        title = ""; description = ""; file = null; removeCover = hasCover
                    }) { Text("恢复全部原始资料") }
                }
                if (message.isNotEmpty()) Text(message, color = MaterialTheme.colorScheme.error)
                if (!loading && (conflict || revision == null)) {
                    TextButton(onClick = { revision = null; attempt++ }) {
                        Text(if (conflict) "放弃草稿并读取最新版" else "重新读取")
                    }
                }
            }
        },
        confirmButton = {
            TextButton(enabled = editable, onClick = {
                val version = revision ?: return@TextButton
                if (saving) return@TextButton
                focus.clearFocus()
                saving = true
                message = ""
                scope.launch {
                    try {
                        val response = saveMangaMetadata(resolver, ep, path, version, title, description, file, removeCover)
                        when {
                            response.ok -> onSaved()
                            response.code == 409 -> {
                                conflict = true
                                message = "资料已被修改，请读取最新版。 " + response.metadataError()
                            }
                            else -> message = "保存失败 · " + response.metadataError()
                        }
                    } catch (e: CancellationException) { throw e }
                    catch (e: Exception) { message = "保存失败 · ${e.message}" }
                    finally { saving = false }
                }
            }) { Text("保存") }
        },
        dismissButton = { TextButton(enabled = !saving, onClick = onDismiss) { Text("取消") } },
    )
}
