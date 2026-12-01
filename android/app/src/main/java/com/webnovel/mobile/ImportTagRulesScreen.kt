@file:OptIn(ExperimentalLayoutApi::class)
package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

// Keep the review and its exact edition identities across window changes without filling the saved-state Bundle.
internal class ImportTagSelection : ViewModel() {
    val preview = mutableStateOf<TagPreview?>(null)
    val selected = mutableStateOf(emptySet<ActivityBook>())
}

@Composable
internal fun AutoTagRulesScreen(gateway: MangaSearchGateway, ep: EngineEndpoint, back: () -> Unit) {
    val api = remember(gateway, ep) { ImportTagApi(gateway, ep.port) }
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    var config by remember { mutableStateOf<ImportTagConfig?>(null) }
    var editing by rememberSaveable { mutableStateOf(false) }
    var deleting by rememberSaveable { mutableStateOf(false) }
    var id by rememberSaveable { mutableStateOf("") }
    var source by rememberSaveable { mutableStateOf("") }
    var type by rememberSaveable { mutableStateOf("") }
    var labels by rememberSaveable { mutableStateOf("") }
    var revision by rememberSaveable { mutableLongStateOf(-1) }
    val selection: ImportTagSelection = viewModel(key = "import-tag-preview:${ep.instanceId}")
    var preview by selection.preview
    var chosen by selection.selected
    var busy by remember { mutableStateOf(false) }
    var conflict by rememberSaveable { mutableStateOf(false) }
    var message by rememberSaveable { mutableStateOf("") }
    var discard by remember { mutableStateOf(false) }
    var query by rememberSaveable { mutableStateOf("") }
    val draft = ImportTagRule(id, source.trim(), type, labels.lines().map(String::trim).filter(String::isNotEmpty).distinct())
    val stored = config?.rules?.find { it.id == id }
    val emptyRule = ImportTagRule("", "", "", emptyList())

    fun run(block: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch {
            try { block() }
            catch (e: CancellationException) { throw e }
            catch (e: TagConflict) {
                preview = null
                chosen = emptySet()
                conflict = true
                message = "${e.message}。草稿已保留，请读取最新规则。"
            }
            catch (e: Exception) { message = e.message ?: "读取规则失败，请重试。" }
            finally { busy = false }
        }
    }
    fun load() = run {
        val fresh = api.rules()
        config = fresh
        if (conflict) {
            revision = fresh.revision
            conflict = false
            message = "已读取最新规则，请核对草稿并重新预览。"
        }
    }
    LaunchedEffect(api) { load() }

    fun edit(rule: ImportTagRule, remove: Boolean) {
        revision = config?.revision ?: return
        editing = true
        deleting = remove
        id = rule.id
        source = rule.source
        type = rule.type
        labels = rule.tags.joinToString("\n")
        query = ""
        chosen = emptySet()
        preview = null
        conflict = false
        message = ""
    }
    fun leaveEditor() {
        editing = false
        conflict = false
        preview = null
        chosen = emptySet()
        message = ""
    }
    fun goBack() {
        if (!busy) when {
            preview != null -> { preview = null; chosen = emptySet(); message = "" }
            editing && !deleting && draft != (stored ?: emptyRule) -> discard = true
            editing -> leaveEditor()
            else -> back()
        }
    }
    BackHandler { goBack() }
    val report = preview
    val visible = remember(report, query) {
        val term = query.trim()
        report?.rows.orEmpty().filter { term.isEmpty() || it.title.contains(term, true) ||
            it.work.key.contains(term, true) || it.work.source.contains(term, true) }
    }
    Scaffold(modifier = Modifier.imePadding(), bottomBar = {
        Surface(tonalElevation = 2.dp) {
            Box(Modifier.fillMaxWidth().navigationBarsPadding(), contentAlignment = Alignment.Center) {
                FlowRow(Modifier.widthIn(max = 840.dp).fillMaxWidth().padding(horizontal = 12.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    when {
                        config == null || conflict -> Button(onClick = ::load, enabled = !busy) { Text("读取最新规则") }
                        !editing -> Button(onClick = { edit(emptyRule, false) }) { Text("新建规则") }
                        id.isNotEmpty() && stored == null -> if (!deleting) Button(onClick = {
                            id = ""; message = "已将草稿转为新规则，请重新预览。"
                        }) { Text("作为新规则") }
                        report == null -> Button(onClick = {
                            run { preview = api.preview(revision, draft, deleting); chosen = emptySet(); message = "" }
                        }, enabled = !busy && draft.tags.isNotEmpty() && (draft.source.isNotEmpty() || type.isNotEmpty())) {
                            Text(if (deleting) "预览移除" else "预览影响")
                        }
                        else -> Button(enabled = !busy, onClick = {
                            run {
                                config = api.apply(report, draft, deleting, chosen)
                                leaveEditor()
                                message = if (deleting) "规则已移除。" else "规则已保存。"
                            }
                        }) { Text(if (deleting) "确认移除规则" else if (chosen.isEmpty()) "仅保存规则" else "保存并回填（${chosen.size}）") }
                    }
                    TextButton(onClick = ::goBack, enabled = !busy) { Text(if (report != null) "返回核对" else "返回") }
                }
            }
        }
    }) { pad ->
        Box(Modifier.fillMaxSize().padding(pad), contentAlignment = Alignment.TopCenter) {
            key(editing, report != null) {
                LazyColumn(Modifier.widthIn(max = 840.dp).fillMaxSize().testTag("auto_tags_list"),
                    contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    item {
                        Text(when {
                            !editing -> "自动标签"
                            deleting -> "移除自动标签规则"
                            report != null -> "预览规则影响"
                            id.isEmpty() -> "新建自动标签规则"
                            else -> "编辑自动标签规则"
                        }, style = MaterialTheme.typography.headlineSmall)
                        if (message.isNotBlank()) Text(message, modifier = Modifier.testTag("auto_tag_status"))
                        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                    }
                    if (!editing) {
                        if (config?.rules?.isEmpty() == true) item { Text("还没有规则。可按来源或导入类型给新入库的作品添加标签。") }
                        items(config?.rules.orEmpty(), key = { it.id }) { rule ->
                            Column(Modifier.fillMaxWidth().testTag("auto_tag_rule_${rule.id}")) {
                                Text(rule.tags.joinToString("、"), style = MaterialTheme.typography.titleMedium)
                                Text(rule.source.ifBlank { "不限来源" } + " · " + tagTypeLabel(rule.type))
                                Row {
                                    TextButton(onClick = { edit(rule, false) }, enabled = !busy) { Text("编辑") }
                                    TextButton(onClick = { edit(rule, true) }, enabled = !busy) { Text("移除规则") }
                                }
                                HorizontalDivider()
                            }
                        }
                    } else if (report == null && !deleting) {
                        item { OutlinedTextField(source, { source = it }, modifier = Modifier.fillMaxWidth().testTag("auto_tag_source"),
                            enabled = !busy, singleLine = true, label = { Text("来源标识（可选）") },
                            supportingText = { Text("例如 local 为本地小说，local_cbz 为本地漫画。填写的条件须同时满足。") }) }
                        item { TagSourcePicker(api, enabled = !busy) { source = it } }
                        item {
                            Text("导入类型")
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                (listOf("") + config?.types.orEmpty()).distinct().forEach { value ->
                                    FilterChip(selected = type == value, onClick = { type = value }, enabled = !busy,
                                        label = { Text(tagTypeLabel(value)) }, modifier = Modifier.testTag("auto_tag_type_$value"))
                                }
                            }
                        }
                        item { OutlinedTextField(labels, { labels = it }, modifier = Modifier.fillMaxWidth().testTag("auto_tag_labels"),
                            enabled = !busy, label = { Text("赋予标签（每行一个）") }, minLines = 2) }
                        if (stored != null && message.isNotEmpty()) item {
                            Text("现有规则 · ${stored.source.ifEmpty { "不限来源" }} · ${tagTypeLabel(stored.type)} · ${stored.tags.joinToString("、")}")
                        }
                    } else {
                        item {
                            Text(draft.tags.joinToString("、"), style = MaterialTheme.typography.titleMedium)
                            Text(draft.source.ifEmpty { "不限来源" } + " · " + tagTypeLabel(draft.type))
                            Text(if (deleting) "移除规则将撤回它贡献的关联，手工保留的标签继续保留。"
                                else "勾选要补加标签的旧书。规则失效的关联会撤回，手工标签继续保留。")
                            report?.let { Text("涉及 ${it.rows.size} 部作品 · 已选 ${chosen.size} 部") }
                        }
                        if (report?.rows?.isNotEmpty() == true) item {
                            OutlinedTextField(query, { query = it }, singleLine = true, modifier = Modifier.fillMaxWidth()
                                .testTag("auto_tag_review_filter"), keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                                keyboardActions = KeyboardActions(onSearch = { focus.clearFocus() }), label = { Text("按书名、来源或版本标识筛选") })
                            if (visible.isEmpty()) Text("没有匹配作品。")
                        }
                        items(visible) { row ->
                            val selectable = !deleting && row.add.isNotEmpty()
                            val selected = row.work in chosen
                            Column(if (selectable) Modifier.fillMaxWidth().toggleable(value = selected,
                                enabled = !busy, role = Role.Checkbox) {
                                chosen = if (it) chosen + row.work else chosen - row.work
                            }.padding(vertical = 6.dp) else Modifier.fillMaxWidth()) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    if (selectable) Checkbox(checked = selected, onCheckedChange = null)
                                    Text(row.title, style = MaterialTheme.typography.titleMedium)
                                }
                                Text((if (row.work.kind == "novel") "小说" else "漫画") + " · " +
                                    row.work.source.takeIf { it.isNotBlank() }?.let { "$it · " }.orEmpty() + row.work.key,
                                    style = MaterialTheme.typography.bodySmall)
                                if (row.add.isNotEmpty()) Text("可回填 · ${row.add.joinToString("、")}")
                                if (row.remove.isNotEmpty()) Text("撤回关联 · ${row.remove.joinToString("、")}")
                                HorizontalDivider()
                            }
                        }
                    }
                }
            }
        }
    }
    if (discard) AlertDialog(onDismissRequest = { discard = false }, title = { Text("放弃规则草稿？") },
        confirmButton = { TextButton(onClick = { discard = false; leaveEditor() }) { Text("放弃") } },
        dismissButton = { TextButton(onClick = { discard = false }) { Text("继续编辑") } })
}

