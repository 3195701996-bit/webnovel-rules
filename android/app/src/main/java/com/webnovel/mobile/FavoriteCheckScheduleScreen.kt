package com.webnovel.mobile

import android.app.TimePickerDialog
import android.app.ActivityManager
import android.content.Context
import android.os.Build
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.text.DateFormat
import java.util.Date
import java.util.Locale

private val planTime = Regex("(?:[01][0-9]|2[0-3]):[0-5][0-9]")
private fun isPlanTime(value: String) = planTime.matches(value)

private fun epochLabel(seconds: Long) = DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT)
    .format(Date(seconds * 1000))
private fun JSONArray.rows() = List(length()) { getJSONObject(it) }
private fun JSONObject.selected() = getJSONArray("shelf_ids").let { arr -> List(arr.length()) { arr.getString(it) } }

@Composable
private fun PlanToggle(label: String, checked: Boolean, enabled: Boolean, change: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).toggleable(checked, enabled, Role.Checkbox, change),
        verticalAlignment = Alignment.CenterVertically) {
        Checkbox(checked, onCheckedChange = null, enabled = enabled)
        Spacer(Modifier.width(8.dp))
        Text(label)
    }
}

@Composable
internal fun FavoriteCheckScheduleScreen(gateway: MangaSearchGateway, ep: EngineEndpoint,
                                        onOpen: (Dest) -> Unit, close: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var config by remember { mutableStateOf<JSONObject?>(null) }
    var revision by rememberSaveable { mutableIntStateOf(-1) }
    var enabled by rememberSaveable { mutableStateOf(false) }
    var clock by rememberSaveable { mutableStateOf("") }
    var folders by rememberSaveable { mutableStateOf(false) }
    var ids by rememberSaveable { mutableStateOf(arrayListOf<String>()) }
    var skip by rememberSaveable { mutableStateOf(false) }
    var reviewedLatest by rememberSaveable { mutableStateOf(false) }
    var conflict by rememberSaveable { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var message by rememberSaveable { mutableStateOf("") }
    var discard by rememberSaveable { mutableStateOf(false) }
    var showDates by rememberSaveable { mutableStateOf(false) }
    var datesRevision by remember { mutableIntStateOf(0) }

    fun accept(data: JSONObject, keepDraft: Boolean) {
        config = data
        revision = data.getInt("revision")
        if (!keepDraft) {
            enabled = data.getBoolean("enabled")
            clock = data.getString("time")
            folders = data.getString("scope") == "shelves"
            ids = ArrayList(data.selected())
            skip = data.getBoolean("skip_unread")
        }
    }

    suspend fun load(acknowledge: Boolean) {
        busy = true
        try {
            val res = gateway.httpText(ep.port, FAVORITE_PLAN)
            check(res.ok) { EngineData.httpErrorMessage(res.body, "读取失败（HTTP ${res.code}）") }
            val data = JSONObject(res.body)
            val prior = revision
            config = data
            if (!acknowledge && prior >= 0 && prior != data.getInt("revision")) {
                conflict = true
                message = "计划已在其他页面修改，草稿已保留。"
            } else {
                accept(data, keepDraft = prior >= 0)
                conflict = false
                if (acknowledge) reviewedLatest = true
                message = if (acknowledge) "已读取已保存的计划，请核对草稿后再次保存。" else ""
            }
            datesRevision++
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.message ?: "无法读取检查计划" }
        finally { busy = false }
    }
    LaunchedEffect(ep) { load(false) }
    val selected = if (folders) ids.toSet() else emptySet()
    val dirty = config?.let { enabled != it.getBoolean("enabled") || clock != it.getString("time") ||
        skip != it.getBoolean("skip_unread") || folders != (it.getString("scope") == "shelves") ||
        selected != it.selected().toSet() } == true
    fun back() { if (!busy) { if (dirty) discard = true else close() } }
    BackHandler(onBack = ::back)
    if (discard) AlertDialog(onDismissRequest = { discard = false }, title = { Text("放弃未保存的计划？") },
        confirmButton = { TextButton({ discard = false; close() }) { Text("放弃更改") } },
        dismissButton = { TextButton({ discard = false }) { Text("继续编辑") } })
    fun save() {
        if (busy || conflict) return
        scope.launch {
            busy = true
            try {
                val body = JSONObject().put("revision", revision).put("enabled", enabled).put("time", clock)
                    .put("scope", if (folders) "shelves" else "all").put("shelf_ids", JSONArray(selected.toList()))
                    .put("skip_unread", skip)
                val response = gateway.httpPost(ep.port, "/api/manga/favorites/check-schedule", body.toString())
                if (response.code == 409) conflict = true
                check(response.ok) { EngineData.httpErrorMessage(response.body, "保存失败（HTTP ${response.code}）") }
                val data = JSONObject(response.body)
                accept(data, keepDraft = false)
                reviewedLatest = false
                message = "检查计划已保存"
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.message ?: "保存失败，草稿已保留" }
            finally { busy = false }
        }
    }

    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        TextButton(::back, enabled = !busy) { Text("← 返回收件箱") }
        Text("检查计划", style = MaterialTheme.typography.headlineSmall)
        config?.let { data ->
            PlanToggle("每日检查漫画收藏", enabled, !busy) { enabled = it }
            OutlinedTextField(clock, { clock = it }, Modifier.fillMaxWidth().testTag("favorite_schedule_time"),
                enabled = !busy, singleLine = true, label = { Text("当地时间（HH:mm）") })
            TextButton({
                val initial = clock.takeIf { isPlanTime(it) } ?: data.getString("time")
                TimePickerDialog(context, { _, h, m ->
                    clock = String.format(Locale.ROOT, "%02d:%02d", h, m)
                }, initial.take(2).toInt(), initial.takeLast(2).toInt(), true).show()
            }, enabled = !busy) { Text("选择时间") }
            Text("引擎时区 · " + data.getString("timezone"))
            PlanToggle("仅检查指定收藏夹", folders, !busy) { folders = it }
            if (folders) {
                val choices = data.getJSONArray("shelves").rows().associate { it.getString("id") to it.getString("name") }
                (choices.keys + ids).forEach { id ->
                    PlanToggle(choices[id] ?: "已删除的收藏夹 · $id", id in ids, !busy) {
                        ids = ArrayList(if (it) ids + id else ids - id)
                    }
                }
            } else Text("范围 · 全部可在线查更的漫画收藏")
            PlanToggle("跳过已有未读积压的作品", skip, !busy) { skip = it }
            val validTime = isPlanTime(clock)
            if (!validTime) Text("时间请填 00:00 至 23:59。")
            if (folders && ids.isEmpty()) Text("请至少选择一个收藏夹。")
            if (reviewedLatest) {
                val names = data.getJSONArray("shelves").rows().associate { it.getString("id") to it.getString("name") }
                val savedScope = if (data.getString("scope") == "all") "全部收藏" else
                    data.selected().joinToString("、") { names[it] ?: "已删除的收藏夹 · $it" }
                Text(listOf("已保存的计划", data.getString("time"),
                    if (data.getBoolean("enabled")) "已启用" else "已关闭", savedScope,
                    if (data.getBoolean("skip_unread")) "跳过未读积压" else "含未读积压").joinToString(" · "))
            }
            Button(::save, enabled = !busy && validTime && (!folders || ids.isNotEmpty()) && !conflict,
                modifier = Modifier.testTag("favorite_schedule_save")) { Text("保存计划") }
            Text(if (data.isNull("next_run_at")) "当前计划已关闭" else
                "下次计划 · " + epochLabel(data.getLong("next_run_at")))
            val run = data.optJSONObject("last_run")
            if (run == null) Text("尚无计划检查记录") else {
                val status = mapOf("running" to "进行中", "done" to "完成", "partial" to "部分失败", "interrupted" to "已中断")
                Text("上次计划 · ${run.getString("date")} · ${status[run.getString("status")] ?: run.getString("status")}")
                Text("成功 ${run.getInt("succeeded")} · 失败 ${run.getInt("failed")} · 跳过 ${run.getInt("skipped")} · 待查 ${run.getInt("pending")}")
                if (run.optString("error").isNotBlank()) Text(run.getString("error"))
            }
            Text("系统按网络和省电状态安排后台检查，可能晚于设定时间。强行停止应用后需重新打开。")
            if (Build.VERSION.SDK_INT >= 28 && context.getSystemService(ActivityManager::class.java).isBackgroundRestricted)
                Text("系统已限制此应用的后台活动。可在系统应用设置里允许后台运行。")
        }
        if (message.isNotBlank()) Text(message)
        TextButton({ scope.launch { load(conflict) } }, enabled = !busy) {
            Text(if (conflict) "读取最新计划并保留草稿" else "刷新计划记录")
        }
        TextButton({ showDates = !showDates }) { Text(if (showDates) "收起作品日期" else "查看作品日期") }
        if (showDates) FavoritePlanDates(gateway, ep, datesRevision, onOpen)
    }
}

