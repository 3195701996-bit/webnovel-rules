package com.webnovel.mobile

import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

internal data class MergedMangaCatalog(val source: String, val key: String, val local: Boolean) : Dest
internal data class MergedChoice(val source: String, val key: String, val id: String, val label: String,
                                 val title: String, val local: Boolean, val index: Int, val group: String)
internal data class MergedGroup(val label: String, val choices: List<MergedChoice>, val conflict: Boolean)
internal data class MergedEdition(val source: String, val key: String, val title: String, val available: Boolean, val reason: String)
internal data class MergedPage(val groups: List<MergedGroup>, val total: Int, val next: Int?,
                               val editions: List<MergedEdition>, val linked: Boolean, val revision: String?)

private fun <T> JSONObject.rows(key: String, read: (JSONObject) -> T): List<T> {
    val array = getJSONArray(key)
    return List(array.length()) { read(array.getJSONObject(it)) }
}

internal class MergedCatalogChanged : Exception("来源或目录已变化，请从第一页重新核对。")

internal class MergedCatalogApi(private val gateway: MangaSearchGateway, private val port: Int) {
    suspend fun list(work: MergedMangaCatalog, local: Boolean, query: String, offset: Int, revision: String?): MergedPage = withContext(Dispatchers.IO) {
        val path = "/api/manga/merged-catalog?source=" + Uri.encode(work.source) + "&key=" + Uri.encode(work.key) +
            "&local=" + (if (local) "1" else "0") + "&q=" + Uri.encode(query) + "&offset=" + offset
        val response = gateway.httpText(port, path + (revision?.let { "&revision=" + Uri.encode(it) } ?: ""))
        if (response.code == 409) throw MergedCatalogChanged()
        val result = response.parsed()
        val next = (result.opt("next_offset") as? Number)?.toInt()
        check(next == null || next > offset) { "分页位置无效，请重试。" }
        val groups = result.rows("items") { row ->
            val choices = row.rows("choices") { ch ->
                MergedChoice(ch.getString("source"), ch.getString("key"), ch.getString("id"), ch.getString("label"),
                    ch.getString("title"), ch.getBoolean("local"), ch.getInt("index"), ch.optString("group"))
            }
            check(choices.isNotEmpty() && choices.all { it.id.isNotBlank() && it.key.isNotBlank() &&
                it.source.isNotBlank() && it.index >= 0 && (!local || it.local) }) { "章节身份或本地范围有变化，请重试。" }
            MergedGroup(row.getString("label"), choices, row.getBoolean("conflict"))
        }
        val editions = result.rows("editions") {
            MergedEdition(it.getString("source"), it.getString("key"), it.getString("title"),
                it.getBoolean("available"), it.optString("reason"))
        }
        MergedPage(groups, result.getInt("total"), next, editions, result.getBoolean("linked"),
            result.optString("revision").takeIf(String::isNotBlank))
    }

    suspend fun reader(choice: MergedChoice, local: Boolean): Dest.Manga = withContext(Dispatchers.IO) {
        check(!local || choice.local) { "此项不属于本地目录。" }
        val disk = choice.local
        val response = gateway.httpText(port, mangaPath(choice.source, choice.key, if (disk) "?catalog=local" else ""))
        check(response.ok) { "无法核对所选来源的目录（HTTP ${response.code}）。" }
        val detail = EngineData.mangaDetail(response.body)
        check(detail != null && detail.comicId == choice.key && detail.source in OfflineStore.mangaSourceAliases(choice.source)) {
            "所选来源或作品已变化，请刷新目录。"
        }
        // Only the current edition's unique ID is authoritative. A saved ordinal can name a different chapter.
        val chapters = detail.readingChapters
        val at = chapters.indices.singleOrNull { chapters[it].id == choice.id }
        checkNotNull(at) { "所选章节已移除或身份重复，请刷新目录后重选。" }
        MangaReadCache.invalidateChapterUrls(choice.source, choice.key, choice.id)
        MangaReadCache.putDetail(choice.source, choice.key, detail, disk)
        Dest.Manga(choice.source, choice.key, at, 1, startChapterId = choice.id, startLabel = chapters[at].label,
            requireChapterId = true, localCatalog = disk)
    }
}
