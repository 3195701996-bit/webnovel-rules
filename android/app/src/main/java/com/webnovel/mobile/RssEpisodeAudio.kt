package com.webnovel.mobile

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import kotlinx.coroutines.launch

@Composable
internal fun RssEpisodeAudio(api: RssApi, fid: String, eid: String, open: (String) -> Unit) {
    var data by remember(fid, eid) { mutableStateOf<RssAudioState?>(null) }
    var budget by rememberSaveable(fid, eid) { mutableStateOf("32768") }
    var notice by remember { mutableStateOf("") }
    val request = remember { RssRequest() }
    val scope = rememberCoroutineScope()
    suspend fun load() { data = api.audio(fid, eid) }
    LaunchedEffect(api, fid, eid) { request.run { load() } }
    Column {
        Text("音频附件", style = MaterialTheme.typography.titleMedium)
        val current = data?.current
        val editions = data?.editions.orEmpty()
        val count = editions.size
        if (current != null) {
            Text(current.format.uppercase() + " · " +
                if (current.size == null) "大小未知" else "预计 ${current.size} 字节")
            if (data?.changed == true) Text("出版方已更改附件，原副本和停点已保留。")
            OutlinedTextField(budget, { budget = it }, singleLine = true, enabled = !request.busy,
                label = { Text("本集下载上限（KiB）") }, modifier = Modifier.testTag("rss_audio_budget"),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
            val kib = budget.toLongOrNull()
            Button(enabled = !request.busy && kib != null && kib in 1L..2097152L,
                modifier = Modifier.testTag("rss_audio_save"), onClick = { scope.launch {
                    request.run {
                        notice = ""
                        val created = api.saveAudio(fid, eid, current.revision, requireNotNull(kib) * 1024)
                        load()
                        notice = when {
                            !created -> "与已存副本相同，停点已保留。"
                            count > 0 -> "已另存新版，原副本和停点已保留。"
                            else -> "已保存，可离线收听。"
                        }
                    }
                } }) { Text(if (request.busy) "正在保存…" else if (count == 0) "保存本集音频" else "核对并保存出版方版本") }
        } else if (data != null) Text("出版方已移除附件。")
        if (notice.isNotEmpty()) Text(notice)
        if (request.error.isNotEmpty()) {
            Text(request.error, color = MaterialTheme.colorScheme.error)
            if (data == null) TextButton(onClick = { scope.launch { request.run { load() } } }) { Text("重试") }
        }
        editions.forEachIndexed { i, v ->
            TextButton(onClick = { open(v.id) }, modifier = Modifier.testTag("rss_audio_copy_${count-i}")) {
                Text("收听副本 ${count-i} · ${v.format.uppercase()} · ${v.size} 字节 · " +
                    "${audioTime(v.position)} / ${audioTime(v.duration)}")
            }
        }
    }
}
