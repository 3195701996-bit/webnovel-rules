package com.webnovel.mobile

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withContext
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import org.json.JSONArray
import org.json.JSONObject

internal val advisoryOrigins = mapOf("source" to "来源分类", "publisher" to "出版资料",
    "community" to "读者标注", "personal" to "个人备注")

data class ContentTopic(val origin: String, val topic: String)

private fun validText(value: String, limit: Int) = value.isNotBlank() &&
    value.codePointCount(0, value.length) <= limit &&
    value.codePoints().noneMatch { Character.isISOControl(it) || it in 0xd800..0xdfff }

internal fun explicitTopics(row: JSONObject): List<ContentTopic>? {
    if (!row.has("content_topics")) return null
    val array = row.optJSONArray("content_topics") ?: return emptyList()
    return (0 until array.length()).asSequence().mapNotNull { index ->
        val obj = array.optJSONObject(index) ?: return@mapNotNull null
        val origin = obj.opt("origin") as? String ?: return@mapNotNull null
        val topic = obj.opt("topic") as? String ?: return@mapNotNull null
        if (origin == "personal" || origin !in advisoryOrigins || !validText(topic, 80)) null
        else ContentTopic(origin, topic.trim())
    }.distinct().take(128).toList()
}

internal fun sourceTopics(tags: List<String>, origin: String = "source"): List<ContentTopic> {
    return tags.asSequence().filter { validText(it, 80) }.map(String::trim).distinct().take(128)
        .map { ContentTopic(origin, it) }.toList()
}

// These adapters historically mixed authors, status or the latest chapter into their display tags.
private val mixedMangaTags = setOf("ykmh", "zaimanhua", "mxs", "nhentai")

internal fun mangaSourceTopics(source: String, tags: List<String>): List<ContentTopic> =
    if (source in mixedMangaTags) emptyList() else sourceTopics(tags, if (source == "mangadex") "community" else "source")

internal fun editionTopics(row: JSONObject, mangaSource: String? = null, singleEditionGroup: JSONObject? = null): List<ContentTopic> {
    val records = listOfNotNull(row, singleEditionGroup)
    for (record in records) explicitTopics(record)?.let { return it }
    for (record in records) {
        val labels = record.bookTags("genre") + record.bookTags("genres") +
            if (mangaSource in mixedMangaTags) emptyList() else record.bookTags()
        val topics = sourceTopics(labels, if (mangaSource == "mangadex") "community" else "source")
        if (topics.isNotEmpty()) return topics
    }
    return emptyList()
}

internal data class AdvisoryEdition(val kind: String, val source: String, val id: String) {
    fun json(): JSONObject = JSONObject().put("kind", kind).put("source", source).put("id", id)
    val label get() = "$source · $id"
}

internal data class AdvisoryWork(val edition: AdvisoryEdition, val evidence: List<ContentTopic>)

private fun advisoryWork(kind: String, source: String, id: String, evidence: List<ContentTopic>): AdvisoryWork? =
    if (validText(source, 512) && validText(id, 8192)) AdvisoryWork(AdvisoryEdition(kind, source, id), evidence)
    else null

internal fun NovelSearchSource.advisoryWork() = advisoryWork("novel", sourceUid, bookUrl, contentTopics)
internal fun ExploreBook.advisoryWork() = advisoryWork("novel", sourceUid, bookUrl, contentTopics)
internal fun MangaSearchHit.advisoryWork() = advisoryWork("manga", source, comicId, contentTopics)
internal fun MangaDetail.advisoryWork() = advisoryWork("manga", source, comicId, contentTopics)
internal fun BookDetail.advisoryWork() =
    if (localImport || sourceUid == "local")
        advisoryWork("novel", "local", key, contentTopics)
    else advisoryWork("novel", sourceUid, bookUrl, contentTopics)

internal fun JSONObject.shelfAdvisoryWork(): AdvisoryWork? {
    val kind = opt("kind") as? String ?: return null
    val source = if (has("source")) opt("source") as? String ?: return null else ""
    // A saved shelf can contain reader-edited tags. Only evidence with known provenance travels from it.
    val topics = explicitTopics(this).orEmpty()
    if (kind == "novel" && source.isNotEmpty() && source != "local") {
        val url = opt("url") as? String ?: return null
        return advisoryWork(kind, source, url, topics)
    }
    val key = opt("key") as? String ?: return null
    return when {
        kind == "manga" -> advisoryWork(kind, source, key, topics)
        kind == "novel" && (source == "local" || !has("url") || opt("url") == "") ->
            advisoryWork(kind, "local", key, topics)
        else -> null
    }
}

// Fresh detail metadata supersedes the search snapshot, including an authoritative empty result.
internal fun AdvisoryWork.withDetail(row: JSONObject): AdvisoryWork {
    val topics = editionTopics(row)
    return if (row.has("content_topics") || topics.isNotEmpty()) copy(evidence = topics) else this
}

internal fun JSONObject.discoveryAdvisoryWork(kind: String): AdvisoryWork? {
    val source = opt("source") as? String ?: return null
    val id = opt("key") as? String ?: return null
    return advisoryWork(kind, source, id, editionTopics(this, source.takeIf { kind == "manga" }))
}

