package com.webnovel.mobile

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.text.input.KeyboardType
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

@Composable
internal fun NovelIllustrationRepair(gateway: EngineGateway, ep: EngineEndpoint, key: String, chapters: List<ChapterItem>) {
    var open by rememberSaveable(key) { mutableStateOf(false) }
    TextButton(onClick = { open = true }) { Text("补采章节插图") }
    if (!open) return
    var number by rememberSaveable(key) { mutableStateOf(chapters.firstOrNull { it.downloaded }?.index?.toString().orEmpty()) }
    var message by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val chapter = chapters.firstOrNull { it.index == number.toIntOrNull() && it.downloaded }
    val scope = rememberCoroutineScope()
    AlertDialog(onDismissRequest = { if (!busy) open = false }, title = { Text("补采章节插图") },
        text = { Column {
            Text("选择已下载的章节，联网补齐书源插图。")
            OutlinedTextField(value = number, onValueChange = { number = it; message = "" }, enabled = !busy,
                label = { Text("目录章号") }, singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
            Text(message.ifBlank { chapter?.label ?: "请选择已下载的目录章号" })
        } }, dismissButton = { TextButton(enabled = !busy, onClick = { open = false }) { Text("关闭") } },
        confirmButton = { TextButton(enabled = chapter != null && !busy, onClick = {
            if (chapter != null) {
                busy = true
                message = "正在核对本章插图…"
                scope.launch {
                    try {
                        val result = gateway.httpPost(ep.port, bookPath(key, "/chapter/${chapter.index}/illustrations"),
                            JSONObject().put("chapter_url", chapter.url).toString()).parsed()
                        message = "本章已保存 ${result.getInt("saved")} 处插图，待补 ${result.getInt("missing")} 处。"
                    } catch (cancelled: CancellationException) { throw cancelled }
                    catch (error: Exception) { message = error.message ?: "补采失败，请重试" }
                    finally { busy = false }
                }
            }
        }) { Text("补采本章") } })
}