@Composable
private fun FavoritePlanDates(gateway: MangaSearchGateway, ep: EngineEndpoint, revision: Int, onOpen: (Dest) -> Unit) {
    var page by rememberSaveable { mutableIntStateOf(1) }
    var retry by remember { mutableIntStateOf(0) }
    var result by remember(page, retry, revision) { mutableStateOf<JSONObject?>(null) }
    var error by remember(page, retry, revision) { mutableStateOf("") }
    LaunchedEffect(ep, page, retry, revision) {
        try {
            val reply = gateway.httpText(ep.port, "$FAVORITE_PLAN/dates?page=$page")
            check(reply.ok) { EngineData.httpErrorMessage(reply.body,"无法读取日期") }
            result = JSONObject(reply.body)
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "读取失败" }
    }
    if (error.isNotEmpty()) { Text(error); TextButton({ retry++ }) { Text("重试日期") } }
    val data = result ?: return
    val current = data.getInt("page")
    Text("第 $current / ${data.getInt("pages")} 页 · ${data.getInt("total")} 部收藏")
    for (item in data.getJSONArray("items").rows()) {
        TextButton({ onOpen(Dest.MangaDetail(item.getString("source"), item.getString("comic_id"))) }) {
            Text(item.getString("title"))
        }
        Text("出版方预告 · " + if (item.isNull("publisher_next_date")) "来源未提供" else item.getString("publisher_next_date"))
        Text("历史估算 · " + if (item.isNull("estimated_next_date")) "观察记录不足" else item.getString("estimated_next_date"))
        Text("上次成功检查 · " + if (item.isNull("checked_at")) "尚无记录" else epochLabel(item.getLong("checked_at")))
    }
    Row {
        TextButton({ page = current - 1 }, enabled = current > 1) { Text("上一页") }
        TextButton({ page = current + 1 }, enabled = current < data.getInt("pages")) { Text("下一页") }
    }
}
