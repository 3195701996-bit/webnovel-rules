package com.webnovel.mobile

import org.json.JSONObject

/** An empty revision is the server's valid revision for a book with no saved preference. */
internal data class MangaUpdatePreview(val update: MangaUpdateCheck, val releaseRevision: String?)

internal fun JSONObject.requireReleaseRevision(field: String): String =
    checkNotNull(opt(field) as? String) { "未取得本书译本修订号，请重新检查更新" }

internal suspend fun MangaSearchGateway.checkUpdatePreview(port: Int, detail: MangaDetail): MangaUpdatePreview {
    val tracking = detail.source == "mangadex"
    val suffix = if (tracking) "/check-update?release_tracking=1" else "/check-update"
    val response = httpPost(port, mangaPath(detail.source, detail.comicId, suffix))
    val data = response.parsed()
    val update = EngineData.mangaUpdateCheck(response.body)
    if (!tracking || !update.ok) return MangaUpdatePreview(update, null)

    val revision = data.requireReleaseRevision("release_revision")
    if (!data.has("release_preference")) return MangaUpdatePreview(update, revision)
    val rows = data.getJSONArray("missing")
    val names = (0 until minOf(20, rows.length())).map { index ->
        val row = rows.getJSONObject(index)
        val label = row.optString("name").ifBlank { row.getString("id") }
        listOfNotNull(label, row.optJSONObject("release")?.mangaReleaseLabel()).joinToString(" · ")
    }
    return MangaUpdatePreview(update.copy(missingNames = names, catalogSummary = "按本书译本偏好核对"), revision)
}
