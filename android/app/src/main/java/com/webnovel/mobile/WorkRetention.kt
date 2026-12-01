package com.webnovel.mobile

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

internal data class RetentionChapter(val id: String, val name: String, val bytes: Long)
internal data class RetentionPreview(val enabled: Boolean, val keep: Int, val policyRevision: String,
    val revision: String, val reason: String, val kept: Int, val chapters: List<RetentionChapter>, val bytes: Long)

internal data class RetentionReceipt(val removed: Set<String>, val message: String)

internal class WorkRetention(private val gateway: MangaSearchGateway, private val port: Int,
                             key: String, source: String? = null) {
    private val work = JSONObject().put("kind", if (source == null) "novel" else "manga")
        .put("key", key).apply { if (source != null) put("source", source) }

    suspend fun preview(): RetentionPreview = withContext(Dispatchers.IO) {
        val data = gateway.httpPost(port, "/api/storage/retention/preview", JSONObject().put("work", work).toString()).parsed()
        check(data.getBoolean("ok"))
        val policy = data.getJSONObject("policy")
        val rows = data.getJSONArray("chapters")
        val chapters = List(rows.length()) { i ->
            val ch = rows.getJSONObject(i)
            RetentionChapter(ch.getString("id"), ch.getString("name"), ch.getLong("bytes"))
        }
        RetentionPreview(policy.getBoolean("enabled"), policy.getInt("keep_latest"), data.getString("policy_revision"),
            data.getString("revision"), data.getString("protected_reason"), data.getInt("kept_count"), chapters, data.getLong("candidate_bytes"))
    }

    suspend fun save(preview: RetentionPreview, enabled: Boolean, keep: Int) {
        val policy = JSONObject().put("enabled", enabled).put("keep_latest", keep)
        val data = gateway.httpPut(port, "/api/storage/retention/policy",
            JSONObject().put("work", work).put("revision", preview.policyRevision).put("policy", policy).toString()).parsed()
        check(data.getBoolean("ok"))
    }

    suspend fun apply(preview: RetentionPreview, ids: List<String>): RetentionReceipt = withContext(Dispatchers.IO) {
        val reply = gateway.httpPost(port, "/api/storage/retention/apply",
            JSONObject().put("work", work).put("revision", preview.revision).put("chapter_ids", JSONArray(ids)).toString())
        val data = runCatching { JSONObject(reply.body) }.getOrNull()
        val removed = data?.optJSONArray("removed")
        val confirmed = if (removed == null) emptySet() else (0 until removed.length()).mapTo(mutableSetOf(), removed::getString)
        val freed = data?.optLong("freed_bytes", -1) ?: -1
        val message = if (reply.ok && data?.optBoolean("ok") == true) "已回收所选缓存"
            else data?.optString("error").orEmpty().ifBlank { "未能核对回收结果（HTTP ${reply.code}）" }
        RetentionReceipt(confirmed, message + if (freed >= 0) " · 实际释放 ${Export.human(freed)}" else "")
    }
}
