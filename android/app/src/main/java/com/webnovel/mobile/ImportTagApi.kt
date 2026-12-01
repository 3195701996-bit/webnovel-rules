package com.webnovel.mobile

import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException

private fun ActivityBook.tagJson(): JSONObject = JSONObject().put("kind", kind).put("key", key).put("source", source)
private fun tagWork(data: JSONObject) = ActivityBook(data.getString("kind"), data.getString("key"), data.getString("source"))

internal data class ImportTagRule(val id: String, val source: String, val type: String, val tags: List<String>) {
    fun json(): JSONObject = JSONObject().put("id", id).put("source", source).put("import_type", type).put("tags", JSONArray(tags))
}

internal data class ImportTagConfig(val revision: Long, val rules: List<ImportTagRule>, val types: List<String>)
internal data class TagChange(val work: ActivityBook, val title: String, val add: List<String>, val remove: List<String>)
internal data class TagPreview(val revision: Long, val token: String, val rows: List<TagChange>)
internal data class WorkTags(val revision: Long, val manual: List<String>, val automatic: List<String>,
                            val suppressed: List<String>, val effective: List<String>)

internal class TagConflict(message: String) : IOException(message)
private fun JSONObject.strings(key: String): List<String> = getJSONArray(key).let { a -> List(a.length()) { a.getString(it) } }
private fun <T> JSONArray.rows(parse: (JSONObject) -> T) = List(length()) { parse(getJSONObject(it)) }

internal class ImportTagApi(private val gateway: MangaSearchGateway, private val port: Int) {
    private fun response(http: HttpText): JSONObject {
        val data = runCatching { JSONObject(http.body) }.getOrNull()
        if (!http.ok || data?.opt("ok") != true) {
            val reason = data?.optString("error").orEmpty().ifBlank { "请求失败（HTTP ${http.code}）" }
            if (http.code == 409) throw TagConflict(reason)
            throw IOException(reason)
        }
        return data
    }

    private fun config(data: JSONObject) = ImportTagConfig(data.getLong("revision"), data.getJSONArray("rules").rows {
        ImportTagRule(it.getString("id"), it.getString("source"), it.getString("import_type"), it.strings("tags"))
    }, data.strings("import_types"))

    suspend fun rules() = withContext(Dispatchers.Default) {
        config(response(gateway.httpText(port, "/api/import-tag-rules")))
    }

    suspend fun sources(): List<String> = response(gateway.httpText(port, "/api/import-tag-rules/sources")).strings("sources")

    suspend fun preview(revision: Long, rule: ImportTagRule, delete: Boolean) = withContext(Dispatchers.Default) {
        val body = JSONObject().put("revision", revision).put("rule", rule.json()).put("delete", delete)
        val data = response(gateway.httpPost(port, "/api/import-tag-rules/preview", body.toString()))
        require(data.getLong("revision") == revision && data.getString("token").isNotBlank()) { "预览版本不符，请重新预览。" }
        TagPreview(revision, data.getString("token"), data.getJSONArray("items").rows {
            TagChange(tagWork(it.getJSONObject("work")), it.getString("title"), it.strings("add"), it.strings("remove"))
        })
    }

    suspend fun apply(preview: TagPreview, rule: ImportTagRule, delete: Boolean, selected: Set<ActivityBook>) = withContext(Dispatchers.Default) {
        val backfill = JSONArray()
        preview.rows.filter { it.work in selected }.forEach { backfill.put(it.work.tagJson()) }
        val body = JSONObject().put("revision", preview.revision).put("rule", rule.json()).put("delete", delete)
            .put("token", preview.token).put("backfill", backfill)
        config(response(gateway.httpPost(port, "/api/import-tag-rules/apply", body.toString())))
    }

    private fun tags(data: JSONObject, work: ActivityBook): WorkTags {
        require(tagWork(data.getJSONObject("work")) == work) { "作品版本有变化，请重新打开。" }
        return WorkTags(data.getLong("revision"), data.strings("manual"), data.strings("automatic"),
            data.strings("suppressed"), data.strings("tags"))
    }

    suspend fun tags(work: ActivityBook): WorkTags {
        val path = "/api/work-tags?kind=${Uri.encode(work.kind)}&key=${Uri.encode(work.key)}&source=${Uri.encode(work.source)}"
        return tags(response(gateway.httpText(port, path)), work)
    }

    suspend fun update(work: ActivityBook, revision: Long, op: String, tag: String): WorkTags {
        val body = JSONObject().put("work", work.tagJson()).put("revision", revision).put("op", op).put("tag", tag)
        return tags(response(gateway.httpPost(port, "/api/work-tags", body.toString())), work)
    }
}

internal fun tagTypeLabel(type: String) = when (type) {
    "" -> "不限类型"
    "txt" -> "TXT"
    "epub" -> "EPUB"
    "cbz" -> "CBZ"
    "web" -> "网页收藏"
    "download" -> "下载"
    else -> type
}