@Composable
private fun TagSourcePicker(api: ImportTagApi, enabled: Boolean, select: (String) -> Unit) {
    val focus = LocalFocusManager.current
    var open by rememberSaveable { mutableStateOf(false) }
    TextButton(enabled = enabled, onClick = { focus.clearFocus(); open = true }) { Text("从已入库来源选择") }
    if (!open) return
    var rows by remember { mutableStateOf<List<String>?>(null) }
    var error by remember { mutableStateOf("") }
    var query by rememberSaveable { mutableStateOf("") }
    var attempt by remember { mutableIntStateOf(0) }
    LaunchedEffect(api, attempt) {
        error = ""
        try { rows = api.sources() }
        catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "读取来源失败。" }
    }
    AlertDialog(onDismissRequest = { open = false }, title = { Text("已入库来源") }, text = {
        val matches = rows?.filter { it.contains(query.trim(), ignoreCase = true) }
        LazyColumn(Modifier.fillMaxWidth().heightIn(max = 360.dp).testTag("auto_tag_sources")) {
            item { OutlinedTextField(query, { query = it }, singleLine = true, label = { Text("筛选来源标识") }) }
            when {
                error.isNotEmpty() -> item {
                    Text(error)
                    TextButton(onClick = { attempt++ }) { Text("重试") }
                }
                matches == null -> item { LinearProgressIndicator() }
                matches.isEmpty() -> item { Text("没有匹配来源，也可返回手动填写。") }
                else -> items(matches, key = { it }) { entry ->
                    TextButton(onClick = { select(entry); open = false }, modifier = Modifier.fillMaxWidth()) { Text(entry) }
                }
            }
        }
    }, confirmButton = { TextButton(onClick = { open = false }) { Text("返回规则") } })
}
