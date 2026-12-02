package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private val batchStatuses = mapOf("ready" to "可回退", "already_before" to "已是处理前版本",
    "conflict" to "当前正文有冲突", "failed" to "上次操作失败", "not_applied" to "本批未改写")
private val selectableStatuses = setOf("ready", "conflict", "failed")
private fun JSONObject.batchItems(): List<JSONObject> = getJSONArray("items").let { a ->
    List(a.length(), a::getJSONObject)
}
private fun HttpText.checkedBatch(): JSONObject {
    check(ok) { EngineData.httpErrorMessage(body, "读取或恢复失败（HTTP $code）") }
    return JSONObject(body).also { check(it.optBoolean("ok", true)) }
}
private fun digestShort(row: JSONObject, key: String) = row.optString(key).take(12).ifEmpty { "无法读取" }

@Composable
internal fun CleaningBatchesDialog(gateway: EngineGateway, port: Int, book: String,
                                   initialBatch: String = "", onChanged: () -> Unit, close: () -> Unit) {
    val (batch, setBatch) = rememberSaveable(book, initialBatch) { mutableStateOf(initialBatch) }
    val (chapter, setChapter) = rememberSaveable(book, batch) { mutableStateOf("") }
    val (page, setPage) = rememberSaveable(chapter) { mutableIntStateOf(0) }
    // Only frozen batch positions enter the saved Activity state. Restore sends the snapshot's chapter IDs.
    var selected by rememberSaveable(book, batch) { mutableStateOf(arrayListOf<Int>()) }
    val (review, setReview) = rememberSaveable(book, batch) { mutableStateOf(false) }
    val (exportReview, setExportReview) = rememberSaveable(book, batch) { mutableStateOf(false) }
    var refresh by remember { mutableIntStateOf(0) }
    var result by remember(batch) { mutableStateOf<JSONObject?>(null) }
    var diff by remember(batch, chapter, page) { mutableStateOf<JSONObject?>(null) }
    var error by remember(batch, chapter, page) { mutableStateOf("") }
    var notice by rememberSaveable(batch) { mutableStateOf("") }
    var loading by remember { mutableStateOf(false) }
    var applying by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val base = bookPath(book, "/reclean/batches")
    val batchPath = "$base/${Uri.encode(batch)}"
    LaunchedEffect(book, port, batch, chapter, page, refresh) {
        error = ""; loading = true
        try {
            if (chapter.isNotEmpty()) {
                diff = gateway.httpText(port, "$batchPath/diff/${Uri.encode(chapter)}?page=$page").checkedBatch()
            } else {
                val r = gateway.httpText(port, if (batch.isEmpty()) base else batchPath)
                if (batch.isEmpty() && r.code == 404) error = "当前引擎未提供批次历史，可返回使用逐章恢复。"
                else result = r.checkedBatch()
            }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "读取失败" }
        finally { loading = false }
    }
    val rows = remember(result) { result?.batchItems().orEmpty() }
    val positions = remember(selected) { selected.toHashSet() }
    val chosen = remember(rows, positions) {
        if (positions.isEmpty()) emptyList() else rows.filter { it.getInt("index") in positions }
    }
    fun back() {
        if (applying) return
        when {
            chapter.isNotEmpty() -> setChapter("")
            review -> { setReview(false); setExportReview(false) }
            batch.isNotEmpty() -> setBatch("")
            else -> close()
        }
    }
    fun restore() {
        if (applying || (!exportReview && chosen.isEmpty())) return
        val ids = chosen.mapTo(linkedSetOf()) { it.getString("id") }
        applying = true
        scope.launch {
            try {
                val body = JSONObject()
                if (exportReview) body.put("rebuild_only", true)
                else body.put("ids", JSONArray(ids))
                val reply = gateway.httpPost(port, bookPath(book,
                    "/reclean/batches/${Uri.encode(batch)}/restore"), body.toString()).checkedBatch()
                result = reply
                setExportReview(false)
                val unresolved = reply.batchItems().filter { it.getString("id") in ids &&
                    it.getString("status") in selectableStatuses }
                if (!exportReview) selected = ArrayList(unresolved.map { it.getInt("index") })
                notice = (if (exportReview) "已核对全文导出" else "本次回退 ${reply.getInt("restored")} 章") +
                    (if (unresolved.isEmpty()) "" else "，${unresolved.size} 章仍需核对") +
                    (if (reply.optBoolean("txt_rebuilt")) "，全文导出已重建" else "")
                setReview(false)
                onChanged()
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) {
                setReview(false)
                setExportReview(false)
                notice = (e.message ?: "未收到恢复结果") + "。已保留选择，请刷新核对后重试。"
                refresh++
            } finally { applying = false }
        }
    }

    Dialog(onDismissRequest = ::back, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.widthIn(max = 680.dp).fillMaxWidth().fillMaxHeight(.92f), shape = MaterialTheme.shapes.large) {
            Column(Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(when {
                    chapter.isNotEmpty() -> "处理前后差异"
                    review && exportReview -> "核对全文导出"
                    review -> "核对批次回退"
                    batch.isNotEmpty() -> "本次清洗"
                    else -> "历次清洗"
                }, style = MaterialTheme.typography.titleLarge)
                key(batch, chapter, review, page) {
                    LazyColumn(Modifier.weight(1f).testTag("clean_batch_list"),
                        verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (error.isNotEmpty()) item { Text(error, color = MaterialTheme.colorScheme.error) }
                        if (loading) item { LinearProgressIndicator(Modifier.fillMaxWidth()) }
                        if (chapter.isNotEmpty()) {
                            item {
                                val data = diff
                                if (data?.optJSONObject("change") != null) CleaningDifference(data, page)
                                else if (data != null) Text("此章没有差异")
                            }
                            item { Row {
                                if (page > 0) TextButton({ setPage(page - 1) }) { Text("上一处差异") }
                                if (page + 1 < (diff?.optInt("total") ?: 0)) TextButton({ setPage(page + 1) }) { Text("下一处差异") }
                            } }
                        } else if (batch.isEmpty()) {
                            if (rows.isEmpty() && result != null) item { Text("尚无清洗批次。旧章仍可从「恢复清洗前原文」逐章核对。") }
                            items(rows, key = { it.getString("id") }) { entry ->
                                TextButton({ setBatch(entry.getString("id")) }, modifier = Modifier.testTag("clean_batch_" + entry.getString("id"))) {
                                    Text(entry.getString("created_at") + " · ${entry.getInt("chapter_count")} 章")
                                }
                            }
                        } else {
                            item {
                                Text(result?.optString("created_at").orEmpty())
                                if (notice.isNotEmpty()) Text(notice)
                                val exportPending = result?.optBoolean("export_pending") == true
                                if (exportPending) Text("全文导出待重建。" + result?.optString("export_error").orEmpty())
                                if (review && exportReview) Text("将用当前章节缓存重新生成全文，保留各章现有正文。")
                                else if (review) Text("将按本批次逐章核对 ${chosen.size} 章。仅当前正文仍与处理后版本一致时写回处理前正文。")
                                else if (result != null) TextButton({
                                    selected = ArrayList(rows.filter { it.getString("status") in selectableStatuses }
                                        .map { it.getInt("index") })
                                    if (selected.isNotEmpty()) setReview(true)
                                }, enabled = !loading && !applying && error.isEmpty() && rows.any { it.getString("status") in selectableStatuses }) {
                                    Text("预览整批回退")
                                }
                                if (!review && exportPending) {
                                    TextButton({
                                        setExportReview(true)
                                        setReview(true)
                                    }, enabled = !loading && !applying && error.isEmpty()) { Text("核对并重建全文导出") }
                                }
                            }
                            items(if (review && exportReview) emptyList() else if (review) chosen else rows, key = { it.getString("id") }) { row ->
                                val id = row.getString("id")
                                val position = row.getInt("index")
                                val checked = position in positions
                                val status = row.getString("status")
                                Text("目录第 ${row.getInt("index")} 项 · ${row.getString("name")}")
                                Text(batchStatuses[status] ?: "待核对")
                                Text("处理前 ${digestShort(row,"before_sha256")} · 处理后 ${digestShort(row,"after_sha256")}\n当前 ${digestShort(row,"current_sha256")}",
                                    style = MaterialTheme.typography.bodySmall)
                                row.optString("error").takeIf { it.isNotBlank() }?.let { Text(it) }
                                if (!review && (status in selectableStatuses || checked)) {
                                    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).toggleable(checked,
                                        role = Role.Checkbox, enabled = !loading && !applying) { value ->
                                        selected = ArrayList(if (value) selected + position else selected - position)
                                    }.testTag("clean_batch_pick_" + row.getInt("index")), verticalAlignment = Alignment.CenterVertically) {
                                        Checkbox(checked, null)
                                        Text("选择回退")
                                    }
                                }
                                TextButton({ setPage(0); setChapter(id) }, enabled = !applying,
                                    modifier = Modifier.testTag("clean_batch_diff_" + row.getInt("index"))) { Text("对比此章") }
                                HorizontalDivider()
                            }
                        }
                        if (!applying) item { TextButton({ refresh++ }, enabled = !loading) { Text("刷新核对") } }
                    }
                }
                if (batch.isNotEmpty() && chapter.isEmpty() && (chosen.isNotEmpty() || review)) {
                    Button({ if (review) restore() else setReview(true) },
                        enabled = !loading && !applying && error.isEmpty() && (chosen.isNotEmpty() || (exportReview && result?.optBoolean("export_pending") == true)),
                        modifier = Modifier.fillMaxWidth().testTag("clean_batch_restore")) {
                        Text(if (applying) "正在回退…" else if (review && exportReview) "确认重建全文导出"
                            else if (review) "确认回退 ${chosen.size} 章"
                            else "预览所选 ${chosen.size} 章")
                    }
                }
                TextButton(::back, enabled = !applying) {
                    Text(when {
                        batch.isEmpty() -> "关闭历次清洗"
                        chapter.isNotEmpty() && review -> "返回回退预览"
                        chapter.isNotEmpty() || review -> "返回本批次"
                        else -> "返回历次清洗"
                    })
                }
            }
        }
    }
}
