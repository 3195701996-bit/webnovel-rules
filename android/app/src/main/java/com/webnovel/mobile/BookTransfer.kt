package com.webnovel.mobile

import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private fun HttpText.transferJson(): JSONObject {
    val data = runCatching { JSONObject(body) }.getOrNull()
    if (!ok || data == null) error(data?.optString("error")?.ifBlank { null } ?: "转移失败（HTTP $code）")
    return data
}

private fun recordNames(array: JSONArray?): String {
    val names = mapOf("progress" to "续读位置","bookmarks" to "书签与备注","history" to "漫画进度与已读章节",
        "favorite" to "收藏记录","keep" to "清洗例外","intent" to "阅读状态", "shelves" to "书架分组","subscription" to "追更目录", "display" to "个人漫画资料与封面", "annotations" to "小说划线与私人批注")
    return (0 until (array?.length() ?: 0)).mapNotNull { names[array?.optString(it)] }.joinToString("、")
}

@Composable
internal fun BookTransferButton(gateway: EngineGateway, ep: EngineEndpoint, kind: String = "",
                                key: String = "", source: String = "", onImported: ((Dest) -> Unit)? = null,
                                onDismiss: (() -> Unit)? = null) {
    val importing = kind.isEmpty()
    val label = if (importing) "导入单书转移包" else "转移这本书"
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var open by rememberSaveable { mutableStateOf(onDismiss != null) }
    var originals by rememberSaveable { mutableStateOf(false) }
    var file by rememberSaveable { mutableStateOf("") }
    var review by rememberSaveable { mutableStateOf("") }
    var attempt by remember { mutableIntStateOf(0) }
    var loading by remember { mutableStateOf(false) }
    var writing by remember { mutableStateOf(false) }
    var message by rememberSaveable { mutableStateOf("") }
    var locations by remember { mutableStateOf<JSONArray?>(null) }
    var saved by rememberSaveable { mutableStateOf(false) }
    val result = remember(review) { review.takeIf(String::isNotEmpty)?.let(::JSONObject) }
    val query = "kind=$kind&key=${Uri.encode(key)}&source=${Uri.encode(source)}&originals=" + if (originals) "1" else "0"
    fun releaseReview() {
        val token = result?.optString("token").orEmpty()
        if (token.isNotEmpty()) scope.launch { gateway.httpDelete(ep.port, "/api/transfer/import/$token") }
        review = ""
    }
    fun close() { if (!writing) { releaseReview(); locations = null; open = false; file = ""; message = ""; saved = false; onDismiss?.invoke() } }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) { file = uri.toString(); open = true }
    }
    val destination = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/octet-stream")) { uri ->
        if (uri != null && result != null) scope.launch {
            writing = true
            try {
                val revision = result.getString("revision")
                val exported = Export.streamToUri(ctx,ep.port,ep.token,"/api/transfer/export?$query&revision=$revision",uri)
                saved = true; message = "已保存转移包（${Export.human(exported.bytes)}）"
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.message ?: "保存失败" }
            finally { writing = false }
        }
    }
    if (onDismiss == null) TextButton(onClick = { if (importing) picker.launch(arrayOf("*/*")) else open = true }) { Text(label) }
    if (!open) return
    LaunchedEffect(query,attempt,file) {
        if (review.isNotEmpty() || saved) return@LaunchedEffect
        loading = true
        message = if (importing) "正在校验文件并核对本机书库…" else "正在统计作品文件和阅读记录…"
        try {
            val data = if (importing) uploadDocument(ctx,ep,Uri.parse(file),"/api/transfer/import")
                else gateway.httpText(ep.port, "/api/transfer/preview?$query").transferJson()
            review = data.toString(); message = ""
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.message ?: "预览失败" }
        finally { loading = false }
    }
    AlertDialog(onDismissRequest = { close() }, title = { Text(label) },
        text = { Column(Modifier.verticalScroll(rememberScrollState())) {
            if (kind == "novel" && !saved) Row {
                Checkbox(checked = originals, enabled = !writing, onCheckedChange = { review = ""; originals = it })
                Text("包含清洗前的原文存档")
            }
            result?.let { data ->
                Text(data.getString("title"),style = MaterialTheme.typography.titleMedium)
                Text("${data.getInt("files")} 个文件 · ${Export.human(data.getLong("bytes"))}")
                Text("随书记录：" + recordNames(data.optJSONArray("records")).ifEmpty { "无" })
                when (data.optString("status")) {
                    "new" -> Text("确认后加入本机书库。")
                    "identical" -> Text("本机已有相同文件，可补入随书记录。")
                    "conflict" -> Text("本机同一版本已有不同内容，已保留现有作品。")
                }
                val conflicts = recordNames(data.optJSONArray("conflicts"))
                if (conflicts.isNotEmpty()) Text("已有记录：$conflicts。保留本机位置和同一书签的备注，合并可补入的记录。")
            }
            if (!importing && result != null && !saved) {
                TextButton(enabled = !writing, onClick = {
                    scope.launch {
                        try { locations = gateway.httpText(ep.port, "/api/private-files").transferJson().getJSONArray("items") }
                        catch (e: CancellationException) { throw e }
                        catch (e: Exception) { message = e.message ?: "无法读取位置" }
                    }
                }) { Text("保存到我的 WebDAV") }
                locations?.let { roots ->
                    if (roots.length() == 0) Text("请先在「浏览 → 私有文件 · WebDAV」添加位置。")
                    for (i in 0 until roots.length()) {
                        val root = roots.getJSONObject(i)
                        TextButton(enabled = !writing, onClick = {
                            writing = true; message = "正在保存单书转移包…"
                            scope.launch {
                                try {
                                    val id = root.getString("id")
                                    val revision = result.getString("revision")
                                    val reply = gateway.httpPost(ep.port, "/api/private-files/$id/save-book?$query&revision=$revision").transferJson()
                                    saved = true; message = "已保存到所选位置：" + reply.getString("name")
                                } catch (e: CancellationException) { throw e }
                                catch (e: Exception) { message = e.message ?: "保存失败" }
                                finally { writing = false }
                            }
                        }) { Text("保存到 " + root.getString("name")) }
                    }
                }
            }
            if (loading || writing) LinearProgressIndicator()
            if (message.isNotEmpty()) Text(message)
            if (!loading && !writing && !saved && message.isNotEmpty()) TextButton(onClick = { releaseReview(); attempt++ }) { Text("重新预览") }
        } },
        confirmButton = {
            if (result != null && !saved && result.optString("status") != "conflict") TextButton(enabled = !loading && !writing, onClick = {
                if (!importing) destination.launch(Export.safeFileName(result.getString("title"), "作品") + ".wnbook")
                else scope.launch {
                    writing = true
                    try {
                        val response = gateway.httpPost(ep.port, "/api/transfer/import/${result.getString("token")}",
                            JSONObject().put("revision", result.getString("revision")).toString()).transferJson()
                        val id = response.getString("key")
                        review = ""; open = false; file = ""; message = ""
                        onImported?.invoke(if (response.getString("kind") == "novel") Dest.Detail(id)
                            else Dest.MangaDetail(response.getString("source"), id, true))
                    } catch (e: CancellationException) { throw e }
                    catch (e: Exception) { message = e.message ?: "导入失败" }
                    finally { writing = false }
                }
            }) { Text(if (importing) "确认导入" else "保存转移包") }
        }, dismissButton = { TextButton(enabled = !writing, onClick = { close() }) { Text(if (saved) "关闭" else "取消") } })
}
