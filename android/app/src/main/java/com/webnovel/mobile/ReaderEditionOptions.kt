package com.webnovel.mobile

import org.json.JSONObject

internal fun readerEditionOptions(clean: Boolean, omit: Boolean, keepMissing: Boolean, vertical: Boolean?): String =
    "clean=${if (clean) 1 else 0}&omit_promotions=${if (omit) 1 else 0}" +
        (vertical?.let { "&vertical=${if (it) 1 else 0}" } ?: "") +
        "&keep_missing=${if (keepMissing) 1 else 0}"

internal data class EditionCounts(val available: Int, val placeholders: Int) {
    val label get() = "正文 $available 章 · 缺章占位 $placeholders 项"
}

internal fun JSONObject.editionCounts(keepMissing: Boolean): EditionCounts {
    val total = getInt("exported_count")
    val missing = getJSONArray("missing").length()
    if (!keepMissing && !has("placeholder_count") && !has("available_count")) return EditionCounts(total, 0)
    val expectedPlaceholders = if (keepMissing) missing else 0
    val counts = EditionCounts(getInt("available_count"), getInt("placeholder_count"))
    require(counts.available in 0..total && counts.placeholders == total - counts.available &&
        counts.placeholders == expectedPlaceholders) { "预览的正文和占位数量不一致" }
    return counts
}

internal fun JSONObject.missingLabel(kept: Boolean): String {
    if (!kept) return "缺正文"
    return when (optString("reason")) {
        "failed" -> "缺章占位（下载失败）"
        "not_downloaded" -> "缺章占位（尚未下载）"
        "missing_cache" -> "缺章占位（本地正文缺失）"
        else -> "缺章占位"
    }
}
