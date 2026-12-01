@file:OptIn(ExperimentalLayoutApi::class, ExperimentalMaterial3Api::class)

package com.webnovel.mobile

import android.app.Activity
import android.content.ContextWrapper
import android.view.WindowManager.LayoutParams
import androidx.compose.ui.platform.LocalContext
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel

@Composable
internal fun SourceRuleEditorScreen(gateway: MangaSearchGateway, port: Int, uid: String, back: () -> Unit) {
    val host = LocalContext.current
    DisposableEffect(host) {
        val window = generateSequence(host) { (it as? ContextWrapper)?.baseContext }
            .filterIsInstance<Activity>().firstOrNull()?.window
        val previous = window?.attributes?.softInputMode
        if (window != null && previous != null) {
            window.setSoftInputMode((previous and LayoutParams.SOFT_INPUT_MASK_ADJUST.inv()) or LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        }
        onDispose { if (previous != null) window.setSoftInputMode(previous) }
    }
    val draft: SourceRuleDraft = viewModel()
    LaunchedEffect(uid, port) { draft.open(gateway, port, uid) }
    val focus = LocalFocusManager.current
    var leaving by rememberSaveable(uid) { mutableStateOf(false) }
    fun leave() { draft.clear(); back() }
    fun navigateBack() {
        when {
            draft.preview != null -> draft.dismissPreview()
            draft.request == RuleRequest.Save -> Unit
            draft.dirty -> leaving = true
            else -> leave()
        }
    }
    BackHandler(onBack = ::navigateBack)
    if (leaving) AlertDialog(onDismissRequest = { leaving = false }, title = { Text("放弃未保存的规则？") },
        confirmButton = { TextButton(onClick = ::leave) { Text("放弃并返回") } },
        dismissButton = { TextButton(onClick = { leaving = false }) { Text("继续编辑") } })

    val src = draft.source
    val stage = draft.stage
    val cells = stage?.fields?.associateWith { draft.field(stage.id, it) }.orEmpty()
    val sample = stage?.let { draft.sample }
    val result = draft.preview
    val list = rememberLazyListState()
    val busy = draft.request
    val editable = busy == null
    Scaffold(modifier = Modifier.imePadding(), bottomBar = {
        if (src != null && stage != null && sample != null && result == null) Surface(tonalElevation = 2.dp) {
            Box(Modifier.fillMaxWidth().navigationBarsPadding(), contentAlignment = Alignment.Center) {
                FlowRow(Modifier.widthIn(max = 760.dp).fillMaxWidth().padding(horizontal = 12.dp),
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Button(enabled = busy == null && sample.ready,
                        onClick = { focus.clearFocus(); draft.runPreview(gateway, port) }, modifier = Modifier.testTag("rule_preview")) {
                        Text(if (busy == RuleRequest.Preview) "正在试跑…" else "试跑本阶段")
                    }
                    OutlinedButton(enabled = busy == null && !src.adapter && !draft.conflict && draft.stageDirty,
                        onClick = { focus.clearFocus(); draft.save(gateway, port) }, modifier = Modifier.testTag("rule_save")) {
                        Text(if (busy == RuleRequest.Save) "保存中…" else "保存本阶段")
                    }
                }
            }
        }
    }) { padding ->
        Box(Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding), contentAlignment = Alignment.TopCenter) {
            if (result != null) {
                RuleResults(src?.name.orEmpty(), stage?.label.orEmpty(), result, draft::dismissPreview)
                return@Box
            }
            LazyColumn(Modifier.widthIn(max = 760.dp).fillMaxSize().testTag("rule_editor"), state = list,
                contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                item {
                    TextButton(onClick = ::navigateBack, enabled = busy != RuleRequest.Save) { Text("返回书源管理") }
                    Text(src?.name ?: uid, style = MaterialTheme.typography.headlineSmall)
                    Text("规则编辑与试跑", Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
                }
                if (src == null || stage == null || sample == null) {
                    item {
                        if (busy == RuleRequest.Load) Text("正在读取规则…")
                        else {
                            Text(draft.message)
                            TextButton(onClick = { draft.refresh(gateway, port) }) { Text("重新读取") }
                        }
                    }
                    return@LazyColumn
                }
                item {
                    if (src.adapter) Text("此源实际采集使用内置适配器，兼容规则仅供查看和试跑。")
                    if (draft.conflict) TextButton(onClick = { draft.refresh(gateway, port) }, enabled = busy == null) { Text("核对最新规则") }
                    var menu by remember { mutableStateOf(false) }
                    Box {
                        OutlinedButton(onClick = { menu = true }, enabled = editable, modifier = Modifier.testTag("rule_stages")) {
                            Text("阶段 · ${stage.label} ▾")
                        }
                        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                            src.stages.forEach { s ->
                                DropdownMenuItem(text = { Text(s.label) }, modifier = Modifier.testTag("rule_stage_${s.id}"),
                                    onClick = { menu = false; focus.clearFocus(); draft.choose(s.id) })
                            }
                        }
                    }
                }
                if (draft.unsupportedEdits.isNotEmpty()) item {
                    Text("最新描述已移除以下字段，可复制原草稿")
                    draft.unsupportedEdits.forEach { (field, value) ->
                        SelectionContainer { Text("${field.first} / ${field.second}\n$value") }
                    }
                }
                items(stage.fields, key = { "field:${stage.id}:${it.key}" }) { f ->
                    Column {
                        RuleInput(cells.getValue(f), f.label, f.key, "rule_field_${f.key}", editable)
                        if (draft.reviewing && cells.getValue(f).text.toString() != f.rule) SelectionContainer {
                            Text("当前版本：${f.rule.ifEmpty { "（空）" }}", style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
                item {
                    Text("试跑样本", Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        FilterChip(selected = !sample.paste, enabled = editable,
                            onClick = { sample.paste = false }, label = { Text("读取地址") })
                        FilterChip(selected = sample.paste, enabled = editable,
                            onClick = { sample.paste = true }, label = { Text("粘贴响应") },
                            modifier = Modifier.testTag("rule_paste"))
                    }
                    RuleInput(sample.url, "样本地址", "", "rule_url", editable, url = true)
                }
                if (sample.paste) item {
                    RuleInput(sample.response, "粘贴 HTML / JSON 响应",
                        "直接解析粘贴的内容，使用样本地址补全相对链接。", "rule_sample", editable, lines = 3)
                }
            }
        }
    }
    // Keep save failures and revision conflicts reachable even with a long list of fields.
    if (src != null && result == null && draft.message.isNotEmpty()) {
        AlertDialog(onDismissRequest = draft::dismissMessage, text = {
            Text(draft.message, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
        }, confirmButton = {
            if (draft.conflict) TextButton(onClick = { draft.refresh(gateway, port) }) { Text("核对最新规则") }
            else TextButton(onClick = draft::dismissMessage) { Text("知道了") }
        }, dismissButton = {
            if (draft.conflict) TextButton(onClick = draft::dismissMessage) { Text("保留草稿") }
        })
    }
}

@Composable
private fun RuleInput(state: TextFieldState, label: String, hint: String, tag: String,
                      enabled: Boolean, url: Boolean = false, lines: Int = 1) {
    val interaction = remember { MutableInteractionSource() }
    BasicTextField(state = state, enabled = enabled, modifier = Modifier.fillMaxWidth().testTag(tag),
        interactionSource = interaction, textStyle = MaterialTheme.typography.bodyLarge.copy(color = MaterialTheme.colorScheme.onSurface),
        cursorBrush = SolidColor(MaterialTheme.colorScheme.primary),
        lineLimits = if (url) TextFieldLineLimits.SingleLine else TextFieldLineLimits.MultiLine(lines, maxOf(lines, 6)),
        keyboardOptions = if (url) KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Done) else KeyboardOptions.Default,
        decorator = { inner ->
            OutlinedTextFieldDefaults.DecorationBox(value = state.text.toString(), innerTextField = inner,
                enabled = enabled, singleLine = url, visualTransformation = VisualTransformation.None,
                interactionSource = interaction, label = { Text(label) },
                supportingText = if (hint.isEmpty()) null else ({ Text(hint) }))
        })
}

@Composable
private fun RuleResults(source: String, label: String, result: RulePreview, back: () -> Unit) {
    LazyColumn(Modifier.widthIn(max = 760.dp).fillMaxSize().testTag("rule_results"),
        contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            TextButton(onClick = back) { Text("返回编辑") }
            Text("$label · 试跑结果", Modifier.semantics { heading() }, style = MaterialTheme.typography.headlineSmall)
            Text(source)
            if (result.url.isNotBlank()) SelectionContainer { Text(result.url, style = MaterialTheme.typography.bodySmall) }
            Text(if (result.ok) "试跑完成" else "试跑未通过")
            val list = result.steps.find { it.key in setOf("bookList", "chapterList") }
            if (list != null && list.count > 64) {
                Text("列表共 ${list.count} 项，子字段仅抽查前 64 行。")
            } else result.inspected?.let { Text("已检查 $it 行") }
            if (result.steps.isEmpty()) Text("没有可展示的字段结果")
        }
        items(result.steps) { step ->
            HorizontalDivider()
            Text(step.label, Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
            Text(step.key, style = MaterialTheme.typography.labelSmall)
            Text(if (step.count == 0) "未命中" else "命中 ${step.count} 项")
            if (step.error.isNotBlank()) Text(step.error, color = MaterialTheme.colorScheme.error)
            step.inspected?.let { Text("检查 $it 行", style = MaterialTheme.typography.bodySmall) }
            step.examples.forEach { value -> SelectionContainer { Text(value.ifEmpty { "（空值）" }) } }
        }
    }
}
