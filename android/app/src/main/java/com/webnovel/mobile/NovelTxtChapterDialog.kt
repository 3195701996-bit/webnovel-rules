package com.webnovel.mobile

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun NovelTxtChapterDialog(
    initialRule: TxtChapterRule,
    gateway: EngineGateway,
    port: Int,
    bookKey: String,
    onClose: () -> Unit,
    onApplied: () -> Unit,
) {
    var kind by rememberSaveable { mutableStateOf(initialRule.kind) }
    var pattern by rememberSaveable { mutableStateOf(initialRule.pattern) }
    val rule = if (kind == "custom") TxtChapterRule(kind, pattern) else TxtChapterRule()
    var preview by remember(rule) { mutableStateOf<TxtChapterPreview?>(null) }
    var error by remember(rule) { mutableStateOf<String?>(null) }
    var pending by remember { mutableStateOf<String?>(null) }
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current

    fun submit() {
        if (pending != null) return
        val approved = preview
        pending = if (approved == null) "preview" else "apply"
        error = null
        focus.clearFocus()
        scope.launch {
            try {
                if (approved == null) {
                    val response = gateway.httpPost(port, bookPath(bookKey, "/txt-chapters/preview"),
                        EngineData.txtChapterPreviewBody(rule))
                    preview = TxtChapterPreview.parse(response.txtChapterResult())
                } else {
                    gateway.httpPost(port, bookPath(bookKey, "/txt-chapters/apply"),
                        EngineData.txtChapterApplyBody(rule, approved.revision)).txtChapterResult()
                    onApplied()
                }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (failure: Exception) {
                preview = null
                error = failure.message ?: "请求失败，请重新预览。"
            } finally {
                pending = null
            }
        }
    }

    AlertDialog(
        onDismissRequest = { if (pending != "apply") onClose() },
        title = { Text("调整分章") },
        text = {
            LazyColumn(Modifier.fillMaxWidth().heightIn(max = 400.dp).testTag("novel_txt_chapter_form"),
                verticalArrangement = Arrangement.spacedBy(8.dp)) {
                item {
                    Text("从导入的 TXT 识别章节标题。核对预览后，点「应用分章」更新目录。")
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        FilterChip(selected = kind == "default", enabled = pending == null,
                            onClick = { kind = "default" }, label = { Text("默认规则") })
                        FilterChip(selected = kind == "custom", enabled = pending == null,
                            onClick = { kind = "custom" }, label = { Text("自定义规则") })
                    }
                    if (kind == "custom") {
                        OutlinedTextField(value = pattern, onValueChange = { pattern = it },
                            modifier = Modifier.fillMaxWidth(), singleLine = true, enabled = pending == null,
                            label = { Text("标题正则表达式") }, placeholder = { Text("例如：测点[0-9]+") },
                            supportingText = { Text("表达式匹配整行标题。") })
                    }
                }
                error?.let { message -> item { Text(message, color = MaterialTheme.colorScheme.error) } }
                preview?.let { result ->
                    item {
                        Text(if (result.count == 0) "未识别到章节，请调整规则。"
                            else if (result.truncated) "共 ${result.count} 章，预览前 ${result.chapters.size} 章"
                            else "共 ${result.count} 章", style = MaterialTheme.typography.titleSmall)
                    }
                    items(result.chapters) { chapter ->
                        Column {
                            Text("第 ${chapter.line} 行 · ${chapter.name}", style = MaterialTheme.typography.titleSmall)
                            Text(chapter.excerpt, style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
        },
        confirmButton = {
            TextButton(onClick = ::submit, enabled = pending == null && (kind != "custom" || pattern.isNotBlank()) &&
                preview?.count != 0) {
                Text(when (pending) {
                    "apply" -> "正在应用…"
                    "preview" -> "正在预览…"
                    else -> if (preview == null) "预览分章" else "应用分章"
                })
            }
        },
        dismissButton = { TextButton(onClick = onClose, enabled = pending != "apply") { Text("取消") } },
    )
}
