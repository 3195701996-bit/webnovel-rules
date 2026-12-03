package com.webnovel.mobile

import android.content.Intent
import androidx.compose.ui.platform.LocalContext
import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import kotlinx.coroutines.CancellationException
import org.json.JSONObject

@Composable
fun ReaderEditionDialog(
    bookKey: String,
    get: suspend (String) -> HttpText,
    fetchEpubCover: (suspend () -> HttpText)?,
    checkEpub: suspend (options: String, revision: String) -> HttpText,
    onClose: () -> Unit,
    onOpenChapter: (Int, String) -> Unit,
    onExport: (String, String) -> Unit,
) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    // Preserve user options, but never persist a preview revision: recreating
    // the dialog must require a fresh read-only check before opening SAF.
    var clean by rememberSaveable(bookKey) { mutableStateOf(true) }
    var omit by rememberSaveable(bookKey) { mutableStateOf(false) }
    var keepMissing by rememberSaveable(bookKey) { mutableStateOf(false) }
    var vertical by rememberSaveable(bookKey) { mutableStateOf(false) }
    var format by rememberSaveable(bookKey) { mutableStateOf("txt") }
    var mail by rememberSaveable(bookKey) { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var report by remember { mutableStateOf<JSONObject?>(null) }
    var status by remember { mutableStateOf("先预览，再保存；不会修改原文缓存或原始TXT。") }
    val base = "/api/books/${Uri.encode(bookKey)}/$format"
    val options = readerEditionOptions(clean, omit, keepMissing, vertical.takeIf { format == "epub" })
    var sourceIssue by remember(base, options) { mutableStateOf<JSONObject?>(null) }
    if (mail) {
        ReaderMailDialog("/reader-mail/${Uri.encode(bookKey)}?format=$format&$options") { mail = false }
        return
    }
    val preview = report
    var checking by remember(preview) { mutableStateOf(false) }
    var broken by remember(preview) { mutableStateOf(false) }
    var inspection by remember(preview) { mutableStateOf<JSONObject?>(null) }
    var warningsExpanded by remember(inspection) { mutableStateOf(false) }
    var reviewExpanded by remember(inspection) { mutableStateOf(false) }
    LaunchedEffect(checking, preview) {
        if (!checking || preview == null) return@LaunchedEffect
        val revision = preview.getString("revision")
        try {
            val response = checkEpub(options, revision)
            if (report !== preview) return@LaunchedEffect
            if (response.code == 409 || response.code == 400) report = null
            val data = JSONObject(response.body)
            if (!response.ok) sourceIssue = data.optJSONObject("issue")
            require(response.ok) { data.optString("error", "HTTP ${response.code}") }
            val passed = data.getBoolean("passed")
            require(data.opt("ok") == true && data.getString("revision") == revision &&
                data.getInt("chapter_count") == preview.getInt("exported_count") &&
                passed == (data.getJSONArray("issues").length() == 0) &&
                (!passed || data.getJSONArray("chapters").length() == data.getInt("chapter_count"))) {
                "检查报告与预览不符"
            }
            inspection = data
            broken = !passed
            status = if (passed) "结构检查通过，共 ${data.getInt("chapter_count")} 章。"
                else "结构检查发现 ${data.getJSONArray("issues").length()} 项问题。"
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            status = "成品检查失败：${error.message}"
        } finally {
            checking = false
        }
    }
    suspend fun refreshPreview(fetchCover: Boolean = false) {
        if (busy || checking) return
        busy = true
        sourceIssue = null
        status = if (fetchCover) "正在下载书源封面…" else "正在生成只读预览…"
        try {
            if (fetchCover) {
                val response = fetchEpubCover?.invoke() ?: return
                require(response.ok) { JSONObject(response.body).optString("error", "封面下载失败") }
                report = null
            }
            val response = get("$base/preview?$options")
            val data = JSONObject(response.body)
            if (!response.ok) sourceIssue = data.optJSONObject("issue")
            require(response.ok) { data.optString("error", "HTTP ${response.code}") }
            require(data.opt("ok") == true && data.opt("clean") == clean && data.opt("omit_promotions") == omit) { "预览选项不一致" }
            require(format != "epub" || data.opt("vertical") == vertical) { "预览排版与选择不一致" }
            require(Regex("[0-9a-f]{64}").matches(data.getString("revision"))) { "预览版本无效" }
            for (name in listOf("exported", "omitted", "missing")) {
                val count = data.getInt("${name}_count")
                val array = data.getJSONArray(if (name == "exported") "chapters" else name)
                require(count >= 0 && count == array.length()) { "预览数量不一致" }
            }
            require((!keepMissing && !data.has("keep_missing")) || data.opt("keep_missing") == keepMissing) { "预览的缺章选项不一致" }
            require(data.editionCounts(keepMissing).available > 0) { "没有本地正文章节" }
            report = data; status = "预览已就绪，请核对后保存。正文若再变化，导出会拒绝并要求重新预览。"
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (error: Exception) {
            if (!fetchCover) report = null
            status = if (fetchCover) "下载封面失败：${error.message}" else "预览失败：${error.message}"
        } finally { busy = false }
    }
    val rows = buildList {
        preview?.optJSONArray("omitted")?.let { entries ->
            for (index in 0 until minOf(entries.length(), 100)) {
                val row = entries.optJSONObject(index) ?: continue
                add("排除目录第${row.optInt("source_index")}项 · ${row.optString("name")}")
            }
        }
        preview?.optJSONArray("missing")?.let { entries ->
            for (index in 0 until minOf(entries.length(), 100)) {
                val row = entries.getJSONObject(index)
                add("${row.missingLabel(keepMissing)} · 原目录第${row.getInt("source_index")}项 · ${row.optString("name")}")
            }
        }
        preview?.optJSONArray("chapters")?.let { entries ->
            for (index in 0 until minOf(entries.length(), 20)) {
                val row = entries.optJSONObject(index) ?: continue
                add("${row.optString("heading")}（原目录第${row.optInt("source_index")}项）")
            }
        }
    }
    AlertDialog(
        onDismissRequest = { if (!busy) onClose() },
        title = { Text("导出电子书") },
        text = {
            LazyColumn(Modifier.heightIn(max = 360.dp).testTag("reader_edition_preview_list")) {
                item {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    listOf("txt" to "TXT", "epub" to "EPUB 章节目录").forEach { (value, label) ->
                        FilterChip(selected = format == value, enabled = !busy, onClick = {
                            if (format != value) {
                                format = value
                                report = null
                                status = "格式已变更，请重新预览。"
                            }
                        }, label = { Text(label) }, modifier = Modifier.testTag("reader_edition_format_$value"))
                    }
                }
                TextButton(onClick = { mail = true }, enabled = !busy && !checking,
                    modifier = Modifier.testTag("reader_mail_open")) { Text("发送到阅读器") }
                if (format == "epub") {
                    TextButton(enabled = !busy && !checking, onClick = {
                        ctx.startActivity(Intent(ctx, EpubUpdateActivity::class.java).putExtra("key", bookKey)
                            .putExtra("clean", clean).putExtra("omit", omit).putExtra("vertical", vertical)
                            .putExtra("keep_missing", keepMissing))
                    }, modifier = Modifier.testTag("epub_update_entry")) { Text("更新已有 EPUB") }
                    FilterChip(
                        selected = vertical, enabled = !busy,
                        onClick = { vertical = !vertical; report = null; status = "排版已变更，请重新预览。" },
                        label = { Text("竖排阅读（从右向左翻页）") },
                        modifier = Modifier.testTag("reader_edition_vertical"),
                    )
                }
                Text("使用连续章节编号及标准标题，原始目录和阅读记录不变。", style = MaterialTheme.typography.bodySmall)
                Row {
                    Checkbox(clean, onCheckedChange = { clean = it; report = null; status = "选项已变更，请重新预览。" },
                        enabled = !busy, modifier = Modifier.testTag("reader_edition_clean"))
                    Text("去除正文中的已知广告", Modifier.padding(top = 12.dp), style = MaterialTheme.typography.bodySmall)
                }
                Row {
                    Checkbox(omit, onCheckedChange = { omit = it; report = null; status = "选项已变更，请重新预览。" },
                        enabled = !busy, modifier = Modifier.testTag("reader_edition_omit"))
                    Text("排除明确推广独立页（仅影响本次导出）", Modifier.weight(1f).padding(top = 12.dp), style = MaterialTheme.typography.bodySmall)
                }
                Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("reader_edition_keep_missing")
                    .toggleable(keepMissing, enabled = !busy, role = Role.Checkbox) {
                        keepMissing = it
                        report = null
                        status = "选项已变更，请重新预览。"
                    }, verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(keepMissing, onCheckedChange = null, enabled = !busy)
                    Text("保留缺章占位", Modifier.padding(start = 8.dp), style = MaterialTheme.typography.bodySmall)
                }
                Text(status, Modifier.testTag("reader_edition_status"), style = MaterialTheme.typography.bodySmall)
                sourceIssue?.let { ChapterIssueLink(it, onOpenChapter) }
                if (preview != null) {
                    if (format == "epub") {
                        TextButton(enabled = !busy && !checking, onClick = {
                            if (!busy && !checking) {
                                inspection = null
                                checking = true
                                status = "正在生成 EPUB 并检查目录、章节和插图…"
                            }
                        }, modifier = Modifier.testTag("reader_edition_check")) { Text("检查 EPUB 成品") }
                    }
                    preview.optJSONArray("auto_retained")?.takeIf { it.length() > 0 }?.let { rows ->
                        Text("有 ${rows.length()} 章清洗后会变空，已纳入原文。")
                        for (i in 0 until minOf(rows.length(), 20)) {
                            val item = rows.getJSONObject(i)
                            Text("保留目录第${item.optInt("source_index")}项：${item.optString("name")}")
                        }
                    }
                    if (format == "epub" && preview.has("illustration_count")) {
                        val cover = if (preview.optBoolean("has_cover")) "含原书封面" else preview.optString("cover_notice")
                        Text("$cover · 正文插图 ${preview.optInt("illustration_count")} 处 · 图像文件 ${preview.optInt("image_file_count")} 个",
                            style = MaterialTheme.typography.bodySmall)
                    }
                    if (format == "epub" && fetchEpubCover != null && preview.optBoolean("can_fetch_cover")) {
                        TextButton(enabled = !busy && !checking, onClick = { scope.launch { refreshPreview(fetchCover = true) } }) {
                            Text("下载书源封面")
                        }
                    }
                    if (preview.optInt("unavailable_image_count") > 0) {
                        Text("另有 ${preview.getInt("unavailable_image_count")} 处插图仅保留文字说明。")
                    }
                    if (preview.optInt("kept_count") > 0) Text("按保留设置纳入原文 ${preview.optInt("kept_count")} 章")
                    Text("将导出 ${preview.optInt("exported_count")} 章 · 排除 ${preview.optInt("omitted_count")} 项 · 本地缺失 ${preview.optInt("missing_count")} 章",
                        style = MaterialTheme.typography.bodySmall)
                    Text(preview.editionCounts(keepMissing).label, style = MaterialTheme.typography.bodySmall)
                    if (preview.optInt("missing_count") > 0) Text("这是部分导出，缺失章节不会补下载。", style = MaterialTheme.typography.labelSmall)
                    Text("最多展示 100 个排除项、100 个缺章和 20 个导出章节标题。", style = MaterialTheme.typography.labelSmall)
                }
                }
                inspection?.takeUnless { checking }?.let { result ->
                    result.optJSONObject("accessibility")?.let { audit ->
                        val warnings = audit.getJSONArray("warnings")
                        val review = audit.getJSONArray("review")
                        val coverage = if (audit.optInt("documents_checked") < audit.optInt("documents_expected")) "部分文档无法读取。" else ""
                        item { Text(if (audit.optInt("documents_checked") == 0) "未能检查插图说明，请先检查 EPUB 结构。" else coverage + "插图文字说明：${warnings.length()} 项告警，${review.length()} 项待人工核对。") }
                        for ((label, entries) in listOf("查看告警" to warnings, "核对说明与原图" to review)) {
                            if (entries.length() == 0) continue
                            val isWarning = entries === warnings
                            item {
                                TextButton(onClick = {
                                    if (isWarning) warningsExpanded = !warningsExpanded else reviewExpanded = !reviewExpanded
                                }) { Text("$label（${entries.length()}）") }
                            }
                            if (if (isWarning) warningsExpanded else reviewExpanded) {
                                items(entries.length()) { i ->
                                    val entry = entries.getJSONObject(i)
                                    Column {
                                        Text(entry.getString("message"), style = MaterialTheme.typography.bodySmall)
                                        ChapterIssueLink(entry, onOpenChapter, "reader_edition_audit_open_")
                                    }
                                }
                            }
                        }
                    }
                    val entries = result.getJSONArray(if (result.getBoolean("passed")) "chapters" else "issues")
                    items(entries.length()) { i ->
                        val entry = entries.getJSONObject(i)
                        Column {
                            Text(entry.optString("message", entry.optString("heading")),
                                style = MaterialTheme.typography.bodySmall)
                            ChapterIssueLink(entry, onOpenChapter)
                        }
                    }
                }
                items(rows) { Text(it, style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(vertical = 4.dp)) }
            }
        },
        confirmButton = {
            TextButton(enabled = !busy && !checking && !broken, onClick = {
                if (preview != null) {
                    onExport("$base?layout=reader&$options&revision=${preview.getString("revision")}", format)
                } else scope.launch { refreshPreview() }
            }, modifier = Modifier.testTag("reader_edition_confirm")) { Text(if (busy) "预览中…" else if (preview == null) "生成预览" else "保存阅读版") }
        },
        dismissButton = { TextButton(onClick = onClose, enabled = !busy, modifier = Modifier.testTag("reader_edition_cancel")) { Text("取消") } },
    )
}

@Composable
private fun ChapterIssueLink(entry: JSONObject, open: (Int, String) -> Unit, tagPrefix: String = "reader_edition_open_") {
    val index = entry.optInt("source_index")
    val url = entry.optString("chapter_url")
    if (index > 0 && url.isNotEmpty()) {
        TextButton(onClick = { open(index, url) }, modifier = Modifier.testTag("$tagPrefix$index")) {
            Text("打开原目录第${index}项 · ${entry.optString("name")}")
        }
    }
}
