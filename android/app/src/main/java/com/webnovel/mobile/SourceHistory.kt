package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject

private fun JSONObject.rows(name: String): List<JSONObject> = getJSONArray(name).let { rows ->
    List(rows.length()) { rows.getJSONObject(it) }
}

private fun versionLabel(row: JSONObject, current: String) =
    "#${row.getInt("seq")} · ${row.getString("stamp")} · ${row.getString("origin")}" +
        (if (row.getString("rev") == current) " · 正在阅读" else "") +
        (if (row.getInt("pin") == 1) " · 已固定" else "")

@Composable
internal fun SourceHistoryEntry(key: String, local: Boolean, gateway: EngineGateway? = null, port: Int? = null) {
    var open by rememberSaveable(key) { mutableStateOf(false) }
    TextButton({ open = true }) { Text("来源修订") }
    if (open) SourceHistoryDialog(key, local, gateway, port) { open = false }
}

@Composable
private fun SourceHistoryDialog(key: String, local: Boolean, gateway: EngineGateway?, port: Int?, close: () -> Unit) {
    val ctx = LocalContext.current.applicationContext
    val scope = rememberCoroutineScope()
    var edition by remember { mutableStateOf("") }
    var chapters by remember { mutableStateOf(emptyList<JSONObject>()) }
    var url by rememberSaveable(key) { mutableStateOf("") }
    var notes by remember { mutableStateOf(emptyList<JSONObject>()) }
    var current by remember { mutableStateOf("") }
    var versions by remember { mutableStateOf(emptyList<JSONObject>()) }
    var rev by rememberSaveable { mutableStateOf("") }
    var other by rememberSaveable { mutableStateOf("") }
    var page by remember { mutableIntStateOf(0) }
    var more by remember { mutableStateOf(false) }
    var fullText by rememberSaveable { mutableStateOf(false) }
    var difference by remember { mutableStateOf("") }
    var usage by remember { mutableStateOf("") }
    var keep by remember { mutableStateOf("") }
    var plan by remember { mutableStateOf<JSONObject?>(null) }
    var settings by rememberSaveable { mutableStateOf(false) }
    var confirm by remember { mutableStateOf(false) }
    var picker by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(true) }
    var status by remember { mutableStateOf("") }
    val chapter = chapters.find { it.getString("url") == url }
    val target = versions.find { it.getString("rev") == rev }
    suspend fun request(action: String, vararg args: Pair<String, Any>): JSONObject {
        val body = JSONObject().put("edition", edition).put("action", action).put("url", url)
        args.forEach { (name, value) -> body.put(name, value) }
        return withContext(Dispatchers.IO) {
            synchronized(Python::class.java) {
                if (!Python.isStarted()) Python.start(AndroidPlatform(ctx))
            }
            JSONObject(Python.getInstance().getModule("android_source_history")
                .callAttr("request", OfflineStore.runtimeDir(ctx).path, key, body.toString()).toString())
        }
    }
    suspend fun compare() {
        confirm = false
        difference = ""
        val result = request(if (fullText) "text" else "diff", "rev" to rev, "other" to other, "page" to page)
        val lines = result.getJSONArray("lines")
        difference = List(lines.length()) { lines.getString(it) }.joinToString("\n").ifEmpty { "两版正文相同" } +
            (if (result.getBoolean("images_changed")) "\n插图映射有变化" else "")
        more = result.getBoolean("more")
    }
    suspend fun loadChapter() {
        versions = emptyList()
        confirm = false
        if (url.isEmpty()) return
        val result = request("versions")
        current = result.getString("current")
        versions = result.rows("versions")
        notes = result.rows("notes")
        if (versions.isEmpty()) return
        fun has(id: String) = versions.any { it.getString("rev") == id }
        if (!has(rev)) rev = versions.last().getString("rev")
        if (!has(other)) other = if (has(current)) current else versions.first().getString("rev")
        page = 0
        compare()
    }
    suspend fun reload() {
        val result = request("list")
        edition = result.getString("edition")
        chapters = result.rows("chapters").filter { !local || it.getBoolean("downloaded") || it.getInt("count") > 0 }
        if (chapters.none { it.getString("url") == url }) {
            url = (chapters.find { it.getInt("count") > 0 } ?: chapters.firstOrNull())?.getString("url").orEmpty()
        }
        usage = "版本库 ${result.getLong("db_bytes")} 字节，其中压缩正文 ${result.getLong("bytes")} 字节，已固定 ${result.getInt("pinned")} 版"
        keep = result.getInt("keep").toString()
        plan = null
        loadChapter()
    }
    suspend fun work(block: suspend () -> Unit) {
        busy = true
        status = ""
        try { block() }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) { status = e.message ?: "操作失败，请重新核对" }
        finally { busy = false }
    }
    fun run(block: suspend () -> Unit) { if (!busy) { busy = true; scope.launch { work(block) } } }
    LaunchedEffect(key) { work { reload() } }
    Dialog(onDismissRequest = close) {
        Surface(shape = MaterialTheme.shapes.large) {
            Column(Modifier.padding(16.dp).fillMaxWidth()) {
                Text("来源修订", style = MaterialTheme.typography.titleLarge)
                Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())) {
                    Text("恢复只替换本章。进度仍指向原章节，批注保留原版引文，无法定位时须核对。")
                    TextButton({ picker = "章节" }, enabled = !busy && chapters.isNotEmpty()) {
                        Text("章节 · " + (chapter?.optString("name") ?: "暂无章节"))
                    }
                    if (!local && gateway != null && port != null && chapter != null) {
                        TextButton({ run {
                            val path = "/chapter/${chapter.getInt("index")}?chapter_url=${Uri.encode(url)}&edition=$edition"
                            val result = gateway.httpPost(port, bookPath(key, path))
                            require(result.ok) { JSONObject(result.body).optString("error", "重新获取失败") }
                            other = ""
                            reload()
                            status = "已重新获取本章"
                        } }, enabled = !busy) { Text("联网重新获取本章") }
                    }
                    if (target != null) {
                        TextButton({ picker = "选中版" }, enabled = !busy) { Text("选中版 · " + versionLabel(target, current)) }
                        val right = versions.find { it.getString("rev") == other }
                        TextButton({ picker = "对照版" }, enabled = !busy) { Text("对照版 · " + (right?.let { versionLabel(it,current) } ?: "")) }
                        val reading = versions.find { it.getString("rev") == current }
                        Text(reading?.let { "本机正文为 #" + it.getInt("seq") } ?: "本机正文缺失或与已存来源版不同")
                        Text("批注版本标识 " + target.getString("reader_rev").take(12))
                        notes.forEach { mark ->
                            Text("批注出自 ${mark.getString("source_label")} · ${mark.getString("status")} · ${mark.getString("quote")}")
                        }
                        TextButton({ run { fullText = !fullText; page = 0; compare() } }, enabled = !busy) {
                            Text(if (fullText) "返回版本差异" else "阅读选中版全文")
                        }
                        Text(difference)
                        if (page > 0) TextButton({ run { page--; compare() } }, enabled = !busy) { Text(if (fullText) "上一页正文" else "上一页差异") }
                        if (more) TextButton({ run { page++; compare() } }, enabled = !busy) { Text(if (fullText) "下一页正文" else "下一页差异") }
                        TextButton({ run { request("pin", "rev" to rev, "pin" to (target.getInt("pin") == 0)); reload() } }, enabled = !busy) {
                            Text(if (target.getInt("pin") == 0) "固定选中版" else "取消固定选中版")
                        }
                        TextButton({ confirm = true }, enabled = !busy && rev != current) { Text("恢复选中版…") }
                    } else if (!busy) Text("本章尚无保存的来源修订")
                    TextButton({ settings = !settings }, enabled = !busy) { Text("本书保留与占用") }
                    if (settings) {
                        Text(usage)
                        OutlinedTextField(keep, { keep = it; plan = null }, enabled = !busy, singleLine = true,
                            label = { Text("保留旧版数（0–500）") })
                        Text("每章当前来源版和固定版另行保留。新修订入库时按此数量轮转。")
                        TextButton({ run { plan = request("preview", "keep" to keep.toInt()) } },
                            enabled = !busy && keep.toIntOrNull() in 0..500) { Text("预览保留设置") }
                        plan?.let { p ->
                            Text("将移除 ${p.getInt("count")} 个旧版，压缩正文 ${p.getLong("bytes")} 字节。")
                            TextButton({ run { request("retain", "keep" to keep.toInt(), "token" to p.getString("token")); reload() } },
                                enabled = !busy) { Text("确认保留设置") }
                        }
                    }
                    Text("手动清洗在作品工具的「历次清洗」查看。更新已有 EPUB 后，在导出文件的「修订记录」页查看文件变化。")
                }
                if (status.isNotBlank()) Text(status)
                if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                TextButton(close) { Text("关闭") }
            }
        }
    }
    if (picker.isNotEmpty()) AlertDialog(onDismissRequest = { picker = "" }, title = { Text(picker) },
        text = { LazyColumn {
            items(if (picker == "章节") chapters else versions) { row ->
                val selectingChapter = picker == "章节"
                TextButton(onClick = {
                    val choice = picker
                    picker = ""
                    run {
                        if (selectingChapter) {
                            url = row.getString("url")
                            loadChapter()
                        } else {
                            if (choice == "选中版") rev = row.getString("rev") else other = row.getString("rev")
                            page = 0
                            compare()
                        }
                    }
                }, modifier = Modifier.testTag("history_choice_" + row.getInt(if (selectingChapter) "index" else "seq"))) {
                    Text(if (selectingChapter) row.getString("name") else versionLabel(row, current))
                }
            }
        } }, confirmButton = { TextButton({ picker = "" }) { Text("取消") } })
    if (confirm && target != null) AlertDialog(onDismissRequest = { confirm = false }, title = { Text("恢复本章？") },
        text = { Text("将本机「${chapter?.optString("name")}」替换为 " + versionLabel(target, current)) },
        confirmButton = { TextButton({ confirm = false; run {
            request("restore", "rev" to rev, "current" to current); reload(); status = "已恢复选中版本"
        } }) { Text("确认恢复本章") } },
        dismissButton = { TextButton({ confirm = false }) { Text("取消") } })
}
