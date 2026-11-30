package com.webnovel.mobile

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.lifecycle.compose.LifecycleResumeEffect
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.withContext
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch

internal class AdvisoryReadings {
    val results = mutableStateMapOf<AdvisoryWork, AdvisoryResult>()
    var error by mutableStateOf("")
    var retry by mutableIntStateOf(0)
    private var lastRevision = -1L

    suspend fun observe(api: AdvisoryApi, works: List<AdvisoryWork>) {
        api.revisions.collectLatest { revision ->
            error = ""
            if (lastRevision != revision) {
                results.clear()
                lastRevision = revision
            }
            results.keys.retainAll(works.toSet())
            val missing = works.filterNot(results::containsKey)
            if (missing.isEmpty()) return@collectLatest
            try {
                val fresh = api.evaluate(missing)
                currentCoroutineContext().ensureActive()
                if (api.revisions.value == revision) results.putAll(fresh)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { error = failure.message ?: "核对失败" }
        }
    }
}

@Composable
internal fun rememberAdvisories(gateway: MangaSearchGateway, ep: EngineEndpoint, works: List<AdvisoryWork>): AdvisoryReadings {
    var resumeCount by remember { mutableIntStateOf(0) }
    var wasPaused by remember { mutableStateOf(false) }
    LifecycleResumeEffect(ep) {
        if (wasPaused) resumeCount++
        onPauseOrDispose { wasPaused = true }
    }
    val api = remember(gateway, ep) { AdvisoryApi(gateway, ep.port) }
    val readings = remember(api, resumeCount) { AdvisoryReadings() }
    LaunchedEffect(readings, works, readings.retry) {
        // A save in the dialog must wake this screen even if the launcher window hasn't drawn another frame.
        withContext(Dispatchers.Main.immediate) { readings.observe(api, works) }
    }
    return readings
}

@Composable
internal fun AdvisoryStatus(readings: AdvisoryReadings, work: AdvisoryWork?, editionLabel: String = "") {
    val result = work?.let(readings.results::get) ?: return
    val label = result.label() ?: return
    Text(listOf(editionLabel, label).filter(String::isNotBlank).joinToString(" · "),
        modifier = Modifier.testTag("advisory_status_${result.status}"), style = MaterialTheme.typography.bodySmall)
}

@Composable
internal fun AdvisoryPreferencesButton(gateway: MangaSearchGateway, ep: EngineEndpoint,
                                       readings: AdvisoryReadings? = null, suggestions: List<ContentTopic> = emptyList()) {
    var open by rememberSaveable { mutableStateOf(false) }
    Column {
        TextButton({ open = true }, Modifier.testTag("advisory_preferences")) { Text("题材提示") }
        if (readings != null && readings.error.isNotEmpty()) {
            TextButton({ readings.retry++ }, Modifier.testTag("advisory_retry")) { Text("题材提示读取失败 · 重试") }
        }
    }
    if (open) AdvisoryEditor(gateway, ep, null, suggestions) { open = false }
}

@Composable
internal fun AdvisoryDetail(gateway: MangaSearchGateway, ep: EngineEndpoint, work: AdvisoryWork?) {
    val readings = rememberAdvisories(gateway, ep, listOfNotNull(work))
    var personal by rememberSaveable(work?.edition?.kind, work?.edition?.source, work?.edition?.id) { mutableStateOf(false) }
    Column {
        AdvisoryStatus(readings, work)
        Row {
            AdvisoryPreferencesButton(gateway, ep, readings, work?.evidence.orEmpty())
            if (work != null) TextButton({ personal = true }, Modifier.testTag("advisory_personal")) {
                Text("个人备注")
            }
        }
    }
    if (personal && work != null) AdvisoryEditor(gateway, ep, work) { personal = false }
}

@Composable
private fun AdvisoryEditor(gateway: MangaSearchGateway, ep: EngineEndpoint, work: AdvisoryWork?,
                           suggestions: List<ContentTopic> = emptyList(), close: () -> Unit) =
    key(ep, work?.edition) {
        val api = remember(gateway, ep) { AdvisoryApi(gateway, ep.port) }
        val scope = rememberCoroutineScope()
        var previous by rememberSaveable { mutableStateOf<ArrayList<String>?>(null) }
        var draft by rememberSaveable { mutableStateOf("") }
        var conflict by rememberSaveable { mutableStateOf<ArrayList<String>?>(null) }
        var error by rememberSaveable { mutableStateOf("") }
        var attempt by remember { mutableIntStateOf(0) }
        var saving by remember { mutableStateOf(false) }
        val topics = remember(draft) { runCatching { editorTopics(draft) } }
        LaunchedEffect(api, attempt) {
            if (previous != null) return@LaunchedEffect
            error = ""
            try {
                val existing = if (work == null) api.preferences() else api.evaluate(listOf(work)).getValue(work).personal
                draft = existing.joinToString("\n")
                previous = ArrayList(existing)
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (failure: Exception) { error = failure.message ?: "读取题材失败" }
        }

        // Keep the launcher window active while the baseline loads. Opening a second window
        // during this read can pause the lazy item's recomposer before it installs the draft.
        if (previous == null) {
            Column {
                Text(error.ifBlank { "正在读取题材…" }, Modifier.testTag("advisory_load_status"))
                Row {
                    if (error.isNotEmpty()) TextButton({ attempt++ }) { Text("重试") }
                    TextButton(close, Modifier.testTag("advisory_cancel")) { Text("取消") }
                }
            }
        } else AlertDialog(onDismissRequest = { if (!saving) close() },
            title = { Text(if (work == null) "题材提示偏好" else "个人备注") },
            text = { Column(Modifier.verticalScroll(rememberScrollState())) {
                if (work != null) Text(work.edition.label, Modifier.testTag("advisory_edition"))
                Text(if (work == null) "输入想提醒自己的题材，每行一个。清空即可关闭提示。"
                     else "输入这个版本的题材，每行一个，仅保存在本机。")
                OutlinedTextField(draft, { draft = it; error = "" },
                    modifier = Modifier.fillMaxWidth().testTag("advisory_topics"), enabled = !saving,
                    label = { Text("题材") }, minLines = 2, maxLines = 5)
                if (suggestions.isNotEmpty()) {
                    Text("从本版资料添加", style = MaterialTheme.typography.labelMedium)
                    val entered = draft.lineSequence().map(String::trim).toSet()
                    for ((topic, evidence) in suggestions.groupBy { it.topic }) {
                        TextButton(onClick = {
                            draft = (draft.trimEnd() + "\n" + topic).trimStart('\n')
                            error = ""
                        }, enabled = !saving && topic !in entered) {
                            Text(topic + "（" + evidence.joinToString("、") { advisoryOrigins.getValue(it.origin) } + "）")
                        }
                    }
                }
                val message = error.ifBlank { topics.exceptionOrNull()?.message.orEmpty() }
                if (message.isNotEmpty()) Text(message, Modifier.testTag("advisory_error"), color = MaterialTheme.colorScheme.error)
                conflict?.let { latest ->
                    Text("当前已保存：" + latest.joinToString("、").ifBlank { "（空）" })
                    TextButton({
                        previous = latest; conflict = null; error = ""
                    }) { Text("已核对，保留草稿") }
                    TextButton({
                        previous = latest; draft = latest.joinToString("\n"); conflict = null; error = ""
                    }) { Text("使用已保存的内容") }
                }
            } },
            confirmButton = { TextButton(onClick = {
                val baseline = previous ?: return@TextButton
                val selected = topics.getOrNull() ?: return@TextButton
                if (saving || conflict != null) return@TextButton
                saving = true
                scope.launch {
                    try {
                        api.save(work?.edition, selected, baseline)
                        close()
                    } catch (cancelled: CancellationException) { throw cancelled }
                    catch (changed: AdvisoryConflict) {
                        conflict = ArrayList(changed.latest)
                        error = changed.message.orEmpty()
                    } catch (failure: Exception) { error = failure.message ?: "保存失败，请重试" }
                    finally { saving = false }
                }
            }, enabled = !saving && previous != null && topics.isSuccess && conflict == null,
                modifier = Modifier.testTag("advisory_save")) { Text(if (saving) "保存中…" else "保存") } },
            dismissButton = { TextButton(close, enabled = !saving, modifier = Modifier.testTag("advisory_cancel")) { Text("取消") } })
    }
