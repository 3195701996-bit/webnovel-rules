package com.webnovel.mobile

import org.json.JSONObject

data class TxtChapterRule(val kind: String = "default", val pattern: String = "") {
    internal fun toJson(): JSONObject {
        val rule = JSONObject().put("kind", kind)
        if (kind == "custom") rule.put("pattern", pattern)
        return rule
    }

    companion object {
        internal fun fromDetail(rule: JSONObject?): TxtChapterRule =
            if (rule?.optString("kind") == "custom") TxtChapterRule("custom", rule.opt("pattern") as? String ?: "")
            else TxtChapterRule()
    }
}

internal data class TxtChapterSample(val name: String, val line: Int, val excerpt: String)

internal data class TxtChapterPreview(
    val revision: String,
    val count: Int,
    val chapters: List<TxtChapterSample>,
    val truncated: Boolean,
) {
    companion object {
        fun parse(data: JSONObject): TxtChapterPreview {
            val revision = data.opt("revision") as? String
            val count = data.opt("count") as? Int
            val truncated = data.opt("truncated") as? Boolean
            require(!revision.isNullOrBlank() && count != null && count >= 0 && truncated != null) {
                "分章预览缺少版本或章节统计"
            }
            val rows = data.getJSONArray("chapters")
            require(count == 0 || rows.length() > 0) { "未收到预览章节" }
            require(rows.length() <= count && truncated == (rows.length() < count)) { "预览章数不一致" }
            val chapters = List(rows.length()) { index ->
                val row = rows.getJSONObject(index)
                val name = row.opt("name") as? String
                val line = row.opt("line") as? Int
                val excerpt = row.opt("excerpt") as? String
                require(!name.isNullOrBlank() && line != null && line >= 1 && excerpt != null) { "预览章节数据不完整" }
                TxtChapterSample(name, line, excerpt)
            }
            return TxtChapterPreview(revision, count, chapters, truncated)
        }
    }
}

internal fun HttpText.txtChapterResult(): JSONObject {
    if (code == 409) error(EngineData.httpErrorMessage(body, "书籍已变更") + "。请重新预览后再应用。")
    check(ok) { EngineData.httpErrorMessage(body, "请求失败（HTTP $code）") }
    val data = parsed()
    check(data.opt("ok") == true) { EngineData.httpErrorMessage(body, "引擎未确认分章结果") }
    return data
}