internal fun List<ContentTopic>.topicJson(): JSONArray = JSONArray().also { array ->
    val valid = asSequence().filter { it.origin in advisoryOrigins && it.origin != "personal" && validText(it.topic, 80) }
        .distinct().take(128)
    for (topic in valid) array.put(JSONObject().put("origin", topic.origin).put("topic", topic.topic))
}

internal data class AdvisoryMatch(val topic: String, val origins: List<String>)
internal data class AdvisoryResult(val status: String, val matches: List<AdvisoryMatch>, val personal: List<String>) {
    fun label(): String? = when (status) {
        "matched" -> "题材提示 · " + matches.joinToString("、") { match ->
            match.topic + "（" + match.origins.joinToString("、") { advisoryOrigins.getValue(it) } + "）"
        }
        "unknown" -> "题材提示 · 资料不足，无法判断"
        "unmatched" -> "题材提示 · 现有资料未命中"
        else -> null
    }
}

internal fun editorTopics(draft: String): List<String> {
    val topics = draft.lineSequence().map(String::trim).filter(String::isNotEmpty).distinct().toList()
    require(topics.size <= 64) { "最多可设置 64 个题材" }
    require(topics.all { validText(it, 80) }) { "每个题材最多 80 个字符，且须为可显示的文字" }
    return topics
}

private fun JSONObject.strings(key: String): List<String> {
    val values = getJSONArray(key)
    return List(values.length()) { values.get(it) as String }.also { labels ->
        require(labels.all { validText(it, 80) }) { "题材响应含无效文字" }
        if (key != "origins") require(labels.size <= 64) { "题材响应超过数量限制" }
    }
}

internal class AdvisoryConflict(val latest: List<String>) : Exception("其他页面已修改这些题材，请核对后再保存")

private val advisoryRevision = MutableStateFlow(0L)

internal class AdvisoryApi(private val gateway: MangaSearchGateway, private val port: Int) {
    val revisions: StateFlow<Long> get() = advisoryRevision

    suspend fun preferences(): List<String> =
        gateway.httpText(port, "/api/content-advisories/preferences").shelfResponse("读取提示偏好").strings("topics")

    suspend fun save(edition: AdvisoryEdition?, topics: List<String>, previous: List<String>): List<String> {
        try {
            val response = if (edition == null) {
                val prefs = JSONObject().put("topics", JSONArray(topics)).put("previous", JSONArray(previous))
                gateway.httpPut(port, "/api/content-advisories/preferences", prefs.toString())
            } else {
                val note = JSONObject().put("kind", edition.kind).put("source", edition.source).put("id", edition.id)
                    .put("topics", JSONArray(topics)).put("previous", JSONArray(previous))
                gateway.httpPut(port, "/api/content-advisories/personal", note.toString())
            }
            if (response.code == 409) throw AdvisoryConflict(JSONObject(response.body).strings("topics"))
            return response.shelfResponse("保存题材").strings("topics")
        } finally {
            // Publish before the editor can close. A conflict or interrupted reply also warrants a fresh read.
            advisoryRevision.update { it + 1 }
        }
    }

    suspend fun evaluate(works: List<AdvisoryWork>): Map<AdvisoryWork, AdvisoryResult> =
        withContext(Dispatchers.Default) {
            buildMap { for (batch in works.distinct().chunked(200)) putAll(evaluateBatch(batch)) }
        }

    private suspend fun evaluateBatch(batch: List<AdvisoryWork>): Map<AdvisoryWork, AdvisoryResult> {
        currentCoroutineContext().ensureActive()
        val rows = JSONArray()
        for (work in batch) rows.put(work.edition.json().put("evidence", work.evidence.topicJson()))
        val body = JSONObject().put("works", rows).toString()
        // 200 editions can exceed the engine's 8 MiB limit with long multibyte labels.
        if (body.toByteArray(Charsets.UTF_8).size > 8 * 1024 * 1024) {
            val half = batch.size / 2
            return evaluateBatch(batch.take(half)) + evaluateBatch(batch.drop(half))
        }
        val response = gateway.httpPost(port, "/api/content-advisories/evaluate", body).shelfResponse("核对题材")
        return buildMap {
            val enabled = response.get("enabled") as Boolean
            val results = response.getJSONArray("results")
            require(results.length() == batch.size) { "题材核对结果数量有误" }
            for ((index, work) in batch.withIndex()) {
                val row = results.getJSONObject(index)
                val status = row.getString("status")
                require(if (enabled) status in setOf("matched", "unknown", "unmatched") else status == "off")
                val matches = row.getJSONArray("matches").shelfObjects().map {
                    val origins = it.strings("origins")
                    require(origins.isNotEmpty() && origins.all(advisoryOrigins::containsKey))
                    val topic = it.get("topic") as String
                    require(validText(topic, 80)) { "匹配题材无效" }
                    AdvisoryMatch(topic, origins)
                }
                require((status == "matched") == matches.isNotEmpty())
                put(work, AdvisoryResult(status, matches, row.strings("personal")))
            }
        }
    }
}
