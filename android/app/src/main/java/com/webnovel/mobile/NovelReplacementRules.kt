package com.webnovel.mobile

import android.util.JsonReader
import android.util.JsonToken
import java.io.InputStream
import java.io.InputStreamReader
import org.json.JSONArray
import org.json.JSONObject

internal val ruleKinds = linkedMapOf(
    "literal" to "逐字替换",
    "line" to "整行等于",
    "line_prefix" to "整行以指定文字开头",
)

internal data class NovelReplacement(val kind: String, val find: String, val replace: String) {
    fun json() = JSONObject().put("kind", kind).put("find", find).put("replace", replace)
}

internal fun ruleArray(rules: List<NovelReplacement>) = JSONArray().apply { rules.forEach { put(it.json()) } }

internal fun ruleDocument(rules: List<NovelReplacement>): JSONObject =
    JSONObject().put("version", 1).put("rules", ruleArray(rules))

internal data class NovelRuleSet(
    val scope: String, val label: String, val revision: String, val rules: List<NovelReplacement>,
)

private fun JSONObject.text(key: String) = get(key) as? String ?: error("$key 必须是文字")

internal fun readRuleSet(response: HttpText): NovelRuleSet {
    val json = runCatching { JSONObject(response.body) }.getOrNull()
    require(response.ok && json != null && json.opt("ok") == true) {
        json?.optString("error")?.takeIf { it.isNotBlank() } ?: "HTTP ${response.code}"
    }
    require(json.get("version") == 1) { "无法读取此规则版本" }
    val scope = json.text("scope")
    val label = json.text("scope_label")
    val revision = json.text("revision")
    require(scope in setOf("source", "book") && label.isNotBlank() && revision.isNotBlank()) { "缺少适用范围或修订号" }
    val array = json.getJSONArray("rules")
    val rules = List(array.length()) { i ->
        val row = array.getJSONObject(i)
        NovelReplacement(row.text("kind"), row.text("find"), row.text("replace"))
    }
    require(rules.all { it.kind in ruleKinds }) { "含当前版本无法编辑的规则类型" }
    return NovelRuleSet(scope, label, revision, rules)
}

// Android 的 JSONObject 接受注释、单引号等扩展。文件交换使用严格 JSON 和 UTF-8。
internal fun readRuleFile(input: InputStream): List<NovelReplacement> =
    JsonReader(InputStreamReader(input, Charsets.UTF_8.newDecoder())).use { reader ->
        var version: String? = null
        var rules: List<NovelReplacement>? = null
        reader.beginObject()
        while (reader.hasNext()) when (val field = reader.nextName()) {
            "version" -> {
                require(version == null && reader.peek() == JsonToken.NUMBER) { "version 必须为数字 1" }
                version = reader.nextString()
            }
            "rules" -> {
                require(rules == null) { "rules 重复" }
                reader.beginArray()
                rules = buildList {
                    while (reader.hasNext()) {
                        require(size < 128) { "最多支持 128 条规则" }
                        val values = mutableMapOf<String, String>()
                        reader.beginObject()
                        while (reader.hasNext()) {
                            val key = reader.nextName()
                            require(key in setOf("kind", "find", "replace") && key !in values &&
                                reader.peek() == JsonToken.STRING) { "第 ${size + 1} 条规则字段有误：$key" }
                            values[key] = reader.nextString()
                        }
                        reader.endObject()
                        require(values.keys.containsAll(listOf("kind", "find", "replace"))) { "第 ${size + 1} 条规则缺少字段" }
                        val row = NovelReplacement(values.getValue("kind"), values.getValue("find"), values.getValue("replace"))
                        require(row.kind in ruleKinds) { "第 ${size + 1} 条规则类型未知" }
                        add(row)
                    }
                }
                reader.endArray()
            }
            else -> error("未知的文件字段：$field")
        }
        reader.endObject()
        require(reader.peek() == JsonToken.END_DOCUMENT && version == "1") { "需要 version 为 1 的 JSON 文件" }
        requireNotNull(rules) { "缺少 rules 列表" }
    }

internal fun ruleProblem(rules: List<NovelReplacement>): String? {
    if (rules.size > 128) return "最多支持 128 条规则"
    val seen = mutableMapOf<Pair<String, String>, Int>()
    rules.forEachIndexed { i, row ->
        val why = when {
            row.find.isEmpty() -> "缺少查找文字"
            listOf(row.find, row.replace).any { it.codePointCount(0, it.length) > 4096 ||
                '\u0000' in it || !Charsets.UTF_8.newEncoder().canEncode(it) } -> "文字超过 4096 字或含无效字符"
            row.kind != "literal" && row.find.any { it == '\n' || it == '\r' } -> "整行匹配条件不能换行"
            row.find == row.replace && row.kind != "line_prefix" -> "替换前后相同"
            else -> seen.put(row.kind to row.find, i)?.let { "与第 ${it + 1} 条匹配条件重复" }
        }
        if (why != null) return "第 ${i + 1} 条：$why"
    }
    return null
}
