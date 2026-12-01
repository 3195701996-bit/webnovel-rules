@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package com.webnovel.mobile

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import org.json.JSONObject
import java.util.UUID
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private const val NOVEL_RULES_SUFFIX = "/reclean/rules"
private val emptyRule = NovelReplacement("literal", "", "")

// 最多 128 对长文本。旋转时保留草稿和文件操作，避免把整份规则塞进 Activity Bundle。
internal class RuleDraftModel : ViewModel() {
    private var session = ""
    private var work: Job? = null
    var busy by mutableStateOf(false)
        private set
    var saved by mutableStateOf<NovelRuleSet?>(null)
    var rows by mutableStateOf(emptyList<NovelReplacement>())
    var imported by mutableStateOf<List<NovelReplacement>?>(null)
    var editing by mutableStateOf<Int?>(null)
    var entry by mutableStateOf(emptyRule)
    var stale by mutableStateOf(false)
    var message by mutableStateOf("")

    fun runAction(label: String, action: suspend () -> Unit) {
        if (busy) return
        val owner = session
        busy = true
        message = label
        work = viewModelScope.launch {
            try { action() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = "${label}失败：${e.message ?: e.javaClass.simpleName}" }
            finally { if (owner == session) busy = false }
        }
    }

    fun accept(set: NovelRuleSet) {
        saved = set
        rows = set.rules
        stale = false
    }

    fun open(id: String) {
        if (id == session) return
        work?.cancel()
        session = id
        busy = false
        entry = emptyRule
        saved = null
        rows = emptyList()
        imported = null
        editing = null
        stale = false
        message = ""
    }
}

