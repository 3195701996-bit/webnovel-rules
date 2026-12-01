package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File

internal val BookAnnotation.topicLabels: List<String>
    get() = json.optJSONArray("tags")?.let { a -> List(a.length(), a::getString) }.orEmpty()

internal data class TopicEntry(val key: String, val book: String, val mark: BookAnnotation)
internal data class TopicPage(val topics: List<Pair<String, Int>>, val items: List<TopicEntry>,
    val count: Int, val pages: Int, val offline: Boolean)
internal data class TopicPassage(val chapter: ChapterContent, val target: NovelTextTarget, val offline: Boolean)

internal class TopicConflict : Exception("摘录已被修改，请核对最新标签。")

internal class ExcerptTopics(private val context: Context, private val gateway: EngineGateway, private val port: Int?) {
    private suspend fun disk(method: String, vararg args: Any): JSONObject = withContext(Dispatchers.IO) {
        synchronized(Python::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
        }
        val root = File(OfflineStore.runtimeDir(context), "books")
        JSONObject(Python.getInstance().getModule("android_excerpt_topics").callAttr(method, root.path, *args).toString())
    }

    suspend fun page(tag: String, number: Int): TopicPage {
        val reply = port?.let {
            val query = Uri.Builder().appendQueryParameter("page", number.toString()).apply {
                if (tag.isNotEmpty()) appendQueryParameter("tag", tag)
            }.build().encodedQuery
            gateway.httpText(it, "/api/annotations/topics?$query")
        }
        val offline = reply == null || reply.code < 0
        val data = if (offline) disk("page", tag, number) else checkNotNull(reply).parsed()
        val topics = data.getJSONArray("topics")
        val items = data.getJSONArray("items")
        return TopicPage(List(topics.length()) { topics.getJSONObject(it).run { getString("tag") to getInt("count") } },
            List(items.length()) { items.getJSONObject(it).run { TopicEntry(getString("book_key"), getString("book_title"), BookAnnotation(this)) } },
            data.getInt("total"), data.getInt("pages"), offline)
    }

    suspend fun open(dest: Dest.TopicOriginal): TopicPassage {
        if (port != null) {
            val api = AnnotationApi(gateway, port, dest.key)
            val reply = gateway.httpText(port, bookPath(dest.key, "/annotations/${Uri.encode(dest.id)}"))
            if (reply.code >= 0) {
                val current = BookAnnotation(reply.parsed().getJSONObject("item"))
                check(current.revision == dest.revision) { "摘录已变化，请返回刷新。" }
                val (chapter, target) = api.resolve(current)
                return TopicPassage(chapter, target, offline = false)
            }
        }
        val data = disk("original", dest.key, dest.id, dest.revision)
        val location = data.getJSONObject("location")
        val chapter = checkNotNull(EngineData.chapter(data.getJSONObject("chapter").toString()))
        val range = NoteRange(location)
        check(AnnotationText(chapter).matches(range)) { "不能确认原段，请核对正文。" }
        val offset = chapter.paragraphs[range.start.paragraph].offsetByCodePoints(0, range.start.offset)
        return TopicPassage(chapter, NovelTextTarget(range.start.paragraph, offset, "", true), offline = true)
    }
}
