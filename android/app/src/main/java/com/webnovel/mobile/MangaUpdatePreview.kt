package com.webnovel.mobile

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

internal data class MangaUpdatePreview(val update: MangaUpdateCheck, val preference: TranslationPreference?)

internal suspend fun MangaSearchGateway.checkUpdatePreview(port: Int, detail: MangaDetail): MangaUpdatePreview {
    val root = mangaPath(detail.source, detail.comicId)
    val preference = if (detail.source == "mangadex") cachedReleasePreference(port, detail.comicId) else null
    val response = httpPost(port, "$root/check-update")
    val update = if (response.ok) EngineData.mangaUpdateCheck(response.body)
        else MangaUpdateCheck(false, false, 0, "", "HTTP ${response.code}", emptyList())
    if (!update.ok || preference == null || preference.language.isEmpty()) return MangaUpdatePreview(update, preference)

    // Select on the whole checked catalog before intersecting missing IDs. A downloaded
    // preferred release still wins its slot over another group's missing translation.
    val result = JSONObject(response.body)
    check(update.missingCount == update.missingIds.size) { "本次待下载清单不完整，请重新检查更新" }
    val total = result.getInt("new_total")
    val checked = result.getJSONArray("all_chapters")
    val fallback = if (checked.length() == total) null else {
        check(result.optString("catalog_warning").isEmpty()) { "本次完整目录未保存，请重新检查更新" }
        val full = httpText(port, root)
        checkNotNull(if (full.ok) EngineData.mangaDetail(full.body) else null) { "读取完整译本目录失败，请重新检查更新" }
    }
    return withContext(Dispatchers.Default) {
        val rows = fallback?.releaseRows() ?: checked
        val catalog = (0 until rows.length()).map(rows::getJSONObject).associateBy { it.getString("id") }
        check(catalog.size == total && catalog.keys.containsAll(update.missingIds)) { "译本目录已变化，请重新检查更新" }
        val selected = preference.selectReleases(rows)
        val ids = update.missingIds.filter { it in selected }
        val names = ids.take(20).map { id ->
            val row = catalog.getValue(id)
            listOfNotNull(row.optString("name").ifBlank { id }, row.optJSONObject("release")?.mangaReleaseLabel()).joinToString(" · ")
        }
        MangaUpdatePreview(update.copy(hasUpdate = ids.isNotEmpty(), missingCount = ids.size, latest = "",
            missingIds = ids, missingNames = names, catalogSummary = "按本书译本偏好核对"), preference)
    }
}
