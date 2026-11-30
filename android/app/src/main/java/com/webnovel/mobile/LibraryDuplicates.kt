package com.webnovel.mobile

import org.json.JSONObject

internal enum class LibraryCompareKind(val query: String, val label: String) {
    Pages("pages", "漫画内页"),
    Originals("originals", "整书文件"),
}

internal data class LibraryDuplicateLocation(
    val work: Dest,
    val title: String,
    val edition: String,
    val position: String,
    val image: String?,
)

internal data class LibraryDuplicateReport(
    val kind: LibraryCompareKind,
    val summary: String,
    val groups: List<List<LibraryDuplicateLocation>>,
)

private fun JSONObject.libraryLocation(kind: LibraryCompareKind): LibraryDuplicateLocation {
    val work: Dest
    val edition: String
    when (getString("kind")) {
        "novel" -> {
            val key = getString("key")
            work = Dest.Detail(key)
            edition = "小说 ID $key"
        }
        "manga" -> {
            val source = getString("source")
            val comic = getString("comic")
            work = Dest.MangaDetail(source, comic, localCatalog = true)
            edition = "来源 $source · 漫画 ID $comic"
        }
        else -> error("未知作品类型")
    }
    val title = getString("title")
    return when (kind) {
        LibraryCompareKind.Pages -> LibraryDuplicateLocation(work, title, edition,
            "${getString("name")} · 第 ${getInt("page")} 页（章节 ID ${getString("chapter")}）",
            getString("image"))
        LibraryCompareKind.Originals -> {
            val role = if (optString("file_role") == "compiled") "已生成 TXT" else "导入原件"
            LibraryDuplicateLocation(work, title, edition, "$role · ${getString("filename")}", null)
        }
    }
}

internal suspend fun compareLibraryFiles(
    gateway: MangaSearchGateway,
    ep: EngineEndpoint,
    kind: LibraryCompareKind,
    progress: (String) -> Unit,
): LibraryDuplicateReport {
    val matches = linkedMapOf<String, MutableList<LibraryDuplicateLocation>>()
    var summary: String? = null
    var serverError: String? = null
    val code = gateway.streamEvents(ep.port, "/api/library/duplicates?kind=${kind.query}") { event ->
        when (event.getString("event")) {
            "inventory" -> progress("已找到 ${event.getInt("files")} 个本地文件")
            "compare" -> progress("正在比对文件 ${event.getInt("checked")} / ${event.getInt("total")}")
            "match" -> {
                val group = matches.getOrPut(event.getString("digest")) { mutableListOf() }
                val locations = event.getJSONArray("locations")
                for (i in 0 until locations.length()) group.add(locations.getJSONObject(i).libraryLocation(kind))
            }
            "done" -> {
                val count = event.getInt("groups")
                check(count == matches.size) { "核对结果不完整" }
                summary = "共 ${event.getInt("files")} 个文件，已比对 ${event.getInt("hashed")} 个，" +
                    "发现 $count 组字节相同的文件，跳过 ${event.getInt("skipped")} 项。"
            }
            "error" -> serverError = event.getString("error")
        }
    }
    serverError?.let { error(it) }
    check(code in 200..299) {
        if (code > 0) "读取核对结果失败（HTTP $code）" else "核对连接中断"
    }
    return LibraryDuplicateReport(kind, checkNotNull(summary) { "核对中断，结果不完整" }, matches.values.toList())
}
