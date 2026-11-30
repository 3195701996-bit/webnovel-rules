package com.webnovel.mobile

import android.content.Context
import android.content.SharedPreferences
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

internal class NovelAliasSettings(private val prefs: SharedPreferences, private val book: String) {
    var value by mutableStateOf(load())
        private set

    private fun load() = runCatching { NovelAliases.decode(prefs.getString(book, null)) }.getOrDefault(NovelAliases())

    fun refresh() { value = load() }

    fun save(aliases: NovelAliases) {
        prefs.edit().putString(book, aliases.encode()).apply()
        value = aliases
    }
}

@Composable
internal fun rememberNovelAliases(book: String): NovelAliasSettings {
    val context = LocalContext.current
    val prefs = remember(context) { context.getSharedPreferences("novel_display_aliases", Context.MODE_PRIVATE) }
    val settings = remember(prefs, book) { NovelAliasSettings(prefs, book) }
    DisposableEffect(settings) {
        val listener = SharedPreferences.OnSharedPreferenceChangeListener { _, key ->
            if (key == null || key == book) settings.refresh()
        }
        prefs.registerOnSharedPreferenceChangeListener(listener)
        settings.refresh()
        onDispose { prefs.unregisterOnSharedPreferenceChangeListener(listener) }
    }
    return settings
}

@Composable
internal fun NovelAliasEditor(settings: NovelAliasSettings) {
    var open by rememberSaveable { mutableStateOf(false) }
    OutlinedButton(onClick = { open = true }, modifier = Modifier.testTag("novel_alias_editor")) {
        Text("本书显示名称 · " + if (settings.value.enabled) "已启用" else "已关闭")
    }
    if (!open) return
    var draft by rememberSaveable { mutableStateOf(settings.value.encode()) }
    val aliases = remember(draft) { NovelAliases.decode(draft) }
    val list = rememberLazyListState()
    val scope = rememberCoroutineScope()
    fun showFields() { scope.launch { list.scrollToItem(1) } }
    var toggled by rememberSaveable { mutableStateOf(false) }
    var source by rememberSaveable { mutableStateOf("") }
    var display by rememberSaveable { mutableStateOf("") }
    var editing by rememberSaveable { mutableIntStateOf(-1) }
    var error by rememberSaveable { mutableStateOf("") }
    fun clearFields() {
        source = ""
        display = ""
        editing = -1
        error = ""
    }
    fun applyRule(): NovelAliases? {
        error = when {
            !validNovelAliasField(source) || !validNovelAliasField(display) ->
                "原名和显示名称各需 1 至 80 个字符，请填写非空白的单行文本。"
            aliases.rules.withIndex().any { (index, rule) -> index != editing && rule.source == source } ->
                "已有相同原名，请编辑已有规则。"
            editing < 0 && aliases.rules.size >= MAX_NOVEL_ALIASES -> "每本书最多保存 32 条规则。"
            else -> ""
        }
        if (error.isNotEmpty()) {
            showFields()
            return null
        }
        val rules = aliases.rules.toMutableList()
        val rule = NovelAlias(source, display, aliases.rules.getOrNull(editing)?.enabled ?: true)
        if (editing < 0) rules.add(rule) else rules[editing] = rule
        val enableFirst = aliases.rules.isEmpty() && !toggled
        val updated = aliases.copy(enabled = aliases.enabled || enableFirst, rules = rules)
        draft = updated.encode()
        clearFields()
        return updated
    }
    AlertDialog(onDismissRequest = { open = false }, title = { Text("本书显示名称") },
        text = {
            LazyColumn(Modifier.fillMaxWidth().testTag("novel_alias_rows"), state = list,
                verticalArrangement = Arrangement.spacedBy(8.dp)) {
                item {
                    Row(Modifier.fillMaxWidth().testTag("novel_alias_enabled")
                        .toggleable(aliases.enabled, role = Role.Switch) {
                            toggled = true
                            draft = aliases.copy(enabled = it).encode()
                        }, verticalAlignment = Alignment.CenterVertically) {
                        Text(if (aliases.enabled) "本书显示名称已启用" else "本书显示名称已关闭", Modifier.weight(1f))
                        Switch(checked = aliases.enabled, onCheckedChange = null)
                    }
                    Text("正文和查找使用显示名称。书签、引用及导出保留原文。",
                        style = MaterialTheme.typography.bodySmall)
                }
                item {
                    OutlinedTextField(source, { source = it; error = "" }, singleLine = true,
                        label = { Text("原名") }, modifier = Modifier.fillMaxWidth().testTag("novel_alias_source"))
                    OutlinedTextField(display, { display = it; error = "" }, singleLine = true,
                        label = { Text("显示名称") }, modifier = Modifier.fillMaxWidth().testTag("novel_alias_display"))
                    if (error.isNotEmpty()) Text(error, Modifier.testTag("novel_alias_error"),
                        color = MaterialTheme.colorScheme.error)
                    Row {
                        TextButton(onClick = { applyRule() }, modifier = Modifier.testTag("novel_alias_add")) {
                            Text(if (editing < 0) "添加规则" else "应用修改")
                        }
                        if (editing >= 0 || source.isNotEmpty() || display.isNotEmpty())
                            TextButton(onClick = ::clearFields) { Text("清空输入") }
                    }
                    Text("已添加 ${aliases.rules.size} / 32 条", style = MaterialTheme.typography.labelMedium)
                }
                itemsIndexed(aliases.rules) { index, rule ->
                    HorizontalDivider()
                    Row(Modifier.fillMaxWidth().testTag("novel_alias_enabled_$index")
                        .toggleable(rule.enabled, role = Role.Switch) { enabled ->
                            val rules = aliases.rules.toMutableList()
                            rules[index] = rule.copy(enabled = enabled)
                            draft = aliases.copy(rules = rules).encode()
                        }, verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text("${rule.source} → ${rule.display}")
                            Text(if (rule.enabled) "规则已启用" else "规则已停用", style = MaterialTheme.typography.labelSmall)
                        }
                        Switch(checked = rule.enabled, onCheckedChange = null)
                    }
                    Row {
                        TextButton(onClick = {
                            editing = index
                            source = rule.source
                            display = rule.display
                            showFields()
                            error = ""
                        }, modifier = Modifier.testTag("novel_alias_edit_$index")) { Text("编辑") }
                        TextButton(onClick = {
                            val rules = aliases.rules.toMutableList().apply { removeAt(index) }
                            draft = aliases.copy(rules = rules).encode()
                            if (editing == index) clearFields() else if (editing > index) editing--
                        }, modifier = Modifier.testTag("novel_alias_remove_$index")) { Text("移除") }
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = {
            val pending = editing >= 0 || source.isNotEmpty() || display.isNotEmpty()
            val updated = if (pending) applyRule() else aliases
            if (updated != null) {
                settings.save(updated)
                open = false
            }
        }, modifier = Modifier.testTag("novel_alias_save")) { Text("保存") } },
        dismissButton = { TextButton(onClick = { open = false }) { Text("取消") } })
}
