package com.webnovel.mobile

import android.content.Context
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject

internal enum class SpeechRole(val key: String, val label: String) {
    Text("text", "正文"), Page("page", "页码"), Note("note", "脚注"), Image("image", "插图描述")
}

internal data class SpeechSegment(val role: SpeechRole, val text: String)
internal typealias SpeechScript = List<List<SpeechSegment>>

internal class SpeechRolePreferences(context: Context) {
    private val prefs = context.getSharedPreferences("novel_speech", Context.MODE_PRIVATE)

    fun read(): Set<SpeechRole> = SpeechRole.entries.filterTo(mutableSetOf()) {
        it == SpeechRole.Text || prefs.getBoolean("read:${it.key}", false)
    }

    fun save(role: SpeechRole, enabled: Boolean) {
        if (role != SpeechRole.Text) prefs.edit().putBoolean("read:${role.key}", enabled).apply()
    }
}

private fun speechScript(data: JSONObject, url: String, revision: String, count: Int,
                          transform: NovelDisplayTransform): SpeechScript {
    val paragraphs = data.getJSONArray("paragraphs")
    check(data.getString("chapter_url") == url && data.getString("revision") == revision && paragraphs.length() == count) {
        "朗读片段与当前正文不一致，请重新打开本章。"
    }
    return List(count) { n ->
        val row = paragraphs.getJSONArray(n)
        List(row.length()) { i ->
            val item = row.getJSONObject(i)
            val key = item.getString("role")
            val role = SpeechRole.entries.singleOrNull { it.key == key } ?: error("无法识别此朗读角色，请检查应用版本。")
            SpeechSegment(role, transform.paragraph(item.getString("text"), emptySet()).text)
        }
    }
}

internal fun diskSpeechSegments(context: Context, bookKey: String, url: String, revision: String): JSONObject {
    synchronized(Python::class.java) {
        if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
    }
    return JSONObject(Python.getInstance().getModule("android_speech_segments")
        .callAttr("read", OfflineStore.runtimeDir(context).resolve("books").path, bookKey, url, revision).toString())
}

internal suspend fun SpeechNavigation.loadScript(context: Context, key: String, chapter: ChapterContent, count: Int,
                                                transform: NovelDisplayTransform): SpeechScript {
    val address = chapter.recapAddress ?: error("无法对应原书段落，请重新打开本章。")
    val response = segments?.invoke(chapter) ?: diskSpeechSegments(context, key, chapter.url, address.revision)
    val shift = address.paragraphShift
    val rows = speechScript(response, chapter.url, address.revision, count + shift, transform)
    return if (shift == 0) rows else List(count) { rows.getOrNull(it + shift).orEmpty() }
}