@Composable
internal fun NovelReplacementRulesScreen(
    bookKey: String, port: Int, gateway: EngineGateway,
    onClose: () -> Unit, onPreview: () -> Unit, onRecovery: () -> Unit,
) {
    val model: RuleDraftModel = viewModel()
    val visit = rememberSaveable(bookKey) { UUID.randomUUID().toString() }
    remember(visit) { model.open(visit) }
    val resolver = LocalContext.current.applicationContext.contentResolver
    val busy = model.busy
    var confirm by rememberSaveable { mutableStateOf("") }
    val saved = model.saved
    val dirty = saved != null && model.rows != saved.rules
    val editing = model.editing
    val problem = remember(model.rows) { ruleProblem(model.rows) }

    fun loadRules() = model.runAction("读取规则") {
        model.accept(readRuleSet(gateway.httpText(port, bookPath(bookKey, NOVEL_RULES_SUFFIX))))
        model.message = ""
    }
    fun saveRules() = model.runAction("保存规则") {
        val revision = requireNotNull(saved).revision
        val body = JSONObject().put("revision", revision).put("version", 1).put("rules", ruleArray(model.rows))
        val result = gateway.httpPost(port, bookPath(bookKey, NOVEL_RULES_SUFFIX), body.toString())
        if (result.code == 409) {
            model.stale = true
            model.message = runCatching { JSONObject(result.body).getString("error") }.getOrDefault("规则版本已变化")
        } else {
            model.accept(readRuleSet(result))
            model.message = "规则已保存。可预览本书正文变更。"
        }
    }
    LaunchedEffect(visit) { if (model.saved == null) loadRules() }

    val importFile = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri != null) model.runAction("导入规则") {
            val imported = withContext(Dispatchers.IO) {
                requireNotNull(resolver.openInputStream(uri)).use(::readRuleFile)
            }
            ruleProblem(imported)?.let { error(it) }
            model.imported = imported
            model.message = ""
        }
    }
    val exportFile = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        if (uri != null) model.runAction("导出规则") {
            val snapshot = model.rows
            withContext(Dispatchers.IO) {
                requireNotNull(resolver.openOutputStream(uri, "wt")).bufferedWriter(Charsets.UTF_8).use {
                    it.write(ruleDocument(snapshot).toString(2))
                }
            }
            model.message = "已导出 ${snapshot.size} 条规则。"
        }
    }
    fun back() {
        if (busy) return
        if (editing != null) {
            if (model.entry == (model.rows.getOrNull(editing) ?: emptyRule)) model.editing = null
            else confirm = "edit"
        } else if (dirty) confirm = "leave" else onClose()
    }
    BackHandler(onBack = ::back)
    Column(Modifier.fillMaxSize().safeDrawingPadding().imePadding().padding(horizontal = 16.dp)) {
        TextButton(onClick = ::back, enabled = !busy) { Text(if (editing != null) "返回规则列表" else "返回作品") }
        Text(if (editing == null) "正文替换规则" else "编辑第 ${editing + 1} 条规则",
            style = MaterialTheme.typography.titleLarge)
        if (editing != null) {
            RuleEditor(model.entry, saved?.label.orEmpty(), onCancel = ::back, onChange = { model.entry = it }, accept = {
                model.rows = model.rows.toMutableList().apply {
                    if (editing == size) add(model.entry) else set(editing, model.entry)
                }
                model.editing = null
                model.message = ""
            })
        } else {
            LazyColumn(Modifier.fillMaxSize().testTag("replacement_list"), contentPadding = PaddingValues(vertical = 8.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)) {
                item {
                    if (saved != null) {
                        Text("生效范围：${saved.label}", style = MaterialTheme.typography.titleMedium)
                        Text(if (saved.scope == "source") "同书源作品共用规则。正文变更需按书预览并确认。"
                            else "仅此书使用这些规则。正文变更需预览并确认。")
                        Text(if (dirty) "有未保存的规则草稿" else "保存规则不会改写原文。")
                    }
                    if (model.message.isNotEmpty()) Text(model.message, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                    if (model.stale) Text("草稿仍在。可先导出草稿，再重新载入最新规则。")
                    if (problem != null) Text(problem, color = MaterialTheme.colorScheme.error)
                    if (model.stale || saved == null) TextButton(enabled = !busy, onClick = {
                        if (dirty) confirm = "reload" else loadRules()
                    }) { Text("重新载入") }
                }
                if (saved != null) {
                    item {
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Button(enabled = dirty && !busy && !model.stale && problem == null, onClick = ::saveRules) { Text("保存规则") }
                            OutlinedButton(enabled = !dirty && !busy && !model.stale, onClick = onPreview) { Text("预览本书正文变更") }
                            TextButton(enabled = !dirty && !busy, onClick = onRecovery) { Text("恢复清洗前原文") }
                        }
                        HorizontalDivider()
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(enabled = !busy && model.rows.size < 128, onClick = {
                                model.entry = emptyRule
                                model.editing = model.rows.size
                            }) { Text("新增规则") }
                            TextButton(enabled = !busy, onClick = { importFile.launch(arrayOf("*/*")) }) { Text("导入 JSON") }
                            TextButton(enabled = !busy && problem == null, onClick = {
                                exportFile.launch(Export.safeFileName(bookKey, "book") + "-rules.json")
                            }) { Text("导出当前规则") }
                        }
                        if (model.rows.isEmpty()) Text("尚无替换规则，仍可使用常规净化。")
                    }
                    itemsIndexed(model.rows) { index, row ->
                        Text("第 ${index + 1} 条 · ${ruleKinds[row.kind]}", style = MaterialTheme.typography.titleSmall)
                        Text("查找：${row.find}", maxLines = 3, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                        Text(if (row.replace.isEmpty()) "移除匹配内容" else "替换为：${row.replace}", maxLines = 3,
                            overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                        FlowRow {
                            TextButton(enabled = !busy, onClick = { model.entry = row; model.editing = index }) { Text("编辑第 ${index + 1} 条") }
                            TextButton(enabled = !busy, onClick = {
                                model.rows = model.rows.toMutableList().apply { removeAt(index) }
                                model.message = "已从草稿中删除第 ${index + 1} 条。"
                            }) { Text("删除第 ${index + 1} 条") }
                        }
                        HorizontalDivider()
                    }
                }
            }
        }
    }
    model.imported?.let { pending ->
        AlertDialog(onDismissRequest = { model.imported = null }, title = { Text("用文件替换当前草稿？") },
            text = { Text("文件含 ${pending.size} 条规则，当前草稿有 ${model.rows.size} 条。导入后可编辑，再保存到「${saved?.label.orEmpty()}」。") },
            confirmButton = { TextButton(onClick = { model.rows = pending; model.imported = null }) { Text("导入到草稿") } },
            dismissButton = { TextButton(onClick = { model.imported = null }) { Text("保留当前草稿") } })
    }
    if (confirm.isNotEmpty()) AlertDialog(onDismissRequest = { confirm = "" },
        title = { Text(when (confirm) {
            "reload" -> "放弃草稿并读取最新规则？"
            "edit" -> "放弃此条编辑？"
            else -> "放弃未保存的规则？"
        }) },
        confirmButton = { TextButton(onClick = {
            val choice = confirm
            confirm = ""
            when (choice) {
                "reload" -> loadRules()
                "edit" -> model.editing = null
                else -> onClose()
            }
        }) { Text("放弃修改") } },
        dismissButton = { TextButton(onClick = { confirm = "" }) { Text("继续编辑") } })
}

@Composable
private fun RuleEditor(entry: NovelReplacement, scopeLabel: String, onCancel: () -> Unit, onChange: (NovelReplacement) -> Unit, accept: () -> Unit) {
    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(vertical = 8.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("生效范围：$scopeLabel")
        Text("匹配方式")
        ruleKinds.forEach { (kind, label) ->
            val selected = entry.kind == kind
            OutlinedButton(onClick = { onChange(entry.copy(kind = kind)) },
                modifier = Modifier.fillMaxWidth().semantics { this.selected = selected }) {
                RadioButton(selected = selected, onClick = null)
                Spacer(Modifier.width(8.dp))
                Text(label)
            }
        }
        Text(if (entry.kind == "literal") "替换每处匹配的文字。"
            else "匹配后替换整行，留空会移除整行。", style = MaterialTheme.typography.bodySmall)
        OutlinedTextField(entry.find, { onChange(entry.copy(find = it)) }, label = { Text("查找文字") },
            modifier = Modifier.fillMaxWidth().testTag("replacement_find"))
        OutlinedTextField(entry.replace, { onChange(entry.copy(replace = it)) }, label = { Text("替换文字（留空移除）") },
            modifier = Modifier.fillMaxWidth().testTag("replacement_value"))
        val problem = ruleProblem(listOf(entry))
        if (problem != null && entry.find.isNotEmpty()) Text(problem.substringAfter("："), color = MaterialTheme.colorScheme.error)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(enabled = problem == null, onClick = accept) { Text("加入草稿") }
            TextButton(onClick = onCancel) { Text("取消编辑") }
        }
    }
}
