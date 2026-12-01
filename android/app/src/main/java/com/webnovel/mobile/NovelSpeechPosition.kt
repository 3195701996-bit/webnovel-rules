package com.webnovel.mobile

import android.content.Context
import org.json.JSONObject
import java.security.MessageDigest

private fun fingerprint(text: String) = MessageDigest.getInstance("SHA-256")
    .digest(text.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }

internal data class SpeechPosition(
    val edition: String, val url: String, val title: String, val revision: String, val paragraph: Int, val original: String,
) {
    fun encode() = JSONObject().put("edition", edition).put("url", url).put("title", title)
        .put("revision", revision).put("paragraph", paragraph).put("original", original).toString()

    fun verify(version: String, chapter: ChapterContent, source: List<String>, markers: Set<String>) {
        val line = source.getOrNull(paragraph)
        check(edition == version && chapter.url == url && url.isNotBlank() && line != null &&
            revision == speechRevision(source, markers) && fingerprint(line) == original &&
            line !in markers && source.count { it == line } == 1) {
            "版本、正文已变化或原段重复，请核对原文后从当前段朗读。"
        }
    }

    companion object {
        fun decode(value: String?) = value?.let { runCatching {
            val o = JSONObject(it)
            SpeechPosition(o.getString("edition"), o.getString("url"), o.getString("title"),
                o.getString("revision"), o.getInt("paragraph"), o.getString("original"))
        }.getOrNull() }

        fun at(edition: String, chapter: ChapterContent, revision: String, index: Int, raw: String) =
            SpeechPosition(edition, chapter.url, chapter.name, revision, index, fingerprint(raw))
    }
}

// Both readers use the displayed body's original paragraphs, even when display aliases change.
internal fun speechRevision(lines: List<String>, markers: Set<String>) =
    fingerprint(lines.joinToString("\n") { if (it in markers) "I$it" else "T$it" })

internal class SpeechLibrary(private val context: Context, private val key: String) {
    private val prefs = context.getSharedPreferences("novel_speech", Context.MODE_PRIVATE)
    fun position() = SpeechPosition.decode(prefs.getString("place:$key", null))
    fun save(place: SpeechPosition) = prefs.edit().putString("place:$key", place.encode()).apply()
    fun catalog() = OfflineStore.novelCatalogFrom(OfflineStore.runtimeDir(context), key)

    fun row(catalog: OfflineStore.OfflineNovelCatalog, url: String): OfflineStore.OfflineNovelRow {
        val row = catalog.recordedRows.singleOrNull { it.url == url && url.isNotBlank() }
        check(row != null) { "章节标识已变更或重复，请核对目录。" }
        check(catalog.downloaded[row.index] == row) { "该章没有可用的本地正文。" }
        return row
    }
}
