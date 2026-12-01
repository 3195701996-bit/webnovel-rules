package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.runtime.*
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

internal data class RuleField(val key: String, val label: String, val rule: String)
internal data class RuleStage(val id: String, val label: String, val fields: List<RuleField>)
internal data class RuleSource(val uid: String, val name: String, val revision: Any, val baseUrl: String,
                               val adapter: Boolean, val stages: List<RuleStage>)
internal class RuleSample(base: String) {
    val url = TextFieldState(base)
    val response = TextFieldState()
    var paste by mutableStateOf(false)
    val ready get() = url.text.isNotBlank() && (!paste || response.text.isNotBlank())
}
internal data class RuleStep(val key: String, val label: String, val count: Int, val examples: List<String>,
                             val error: String, val inspected: Int?)
internal data class RulePreview(val stage: String, val ok: Boolean, val url: String, val steps: List<RuleStep>,
                                val inspected: Int?)

private fun <T> JSONArray.rows(transform: (JSONObject) -> T) = (0 until length()).map { transform(getJSONObject(it)) }

private fun readSource(data: JSONObject, uid: String): RuleSource {
    require(data.getString("uid") == uid) { "返回的书源不匹配" }
    val stages = data.getJSONArray("stages").rows { s ->
        val fields = s.getJSONArray("fields").rows { RuleField(it.getString("key"), it.getString("label"), it.getString("rule")) }
        require(fields.distinctBy { it.key }.size == fields.size)
        RuleStage(s.getString("id"), s.getString("label"), fields)
    }
    require(stages.isNotEmpty() && stages.distinctBy { it.id }.size == stages.size) { "阶段描述无效" }
    return RuleSource(uid, data.getString("name"), data.get("revision"), data.optString("base_url"),
        data.getBoolean("adapter"), stages)
}

private fun readPreview(data: JSONObject, stage: String): RulePreview {
    require(data.getString("stage") == stage) { "返回的阶段不匹配" }
    val steps = data.getJSONArray("steps").rows {
        val values = it.getJSONArray("values")
        RuleStep(it.getString("field"), it.getString("label"), it.getInt("count"),
            (0 until values.length()).map(values::getString), it.optString("error"), it.optInt("inspected", -1).takeIf { n -> n >= 0 })
    }
    return RulePreview(stage, data.getBoolean("ok"), data.optString("sample_url"), steps,
        data.optInt("inspected", -1).takeIf { it >= 0 })
}

internal enum class RuleRequest { Load, Preview, Save }

/** Keep large pasted responses in memory across rotation, outside the Activity state bundle. */
internal class SourceRuleDraft : ViewModel() {
    var source by mutableStateOf<RuleSource?>(null)
        private set
    var stageId by mutableStateOf("")
        private set
    val stage get() = source?.stages?.find { it.id == stageId }
    private val fields = mutableStateMapOf<Pair<String, String>, TextFieldState>()
    private val samples = mutableStateMapOf<String, RuleSample>()
    val sample get() = samples.getValue(stageId)
    fun field(id: String, f: RuleField) = fields.getValue(id to f.key)
    private fun changed(f: RuleField) = field(stageId, f).text.toString() != f.rule
    private fun modified(): Map<Pair<String, String>, String> = buildMap {
        putAll(unsupportedEdits)
        source?.stages?.forEach { s -> s.fields.forEach { f ->
            val key = s.id to f.key
            val value = fields.getValue(key).text.toString()
            if (value != f.rule) put(key, value)
        } }
    }
    val dirty get() = modified().isNotEmpty()
    val stageDirty get() = stage?.fields?.any(::changed) == true
    var unsupportedEdits by mutableStateOf(emptyMap<Pair<String, String>, String>())
        private set
    var preview by mutableStateOf<RulePreview?>(null)
        private set
    var message by mutableStateOf("")
        private set
    var conflict by mutableStateOf(false)
        private set
    var reviewing by mutableStateOf(false)
        private set
    var request by mutableStateOf<RuleRequest?>(null)
        private set
    private var activeUid = ""
    private var job: Job? = null
    private var generation = 0
    fun clear() {
        generation++
        job?.cancel()
        activeUid = ""
        source = null
        stageId = ""
        fields.clear()
        unsupportedEdits = emptyMap()
        samples.clear()
        request = null
        preview = null
        conflict = false
        reviewing = false
        message = ""
    }

