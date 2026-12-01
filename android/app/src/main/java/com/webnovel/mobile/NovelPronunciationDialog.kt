package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp

private fun firstExample(raw: String): String {
    val limit = raw.offsetByCodePoints(0, minOf(160, raw.codePointCount(0, raw.length)))
    val excerpt = raw.take(limit)
    val punctuation = excerpt.indexOfAny(charArrayOf('。', '！', '？', '.', '!', '?'))
    return if (punctuation >= 0) excerpt.take(punctuation + 1) else excerpt
}

@Composable
internal fun NovelPronunciationDialog(
    current: String, rules: NovelPronunciations, session: NovelSpeechSession,
    save: (NovelPronunciations) -> Unit, close: () -> Unit,
) {
    var editing by rememberSaveable { mutableStateOf(false) }
    var previous by rememberSaveable { mutableStateOf<String?>(null) }
    var source by rememberSaveable { mutableStateOf("") }
    var spoken by rememberSaveable { mutableStateOf("") }
    var validation by rememberSaveable { mutableStateOf("") }
    var sample by rememberSaveable { mutableStateOf(firstExample(current)) }
    val preview = remember(rules, sample) { rules.render(sample) }
    fun edit(rule: Pronunciation?) {
        session.dismissPreview()
        previous = rule?.source
        source = rule?.source.orEmpty()
        spoken = rule?.spoken.orEmpty()
        validation = ""
        editing = true
    }
    fun back() {
        session.dismissPreview()
        if (editing) editing = false else close()
    }
    AlertDialog(onDismissRequest = ::back, title = { Text(if (editing) "编辑读法" else "本书发音") }, text = {
        SpeechWindowFocus(session)
        if (editing) {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(source, { source = it; validation = "" }, label = { Text("屏幕显示的词") },
                    singleLine = true, modifier = Modifier.testTag("pronunciation_source"))
                OutlinedTextField(spoken, { spoken = it; validation = "" }, label = { Text("读作") },
                    singleLine = true, modifier = Modifier.testTag("pronunciation_spoken"))
                if (validation.isNotEmpty()) Text(validation, color = MaterialTheme.colorScheme.error)
                previous?.let { key ->
                    TextButton(onClick = { save(rules.remove(key)); editing = false }) { Text("移除这条读法") }
                }
            }
        } else {
            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.testTag("pronunciation_list")) {
                item {
                    Text("读法仅用于本机这本书的朗读。按屏幕用词匹配，同一处优先使用最长的词。")
                    Row(Modifier.fillMaxWidth().toggleable(value = rules.enabled, role = Role.Switch, onValueChange = {
                        session.dismissPreview()
                        save(rules.copy(enabled = it))
                    }), verticalAlignment = Alignment.CenterVertically) {
                        Switch(checked = rules.enabled, onCheckedChange = null)
                        Text("启用本书发音规则", modifier = Modifier.padding(start = 8.dp))
                    }
                    TextButton(onClick = { edit(null) }) { Text("添加读法") }
                    OutlinedTextField(sample, { session.dismissPreview(); sample = it }, label = { Text("例句") },
                        maxLines = 3, modifier = Modifier.testTag("pronunciation_sample"))
                    Text("将读作：$preview")
                    TextButton(enabled = session.voice != null && preview.isNotBlank(), onClick = {
                        if (session.busy) session.pause("试听已停止") else session.preview(preview)
                    }) { Text(if (session.busy) "停止试听" else "试听例句") }
                    Text(if (session.busy) session.message else session.previewResult ?: session.message, modifier = Modifier.testTag("pronunciation_status"))
                }
                items(rules.rules, key = { it.source }) { rule ->
                    HorizontalDivider()
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Row(Modifier.weight(1f).toggleable(value = rule.enabled, role = Role.Switch, onValueChange = {
                            session.dismissPreview()
                            save(rules.replace(rule.source, rule.copy(enabled = it)))
                        }).semantics { contentDescription = "启用读法 ${rule.source}" },
                            verticalAlignment = Alignment.CenterVertically) {
                            Switch(checked = rule.enabled, onCheckedChange = null)
                            Text("${rule.source} → ${rule.spoken}", modifier = Modifier.padding(start = 8.dp))
                        }
                        TextButton(onClick = { edit(rule) }, modifier = Modifier.semantics { contentDescription = "编辑读法 ${rule.source}" }) {
                            Text("编辑")
                        }
                    }
                }
            }
        }
    }, confirmButton = {
        if (editing) TextButton(onClick = {
            val rule = Pronunciation(source, spoken, rules.rules.find { it.source == previous }?.enabled ?: true)
            val issue = rules.issue(rule, previous)
            if (issue != null) validation = issue else { save(rules.replace(previous, rule)); editing = false }
        }) { Text("保存读法") } else TextButton(onClick = ::back) { Text("返回朗读") }
    }, dismissButton = { if (editing) TextButton(onClick = ::back) { Text("取消") } })
}
