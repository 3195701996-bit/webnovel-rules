package com.webnovel.mobile

import android.app.Application
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

internal class OutlineChoice(data: JSONObject) {
    val url = data.getString("url")
    val title = data.getString("title")
    val locations = data.getJSONArray("locations")
    val folders = locations.let { paths ->
        List(paths.length()) { i ->
            val path = paths.getJSONObject(i).getJSONArray("folders")
            List(path.length()) { path.getString(it) }.joinToString(" / ").ifEmpty { "未分组" }
        }.joinToString("、")
    }
    var selected by mutableStateOf(true)
    var done by mutableStateOf(false)
    var message by mutableStateOf(if (data.optBoolean("subscribed")) "已订阅，可补入分组" else "")
}

internal class RssOutlineModel(app: Application) : AndroidViewModel(app) {
    val rows = mutableStateListOf<OutlineChoice>()
    var invalid by mutableStateOf(emptyList<String>())
    var message by mutableStateOf("")
    var busy by mutableStateOf(false)
    var importing by mutableStateOf(false)
    var stop by mutableStateOf(false)

    private fun perform(action: suspend () -> Unit) {
        if (busy) return
        busy = true
        message = ""
        viewModelScope.launch {
            try { action() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.message ?: "操作失败，请重试。" }
            finally { busy = false; importing = false; stop = false }
        }
    }
    fun preview(ep: EngineEndpoint, uri: Uri) = perform {
        rows.clear()
        invalid = emptyList()
        val data = uploadDocument(getApplication(), ep, uri, "/api/rss/opml/preview")
        val items = data.getJSONArray("items")
        rows.addAll(List(items.length()) { OutlineChoice(items.getJSONObject(it)) })
        val invalidItems = data.getJSONArray("invalid")
        invalid = List(invalidItems.length()) { i -> invalidItems.getJSONObject(i).run {
            optString("title").ifEmpty { "无标题" } + " · " + getString("error")
        } }
        message = "可选 ${rows.size} 个，重复 ${data.getInt("duplicates")} 项，无效 ${invalid.size} 项。"
    }
    fun apply(gateway: MangaSearchGateway, ep: EngineEndpoint) = perform {
        importing = true
        var success = 0
        var failure = 0
        for (row in rows.filter { it.selected && !it.done }) {
            if (stop) break
            row.message = "正在读取…"
            try {
                val body = JSONObject().put("url", row.url).put("locations", row.locations)
                val result = gateway.httpPost(ep.port, "/api/rss/opml/import", body.toString()).parsed()
                row.message = if (result.getBoolean("added")) "已导入" else "已核对分组"
                row.done = true
                row.selected = false
                success++
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { failure++; row.message = e.message ?: "本项读取失败" }
        }
        message = (if (stop) "已停止。" else "") + "完成 ${success} 个，失败 ${failure} 个。"
    }
    fun export(ep: EngineEndpoint, uri: Uri) = perform {
        Export.streamToUri(getApplication(), ep.port, ep.token, "/api/rss/opml/export", uri)
        message = "已导出 OPML。"
    }
}

@Composable
internal fun RssOutlineScreen(gateway: MangaSearchGateway, ep: EngineEndpoint, close: () -> Unit) {
    val model: RssOutlineModel = viewModel()
    fun back() { if (model.importing) model.stop = true else if (!model.busy) close() }
    BackHandler { back() }
    val open = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) model.preview(ep, uri)
    }
    val write = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("text/x-opml")) { uri ->
        if (uri != null) model.export(ep, uri)
    }
    RssLayout("迁移 RSS 订阅", ::back, model.busy, "") {
        val pending = model.rows.filter { !it.done }
        val selected = pending.count { it.selected }
        LazyColumn(Modifier.fillMaxSize(), contentPadding = PaddingValues(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            item {
                OutlinedButton(onClick = { open.launch(arrayOf("*/*")) }, enabled = !model.busy) { Text("选择 OPML 文件") }
                OutlinedButton(onClick = { write.launch("subscriptions.opml") }, enabled = !model.busy) { Text("导出我的 OPML") }
                if (model.message.isNotEmpty()) Text(model.message)
                if (pending.isNotEmpty()) Row {
                    TextButton(onClick = { val choose = selected < pending.size; pending.forEach { it.selected = choose } },
                        enabled = !model.busy) { Text(if (selected == pending.size) "取消全选" else "全选") }
                    Button(onClick = { model.apply(gateway, ep) }, enabled = !model.busy && selected > 0) { Text("导入所选（${selected}）") }
                }
                if (model.importing) TextButton(onClick = { model.stop = true }, enabled = !model.stop) {
                    Text(if (model.stop) "当前订阅完成后停止" else "停止导入")
                }
            }
            items(model.rows, key = { it.url }) { row ->
                Row(Modifier.fillMaxWidth().toggleable(value = row.selected, enabled = !model.busy && !row.done,
                    role = Role.Checkbox, onValueChange = { row.selected = it })) {
                    Checkbox(row.selected, null)
                    Column(Modifier.padding(start = 8.dp)) {
                        Text(row.title)
                        Text(row.folders, style = MaterialTheme.typography.labelLarge)
                        Text(row.url, style = MaterialTheme.typography.bodySmall)
                        if (row.message.isNotBlank()) Text(row.message)
                    }
                }
            }
            items(model.invalid) { Text(it, color = MaterialTheme.colorScheme.error) }
        }
    }
}
