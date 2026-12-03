package com.webnovel.mobile

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

private fun JSONArray.numbers() = List(length()) { getInt(it) }
private fun listNumbers(values: List<Int>): String {
    val ranges = mutableListOf<String>()
    var i = 0
    while (i < values.size) {
        val start = i++
        while (i < values.size && values[i] == values[i-1] + 1) i++
        if (i - start >= 3) ranges.add("${values[start]}–${values[i-1]}")
        else ranges.addAll(values.subList(start, i).map(Int::toString))
    }
    return ranges.joinToString("、")
}

@Composable
internal fun IssueCoverageScreen(gateway: MangaSearchGateway, port: Int, work: EditionRef,
                                 open: (Dest) -> Unit, close: () -> Unit) = key(work, port) {
    val scope = rememberCoroutineScope()
    val path = "/api/edition-links/issues"
    val query = work.path().substringAfter('?')
    var report by remember { mutableStateOf<JSONObject?>(null) }
    var busy by remember { mutableStateOf(false) }
    var note by remember { mutableStateOf("") }
    var mode by rememberSaveable { mutableStateOf("report") }
    var editRevision by rememberSaveable { mutableStateOf("") }
    var issue by rememberSaveable { mutableStateOf("") }
    fun run(action: suspend () -> Unit) {
        if (busy) return
        busy = true
        note = ""
        scope.launch {
            try { action() } catch (e: CancellationException) { throw e }
            catch (e: Exception) { note = e.message ?: "操作失败，可以重新读取" }
            finally { busy = false }
        }
    }
    suspend fun load() {
        report = gateway.httpText(port, "$path?$query").shelfResponse("读取收录期号")
        if (issue.isBlank()) issue = report!!.getJSONArray("known").numbers().firstOrNull()?.toString().orEmpty()
    }
    LaunchedEffect(work) { run { load() } }
    fun back() {
        if (mode == "report") close() else { mode = "report"; note = "" }
    }
    BackHandler { if (!busy) back() }
    Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        TextButton(onClick = ::back, enabled = !busy) { Text("← 返回") }
        Text("收录期号", style = MaterialTheme.typography.titleLarge)
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (note.isNotBlank()) {
            Text(note)
            TextButton(enabled = !busy, onClick = { run { load(); mode = "report" } }) { Text("重新读取收录资料") }
        }
        val data = report
        if (data != null) {
            val known = data.getJSONArray("known").numbers()
            val revision = data.getString("revision")
            val number = issue.toIntOrNull()
            val rows = data.getJSONArray("editions").shelfObjects()
            fun save(action: String, numbers: String? = null, evidence: String? = null, citation: String? = null,
                     chapter: String? = null, page: Int? = null) = run {
                val body = JSONObject().put("work", work.json()).put("revision", editRevision).put("action", action)
                    .put("numbers", numbers).put("issue", if (action == "catalog") null else number)
                    .put("evidence", evidence).put("citation", citation).put("chapter_id", chapter).put("page", page)
                report = gateway.httpPost(port, "/api/edition-links/issues", body.toString()).shelfResponse("保存收录资料")
                if (issue.isBlank()) issue = report!!.getJSONArray("known").numbers().firstOrNull()?.toString().orEmpty()
                mode = "report"
            }
            when (mode) {
                "catalog" -> {
                    var text by rememberSaveable { mutableStateOf(listNumbers(known)) }
                    OutlinedTextField(text, { text = it }, label = { Text("系列期号") }, placeholder = { Text("1–6 或 1、3、5–8") })
                    Button(enabled = !busy, onClick = { save("catalog", numbers = text) }) {
                        Text("保存系列期号")
                    }
                }
                "map" -> {
                    val own = rows.single { it.getBoolean("current") }
                    val old = own.getJSONArray("mappings").shelfObjects().find { it.getInt("issue") == number }
                    var basis by rememberSaveable { mutableStateOf(old?.getString("evidence") ?: "pending") }
                    var citation by rememberSaveable { mutableStateOf(old?.optString("citation").orEmpty()) }
                    var chapter by rememberSaveable { mutableStateOf(old?.optString("chapter_id").orEmpty()) }
                    var page by rememberSaveable { mutableStateOf(old?.optInt("page", 1)?.toString() ?: "1") }
                    var choices by remember { mutableStateOf(emptyList<JSONObject>()) }
                    var choosing by remember { mutableStateOf(false) }
                    LaunchedEffect(work) {
                        try {
                            val d = gateway.httpText(port, mangaPath(work.source, work.key, "?catalog=local")).shelfResponse("读取本地目录")
                            choices = listOf("volumes","chapters").flatMap { d.optJSONArray(it)?.shelfObjects().orEmpty() }
                        } catch (e: CancellationException) { throw e }
                        catch (_: Exception) { note = "本地目录不可用，可仅登记馆藏" }
                    }
                    Text("第 ${issue} 期 · " + own.optString("label").ifBlank { work.displayTitle })
                    if (!own.getBoolean("owned")) Text("此副本未标持有，可在作品版本中设置。")
                    for ((id, label) in listOf("pending" to "待核对", "reader" to "读者已核对", "publisher" to "出版社目录")) {
                        FilterChip(selected = basis == id, onClick = { basis = id }, label = { Text(label) })
                    }
                    if (basis == "publisher") OutlinedTextField(citation, { citation = it }, label = { Text("目录出处") })
                    val chapterName = choices.find { it.optString("id") == chapter }?.optString("name") ?: chapter
                    OutlinedButton(onClick = { choosing = true }) { Text(chapterName.ifBlank { "选择本地章节（可选）" }) }
                    if (choosing) AlertDialog(onDismissRequest = { choosing = false }, title = { Text("本地章节") },
                        text = { androidx.compose.foundation.lazy.LazyColumn {
                            item { TextButton(onClick = { chapter = ""; choosing = false }) { Text("仅登记馆藏") } }
                            items(choices.size) { i -> val ch = choices[i]
                                TextButton(onClick = { chapter = ch.getString("id"); choosing = false }) { Text(ch.optString("name",ch.getString("id"))) }
                            }
                        } }, confirmButton = { TextButton(onClick = { choosing = false }) { Text("取消") } })
                    if (chapter.isNotEmpty()) OutlinedTextField(page, { page = it }, label = { Text("起始原页") })
                    Button(enabled = !busy && (chapter.isEmpty() || (page.toIntOrNull() ?: 0) > 0), onClick = {
                        save("map", evidence = basis, citation = citation, chapter = chapter,
                            page = if (chapter.isEmpty()) null else page.toIntOrNull())
                    }) { Text("保存收录") }
                    if (old != null) TextButton(enabled = !busy, onClick = { save("remove") }) { Text("移除此期收录") }
                }
                else -> {
                    Text("已知系列期号：" + listNumbers(known).ifBlank { "待登记" })
                    TextButton(enabled = !busy, onClick = { editRevision = revision; mode = "catalog" }) { Text("编辑系列期号") }
                    if (known.isNotEmpty()) {
                        Text("缺期：" + listNumbers(data.getJSONArray("missing").numbers()).ifBlank { "无" })
                        Text("待核对：" + listNumbers(data.getJSONArray("review").numbers()).ifBlank { "无" })
                        val unknown = rows.filter { it.getBoolean("owned") && it.getJSONArray("mappings").length() == 0 }
                        if (unknown.isNotEmpty()) Text("收录范围待核对：" + unknown.joinToString("、") {
                            it.optString("label").ifBlank { it.getString("title") }
                        })
                        OutlinedTextField(issue, { issue = it }, singleLine = true, label = { Text("查看期号") })
                        if (number in known) {
                            var copies = 0
                            for (row in rows.filter { it.getBoolean("owned") }) {
                                val loc = row.getJSONArray("mappings").shelfObjects().find { it.getInt("issue") == number } ?: continue
                                copies++
                                val name = row.optString("label").ifBlank { row.getString("title") }
                                val basis = loc.getString("evidence")
                                Text(name + " · " + row.getString("source") + " · " + row.getString("key").takeLast(8))
                                Text(when (basis) { "pending" -> "待核对"; "reader" -> "读者已核对"; else -> "出版社目录 · " + loc.optString("citation") })
                                if (loc.optString("chapter_id").isBlank()) Text("尚无本地起始页")
                                else if (basis != "pending") {
                                    Button(enabled = !busy, modifier = Modifier.testTag("issue_copy:" + row.getString("key")), onClick = { run {
                                        val ref = work.copy(source=row.getString("source"), key=row.getString("key"), local=true)
                                        val route = "$path/open?" + ref.path().substringAfter('?') + "&issue=$number&revision=" + Uri.encode(revision)
                                        val dest = gateway.httpText(port,route).shelfResponse("打开原页")
                                        open(Dest.Manga(dest.getString("source"), dest.getString("key"), dest.getInt("index"),
                                            dest.getInt("page"), startChapterId=dest.getString("chapter_id"), startLabel=dest.getString("label"),
                                            localCatalog=true, requireChapterId=true))
                                    } }) { Text("打开原第 " + loc.getInt("page") + " 页") }
                                }
                            }
                            if (copies == 0) Text("没有登记收录此期的已持有副本。")
                            OutlinedButton(enabled = !busy, onClick = { editRevision = revision; mode = "map" }) { Text("编辑当前副本收录") }
                        } else Text("请选择系列内的期号")
                    }
                }
            }
        }
    }
}
