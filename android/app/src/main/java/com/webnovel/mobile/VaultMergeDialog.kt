package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import org.json.JSONArray
import org.json.JSONObject

internal data class VaultReview(val grant: String, val id: String, val filename: String, val notes: Boolean,
    val baseline: String, val disk: String?, val data: JSONObject)

@Composable
internal fun VaultMergeReview(review: VaultReview, busy: Boolean, message: String, close: () -> Unit,
                             accept: (JSONObject?) -> Unit) {
    val data = review.data
    val edits = remember(review) { mutableStateMapOf<String, String>() }
    var restore by remember(review) { mutableStateOf(false) }
    fun display(record: JSONObject, key: String): String {
        if (key != "tags") return record.getString(key)
        val tags = record.getJSONArray(key)
        return (0 until tags.length()).joinToString("\n") { tags.getString(it) }
    }
    Surface(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(16.dp)) {
            Text("三方对照", style = MaterialTheme.typography.titleLarge)
            if (data.getBoolean("copy_only")) Text(data.getString("reason"))
            else {
                val values = data.getJSONObject("values")
                val fields = listOf("quote" to "引文（只读）", "note" to "个人想法", "tags" to "标签")
                    .filter { data.getJSONObject("local").has(it.first) }
                for ((key, label) in fields) {
                    HorizontalDivider()
                    Text(label, style = MaterialTheme.typography.titleMedium)
                    for ((side, title) in listOf("base" to "上次成功", "local" to "本机批注", "disk" to "目录文件")) {
                        Text(title, style = MaterialTheme.typography.labelMedium)
                        Text(display(data.getJSONObject(side), key).ifEmpty { "（空）" })
                    }
                    if (key == "quote") {
                        if (data.getBoolean("restore_quote")) Row(Modifier.fillMaxWidth()
                            .toggleable(restore, enabled = !busy, role = Role.Checkbox) { restore = it }) {
                            Checkbox(restore, null)
                            Text("恢复本机只读引文")
                        }
                    } else {
                        if (!values.has(key)) Text("两侧都修改了此字段，请选择或手动合并。")
                        OutlinedTextField(edits[key] ?: if (values.has(key)) display(values, key) else "",
                            { edits[key] = it }, enabled = !busy,
                            label = { Text("合并后的" + label + if (key == "tags") "（每行一个）" else "") })
                        for ((side, title) in listOf("local" to "采用本机", "disk" to "采用目录")) {
                            TextButton(onClick = { edits[key] = display(data.getJSONObject(side), key) }, enabled = !busy) {
                                Text(title + label)
                            }
                        }
                    }
                }
                val editable = fields.map { it.first }.filter { it != "quote" }
                Button(enabled = !busy && editable.all { it in edits || values.has(it) } &&
                    (!data.getBoolean("restore_quote") || restore), onClick = {
                    val chosen = JSONObject()
                    for (key in editable) {
                        val value = edits[key] ?: display(values, key)
                        chosen.put(key, if (key == "tags") JSONArray(value.lines().filter(String::isNotEmpty)) else value)
                    }
                    accept(chosen)
                }) { Text("确认逐字段合并") }
            }
            if (message.isNotEmpty()) Text(message)
            TextButton(enabled = !busy, onClick = { accept(null) }) { Text("另存本机摘录并继续投递") }
            TextButton(enabled = !busy, onClick = close) { Text("返回") }
        }
    }
}
