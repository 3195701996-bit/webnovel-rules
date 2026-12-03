package com.webnovel.mobile

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.ByteArrayOutputStream

private class ExchangeFile : ViewModel() {
    var pending: ByteArray? = null
}

@Composable
internal fun ReadestExchangeDialog(api: AnnotationApi, onBack: () -> Unit) {
    val resolver = LocalContext.current.contentResolver
    val scope = rememberCoroutineScope()
    var notes by remember { mutableStateOf(emptyList<BookAnnotation>()) }
    val selected = remember { mutableStateMapOf<String, String>() }
    var thoughts by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }
    var input by remember { mutableStateOf<JSONObject?>(null) }
    var preview by remember { mutableStateOf<JSONObject?>(null) }
    val exportFile = viewModel(key = "readest-file-" + api.key) { ExchangeFile() }
    fun run(action: suspend () -> Unit) {
        busy = true
        scope.launch {
            try { action() } catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.localizedMessage ?: "无法完成批注交换" }
            finally { busy = false }
        }
    }
    fun warnings(reply: JSONObject): String {
        val list = reply.getJSONArray("warnings")
        return (0 until list.length()).joinToString("。") { list.getString(it) }
    }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        val bytes = exportFile.pending
        exportFile.pending = null
        if (uri != null && bytes == null) message = "请重新选择划线后导出"
        if (uri != null && bytes != null) run {
            withContext(Dispatchers.IO) {
                checkNotNull(resolver.openOutputStream(uri, "wt")).use { it.write(bytes) }
            }
            message = "已保存 Readest 划线文件。$message"
        }
    }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) run {
            input = null
            preview = null
            val file = withContext(Dispatchers.IO) {
                val bytes = ByteArrayOutputStream()
                checkNotNull(resolver.openInputStream(uri)).use { stream ->
                    val buf = ByteArray(8192)
                    while (true) {
                        val count = stream.read(buf)
                        if (count < 0) break
                        require(bytes.size() + count <= 2 * 1024 * 1024) { "交换文件最多 2 MiB" }
                        bytes.write(buf, 0, count)
                    }
                }
                JSONObject(bytes.toString("UTF-8"))
            }
            val result = api.importReadest(file, "")
            input = file
            preview = result
            message = warnings(result)
        }
    }
    LaunchedEffect(api) {
        try { notes = api.list() } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.localizedMessage ?: "读取笔记失败" }
    }
    Dialog(onDismissRequest = { if (!busy) onBack() }) {
        Surface(shape = MaterialTheme.shapes.large) {
            Column(Modifier.fillMaxWidth().fillMaxHeight(.85f).padding(16.dp)) {
                Text("Readest 批注交换", style = MaterialTheme.typography.titleLarge)
                val result = preview
                if (result == null) {
                    LazyColumn(Modifier.weight(1f)) {
                        items(notes, key = { it.id }) { mark ->
                            val checked = selected.containsKey(mark.id)
                            Row(Modifier.fillMaxWidth().toggleable(checked, enabled = !busy, role = Role.Checkbox) {
                                if (it) selected[mark.id] = mark.revision else selected.remove(mark.id)
                            }, verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(checked, onCheckedChange = null)
                                Text(mark.range.quote, maxLines = 3)
                            }
                        }
                    }
                    Row(Modifier.toggleable(thoughts, enabled = !busy, role = Role.Checkbox) { thoughts = it },
                        verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(thoughts, onCheckedChange = null)
                        Text("附上我的想法")
                    }
                    TextButton(enabled = !busy && selected.isNotEmpty(), onClick = { run {
                        val reply = api.exportReadest(selected.toMap(), thoughts)
                        exportFile.pending = reply.getJSONObject("file").toString(2).toByteArray(Charsets.UTF_8)
                        message = warnings(reply)
                        save.launch("readest-annotations.json")
                    } }) { Text("导出所选划线 JSON") }
                } else {
                    val rows = result.getJSONArray("rows")
                    LazyColumn(Modifier.weight(1f)) {
                        items(rows.length()) { i ->
                            val row = rows.getJSONObject(i)
                            Text(listOf(row.getString("message"), row.optString("title"), row.optString("quote"))
                                .filter(String::isNotEmpty).joinToString(" · "))
                            HorizontalDivider()
                        }
                    }
                    if (input != null && (0 until rows.length()).any { rows.getJSONObject(it).getString("status") == "ready" }) {
                        Button(enabled = !busy, onClick = { run {
                            val applied = api.importReadest(checkNotNull(input), result.getString("token"))
                            input = null
                            preview = applied
                            message = "已导入 ${applied.getInt("imported")} 条划线"
                            ExcerptVault.sourceChanged()
                        } }) { Text("确认导入已定位划线") }
                    }
                }
                if (message.isNotBlank()) Text(message)
                Row {
                    TextButton(enabled = !busy, onClick = { pick.launch(arrayOf("application/json", "text/plain", "application/octet-stream")) }) { Text("导入 Readest JSON") }
                    TextButton(enabled = !busy, onClick = onBack) { Text("返回笔记") }
                }
            }
        }
    }
}