    private fun start(kind: RuleRequest, block: suspend () -> Unit) {
        if (request != null) return
        val mine = ++generation
        request = kind
        message = ""
        job = viewModelScope.launch {
            try {
                block()
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (e: Exception) {
                message = e.message ?: "请求失败，请重试"
            } finally {
                if (mine == generation) request = null
            }
        }
    }

    private fun HttpText.data(): JSONObject {
        if (!ok) {
            val reason = runCatching { JSONObject(body).getString("error") }.getOrNull()
            throw IllegalStateException(listOfNotNull(reason, if (code > 0) "HTTP $code" else "本机引擎未连接").joinToString(" · "))
        }
        return JSONObject(body)
    }

    fun open(gateway: MangaSearchGateway, port: Int, uid: String) {
        if (activeUid == uid) return
        clear()
        activeUid = uid
        refresh(gateway, port)
    }

    fun refresh(gateway: MangaSearchGateway, port: Int) = start(RuleRequest.Load) {
        val latest = readSource(gateway.httpText(port, "/api/sources/${Uri.encode(activeUid)}/rule-editor").data(), activeUid)
        reviewing = conflict
        conflict = false
        accept(latest)
        if (reviewing) message = "已载入最新版本。请核对草稿与当前规则后再保存。"
    }

    private fun accept(latest: RuleSource, savedStage: String? = null) {
        val carry = modified().filterKeys { it.first != savedStage }.toMutableMap()
        fields.clear()
        for (s in latest.stages) {
            samples.getOrPut(s.id) { RuleSample(latest.baseUrl) }
            for (f in s.fields) {
                val key = s.id to f.key
                fields[key] = TextFieldState(carry.remove(key) ?: f.rule)
            }
        }
        unsupportedEdits = carry
        source = latest
        if (latest.stages.none { it.id == stageId }) stageId = latest.stages.first().id
    }

    fun choose(id: String) {
        preview = null
        message = ""
        stageId = id
    }

    fun dismissMessage() { message = "" }
    fun dismissPreview() { preview = null }

    private fun rules(s: RuleStage) = JSONObject().apply { s.fields.forEach { put(it.key, field(s.id, it).text.toString()) } }

    fun runPreview(gateway: MangaSearchGateway, port: Int) {
        val s = stage ?: return
        val input = sample
        if (!input.ready) return
        val body = JSONObject().put("stage", s.id).put("rules", rules(s)).put("url", input.url.text.toString().trim())
        if (input.paste) body.put("sample", input.response.text.toString())
        start(RuleRequest.Preview) {
            preview = readPreview(gateway.httpPost(port, "/api/sources/${Uri.encode(activeUid)}/rule-preview", body.toString()).data(), s.id)
        }
    }

    fun save(gateway: MangaSearchGateway, port: Int) {
        val src = source ?: return
        val s = stage ?: return
        if (src.adapter || conflict || !stageDirty) return
        val body = JSONObject().put("revision", src.revision).put("stage", s.id).put("rules", rules(s))
        start(RuleRequest.Save) {
            val r = gateway.httpPost(port, "/api/sources/${Uri.encode(activeUid)}/rule-editor", body.toString())
            if (r.code == 409) {
                conflict = true
                message = "书源已被修改，草稿已保留。"
            } else {
                val latest = readSource(r.data(), activeUid)
                accept(latest, s.id)
                message = "已保存${s.label}阶段"
            }
        }
    }
}
