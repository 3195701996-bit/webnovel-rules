package com.webnovel.mobile

import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject

internal data class ReadListPage(val id: String = "") : Dest
internal data class ReadListVolume(val listId: String, val entryId: String, val target: ListBookTarget) : Dest

internal data class ListBookTarget(val source: String, val comic: String, val chapter: String) {
    fun json(): JSONObject = JSONObject().put("source", source).put("comic_id", comic).put("chapter_id", chapter)
    companion object {
        fun from(o: JSONObject) = ListBookTarget(o.getString("source"), o.getString("comic_id"), o.getString("chapter_id"))
    }
}

internal data class ListBook(val target: ListBookTarget, val caption: String, val edition: String) {
    companion object {
        fun from(o: JSONObject) = ListBook(ListBookTarget.from(o.getJSONObject("target")),
            listOf(o.getString("title"), o.getString("chapter")).filter { it.isNotBlank() }.distinct().joinToString(" · "),
            listOf("edition", "filename", "volume", "year").map { o.optString(it) }.filter { it.isNotBlank() }.joinToString(" · "))
    }
}

private fun <T> JSONArray.mapObjects(f: (JSONObject) -> T) = List(length()) { f(getJSONObject(it)) }

internal data class ListEntry(val id: String?, val title: String, val status: String, val book: ListBook?,
                             val candidates: List<ListBook>, val selected: ListBook? = null) {
    val readable get() = selected ?: book.takeIf { status == "ready" }
    val stateLabel get() = when {
        readable != null -> "可阅读"
        status == "ambiguous" -> "同名或卷次待确认"
        else -> "缺册"
    }
    fun editJson(): JSONObject = JSONObject().apply {
        if (id != null) put("id", id)
        if (selected != null) put("target", selected.target.json())
    }
    companion object {
        fun from(o: JSONObject): ListEntry {
            val spec = o.getJSONObject("spec")
            val caption = listOf(spec.optString("series"), spec.optString("number").let { if (it.isEmpty()) "" else "#$it" },
                spec.optString("volume").let { if (it.isEmpty()) "" else "卷 $it" }, spec.optString("year")).filter { it.isNotEmpty() }.joinToString(" · ")
            return ListEntry(o.getString("id"), caption, o.getString("status"), o.optJSONObject("book")?.let(ListBook::from),
                o.getJSONArray("candidates").mapObjects(ListBook::from))
        }
    }
}

internal data class MangaReadList(val id: String, val name: String, val revision: Int, val position: String?, val entries: List<ListEntry>) {
    companion object {
        fun from(o: JSONObject) = MangaReadList(o.getString("id"), o.getString("name"), o.getInt("revision"),
            o.opt("position") as? String, o.getJSONArray("entries").mapObjects(ListEntry::from))
    }
}

internal class ReadListApi(private val gateway: MangaSearchGateway, private val port: Int) {
    private val base = "/api/read-lists"
    private fun path(id: String) = "$base/${Uri.encode(id)}"
    suspend fun index() = gateway.httpText(port, base).parsed().getJSONArray("lists")
        .mapObjects { it.getString("id") to it.getString("name") }
    suspend fun load(id: String) = MangaReadList.from(gateway.httpText(port, path(id)).parsed().getJSONObject("list"))
    suspend fun create(name: String) = gateway.httpPost(port, base, JSONObject().put("name", name).toString()).parsed().getJSONObject("list").getString("id")
    suspend fun save(draft: MangaReadList): MangaReadList {
        val json = JSONObject().put("revision", draft.revision).put("name", draft.name)
            .put("entries", JSONArray(draft.entries.map { it.editJson() }))
        val response = gateway.httpPut(port, "/api/read-lists/${Uri.encode(draft.id)}", json.toString())
        if (response.code == 409) error("清单已在其他窗口修改。草稿已保留，可放弃草稿并重新加载。")
        return MangaReadList.from(response.parsed().getJSONObject("list"))
    }
    suspend fun books(query: String, offset: Int): Pair<List<ListBook>, Int> {
        val result = gateway.httpText(port, "$base/books?q=${Uri.encode(query)}&offset=$offset").parsed()
        return result.getJSONArray("books").mapObjects(ListBook::from) to result.getInt("total")
    }
    suspend fun record(volume: ReadListVolume) {
        val body = JSONObject().put("entry_id", volume.entryId).put("target", volume.target.json())
        gateway.httpPost(port, "/api/read-lists/${Uri.encode(volume.listId)}/position", body.toString()).parsed()
    }
}
