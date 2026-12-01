package com.webnovel.mobile

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

internal data class MigrationCandidate(
    val id: String, val name: String, val index: Int, val group: String, val exact: Boolean, val canKeepPage: Boolean,
) {
    val caption get() = listOf("#$index", name, group).filter(String::isNotBlank).joinToString(" · ")
}

internal data class MigrationRow(
    val oldId: String, val name: String, val read: Boolean, val cursor: Boolean, val candidates: List<MigrationCandidate>,
)

internal data class MigrationPreview(
    val revision: String, val title: String, val oldTitle: String, val old: PositionRecord?, val current: PositionRecord?,
    val rows: PositionResults<MigrationRow>,
)

internal enum class MigrationCursor(val wire: String?, val label: String) {
    Keep(null, "保留目标续读位置"), Start("start", "从目标话首页续读"), Previous("previous", "迁入原页码"),
}

internal data class MigrationChoice(
    val oldId: String, val oldName: String, val target: MigrationCandidate, val read: Boolean, val cursor: MigrationCursor,
) {
    fun mapping(): JSONObject = JSONObject().put("old_id", oldId).put("chapter_id", target.id)
}

internal class MangaSourceMigrationApi(private val gateway: MangaSearchGateway, private val port: Int, private val work: PositionWork) {
    suspend fun history(query: String, offset: Int): PositionResults<PositionRecord> = withContext(Dispatchers.IO) {
        val data = gateway.httpPost(port, "/api/manga/source-migration/history", JSONObject().put("work", work.json())
            .put("query", query).put("offset", offset).put("limit", 20).toString()).parsed()
        data.results("items", offset) { it.record() }
    }

    suspend fun preview(previous: PositionWork, query: String, offset: Int): MigrationPreview = withContext(Dispatchers.IO) {
        val data = gateway.httpPost(port, "/api/manga/source-migration/preview", JSONObject().put("work", work.json())
            .put("previous", previous.json()).put("query", query).put("offset", offset).put("limit", 20).toString()).parsed()
        fun verified(field: String, expected: PositionWork): Boolean {
            val ref = data.getJSONObject(field)
            return ref.getString("kind") == expected.kind && ref.getString("key") == expected.key &&
                sameMangaIdentitySource(ref.getString("source"), expected.source)
        }
        check(verified("work", work) && verified("previous", previous)) { "作品身份已变化，请重新选择。" }
        MigrationPreview(data.getString("revision"), data.getString("title"), data.getString("old_title"),
            data.optJSONObject("old")?.record(), data.optJSONObject("current")?.record(), data.results("items", offset) { row ->
                val candidates = row.getJSONArray("candidates")
                MigrationRow(row.getString("old_id"), row.getString("name").ifBlank { row.optString("id") },
                    row.getBoolean("read"), row.getBoolean("cursor"), List(candidates.length()) { i ->
                        val c = candidates.getJSONObject(i)
                        MigrationCandidate(c.getString("id"), c.getString("name"), c.getInt("index"), c.optString("group"),
                            c.getString("match") == "exact", c.getBoolean("can_keep_page"))
                    })
            })
    }

    suspend fun apply(previous: PositionWork, revision: String, choices: List<MigrationChoice>) {
        val reads = choices.filter { it.read }
        val cursor = choices.singleOrNull { it.cursor != MigrationCursor.Keep }
        val selected = JSONArray()
        reads.forEach { selected.put(it.mapping()) }
        val reply = gateway.httpPost(port, "/api/manga/source-migration/apply", JSONObject().put("work", work.json())
            .put("previous", previous.json()).put("revision", revision).put("selected", selected)
            .put("cursor", cursor?.mapping()?.put("position", cursor.cursor.wire) ?: JSONObject.NULL).toString())
        if (reply.code == 409) error("阅读记录、目录或目标页已变化，请重新核对。")
        val data = reply.parsed()
        check(data.getBoolean("ok") && data.getInt("selected_count") == reads.size &&
            data.getBoolean("cursor_updated") == (cursor != null)) { "迁入结果待核对，请重新读取。" }
    }
}
