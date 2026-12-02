package com.webnovel.mobile

import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject

internal data class MapChapterChoice(val url: String, val index: Int, val title: String)
internal data class MapCatalog(val edition: String, val title: String, val page: Int, val pages: Int,
    val total: Int, val choices: List<MapChapterChoice>)
internal data class MapPassage(val id: String, val label: String, val anchor: JSONObject, val topics: List<String>)
internal data class MapChapter(val url: String, val title: String, val passages: List<MapPassage>)
internal data class MapTopic(val label: String, val passages: List<String>)
internal data class BookMindMap(val title: String, val chapters: List<MapChapter>, val topics: List<MapTopic>,
    val unavailable: List<String>) {
    val passages = chapters.flatMap { chapter -> chapter.passages.map { it.id to (chapter to it) } }.toMap()
    init {
        check(topics.all { topic -> topic.passages.all { it in passages } }) { "主题关联的原文节点缺失，请重新生成。" }
    }
}

private fun JSONArray.strings() = List(length()) { getString(it) }
private fun <T> JSONArray.objects(read: (JSONObject) -> T) = List(length()) { read(getJSONObject(it)) }

internal data class MindMapSelection(val edition: String, val chapters: List<String>, val topics: List<String>) {
    fun toJson(): JSONObject = JSONObject().put("edition", edition)
        .put("chapters", JSONArray(chapters)).put("topics", JSONArray(topics))

    companion object {
        fun restore(saved: String): MindMapSelection {
            val json = JSONObject(saved)
            return MindMapSelection(json.getString("edition"), json.getJSONArray("chapters").strings(),
                json.getJSONArray("topics").strings())
        }
    }
}

internal class NovelMindMapApi(private val gateway: MangaSearchGateway, private val port: Int, key: String) {
    private val path = bookPath(key)
    suspend fun catalog(page: Int, query: String): MapCatalog {
        val data = gateway.httpText(port, "$path/mind-map/chapters?page=$page&q=${Uri.encode(query)}").parsed()
        check(data.getBoolean("ok"))
        return MapCatalog(data.getString("edition"), data.getString("title"), data.getInt("page"), data.getInt("pages"),
            data.getInt("total"), data.getJSONArray("items").objects {
                MapChapterChoice(it.getString("url"), it.getInt("index"), it.getString("title"))
            })
    }

    suspend fun generate(selection: MindMapSelection): BookMindMap {
        val data = gateway.httpPost(port, "$path/mind-map", selection.toJson().toString()).parsed()
        val edition = selection.edition
        check(data.getBoolean("ok") && data.getString("edition") == edition) { "作品版本已变化，请重新选章。" }
        return BookMindMap(data.getString("title"), data.getJSONArray("chapters").objects { row ->
            val url = row.getString("url")
            MapChapter(url, row.getString("title"), row.getJSONArray("passages").objects {
                val anchor = it.getJSONObject("anchor")
                check(anchor.getString("map_edition") == edition && anchor.getString("url") == url) { "段落版本与导图不符。" }
                MapPassage(it.getString("id"), it.getString("label"), anchor, it.getJSONArray("topics").strings())
            })
        }, data.getJSONArray("topics").objects { MapTopic(it.getString("label"), it.getJSONArray("passages").strings()) },
            data.getJSONArray("unavailable").objects { it.getString("title") + " · " + it.getString("reason") })
    }

    suspend fun open(passage: MapPassage): TopicPassage {
        val anchor = passage.anchor
        val request = JSONObject().put("anchor", anchor).put("read", true)
        val data = gateway.httpPost(port, "$path/locations/resolve", request.toString()).parsed()
        val stale = "版本或原文已变化，请返回重新生成导图。"
        val (chapter, target) = NovelReferenceMatch.from(anchor).exactExcerpt(data, stale)
        val confirmed = data.getJSONArray("items").getJSONObject(0)
        check(confirmed.getString("map_edition") == anchor.getString("map_edition")) { stale }
        return TopicPassage(chapter, target.copy(followReflow = true), offline = false)
    }
}
