package com.webnovel.mobile

import org.json.JSONObject
import java.net.URI
import java.net.URLEncoder

/** A shelf reference describes how this particular copy was opened. */
internal data class EditionRef(
    val kind: String, val key: String, val title: String, val source: String = "",
    val url: String = "", val local: Boolean = false, val cached: Boolean? = null,
) {
    fun json(): JSONObject = JSONObject().put("kind", kind).put("title", title).apply {
        if (key.isNotEmpty()) put("key", key)
        if (source.isNotEmpty()) put("source", source)
        if (url.isNotEmpty()) put("url", url)
        if (local) put("local", true)
    }

    fun path(): String {
        val ref = json()
        return ref.keys().asSequence().joinToString("&", prefix = "/api/edition-links?") { field ->
            val value = if (field == "local") "1" else ref.getString(field)
            field + "=" + URLEncoder.encode(value, "UTF-8")
        }
    }

    fun sameEdition(other: EditionRef): Boolean {
        if (kind != other.kind) return false
        if (kind == "manga") return key == other.key && sameMangaIdentitySource(source, other.source)
        if (key.isNotEmpty() && other.key.isNotEmpty()) return key == other.key
        return url.isNotEmpty() && source == other.source && url == other.url
    }

    val canOpen: Boolean get() = kind == "manga" || url.isNotEmpty() || cached != false
    val identityTag: String get() = "edition_identity:$kind:$source:${key.ifEmpty { url }}"
    val displayTitle: String get() =
        if ((title == key || title == url) && title.length > 32) {
            if (kind == "novel") "未命名小说" else "未命名漫画"
        } else title

    val routeLabel: String get() {
        val mode = when {
            kind == "manga" -> if (local) "本地目录" else "在线目录"
            !canOpen -> "本地文件不可用"
            url.isEmpty() || cached == true -> "本地书库"
            else -> "在线书源"
        }
        val provider = when {
            source == "local_cbz" -> "CBZ"
            source.startsWith("https://") || source.startsWith("http://") ->
                runCatching { URI(source).host }.getOrNull().orEmpty()
            else -> source
        }
        val shortSource = if (provider.length > 24) provider.take(23) + "…" else provider
        return listOf(mode, shortSource).filter(String::isNotBlank).joinToString(" · ")
    }

    fun openDetail(open: (Dest) -> Unit, preview: (JSONObject) -> Unit) {
        if (!canOpen) return
        when {
            kind == "manga" -> open(Dest.MangaDetail(source, key, localCatalog = local))
            url.isEmpty() || cached == true -> open(Dest.Detail(key))
            else -> preview(json())
        }
    }

    companion object {
        fun from(row: JSONObject): EditionRef {
            val kind = row.getString("kind")
            val key = row.optString("key")
            val title = row.getString("title")
            val source = row.optString("source")
            return when (kind) {
                "novel" -> {
                    val url = row.optString("url")
                    val cached = row.opt("cached") as? Boolean
                    require(key.isNotBlank() || url.isNotBlank())
                    if (url.isBlank()) EditionRef(kind, key, title, cached = cached)
                    else {
                        require(source.isNotBlank())
                        EditionRef(kind, key, title, source, url, cached = cached)
                    }
                }
                "manga" -> {
                    require(key.isNotBlank() && source.isNotBlank())
                    EditionRef(kind, key, title, source, local = row.optBoolean("local") || source == "local_cbz")
                }
                else -> error("未知作品类型")
            }
        }
    }
}

// A downloaded catalog may have been restored under a legacy key. Its normal entry uses that disk key.
internal fun BookDetail.editionRef(bookKey: String) = EditionRef("novel", bookKey, name.ifBlank { bookKey })

internal data class EditionMember(
    val work: EditionRef, val label: String, val owned: Boolean, val preferred: Boolean,
    val current: Boolean,
)

/** Add a short discriminator only where all the visible identifying text would otherwise match. */
internal fun editionCaptions(labels: Map<EditionRef, String>): Map<EditionRef, String> = buildMap {
    val ties = labels.keys.groupBy { work -> Triple(work.displayTitle, labels.getValue(work).ifEmpty { work.displayTitle }, work.routeLabel) }
    for ((_, works) in ties) {
        if (works.size == 1) {
            val work = works.single()
            put(work, work.routeLabel)
            continue
        }
        val byCode = works.groupBy { work ->
            val id = if (work.source.isNotEmpty() && work.key.startsWith(work.source + "_"))
                work.key.removePrefix(work.source + "_") else work.key.removePrefix("local_")
            id.ifEmpty { work.key }.take(8)
        }
        for ((code, matches) in byCode) {
            // Keep suffixes stable when opening a different member moves it to the top.
            matches.sortedWith(compareBy({ it.key }, { it.source }, { it.url })).forEachIndexed { index, work ->
                val suffix = if (matches.size == 1) code else "$code-${index + 1}"
                put(work, "${work.routeLabel} · #$suffix")
            }
        }
    }
}

internal data class EditionGroup(val revision: String, val editions: List<EditionMember>) {
    companion object {
        fun from(data: JSONObject, work: EditionRef): EditionGroup {
            val revision = data.get("revision") as String
            val members = data.getJSONArray("editions").shelfObjects().map { row ->
                val ref = EditionRef.from(row)
                require(ref.kind == work.kind)
                EditionMember(ref, row.getString("label"), row.getBoolean("owned"),
                    row.getBoolean("preferred"), row.getBoolean("current"))
            }
            require(members.count { it.current } == 1) { "无法确认当前版本" }
            return EditionGroup(revision, members)
        }
    }
}

internal class EditionConflict(message: String) : Exception(message)

internal sealed interface EditionChange {
    data class Link(val other: EditionRef, val revision: String) : EditionChange
    data class Own(val owned: Boolean) : EditionChange
    data class Label(val label: String) : EditionChange
    data object Prefer : EditionChange
    data object ClearPreferred : EditionChange
    data object Unlink : EditionChange
}

internal class EditionApi(private val gateway: MangaSearchGateway, private val port: Int) {
    suspend fun group(work: EditionRef): EditionGroup =
        EditionGroup.from(gateway.httpText(port, work.path()).shelfResponse("读取作品版本"), work)

    suspend fun change(anchor: EditionRef, member: EditionMember, revision: String, change: EditionChange): EditionGroup {
        val work = member.work
        val action = when (change) {
            is EditionChange.Link -> {
                require(member.current && work.kind == change.other.kind && !work.sameEdition(change.other))
                "link"
            }
            is EditionChange.Own -> "own"
            is EditionChange.Label -> "label"
            EditionChange.Prefer -> "prefer"
            EditionChange.ClearPreferred -> "clear_preferred"
            EditionChange.Unlink -> "unlink"
        }
        val link = change as? EditionChange.Link
        // JSONObject omits null values. Every top-level wire key stays visible to the request guard.
        val body = JSONObject().put("action", action).put("revision", revision).put("work", work.json())
            .put("other", link?.other?.json()).put("other_revision", link?.revision)
            .put("owned", (change as? EditionChange.Own)?.owned).put("label", (change as? EditionChange.Label)?.label)
        val result = gateway.httpPost(port, "/api/edition-links", body.toString())
        if (result.code == 409) {
            val reason = runCatching { JSONObject(result.body).getString("error") }.getOrNull()
            throw EditionConflict(reason ?: "版本关系已变化，请核对最新版本后再操作")
        }
        val updated = result.shelfResponse("更新作品版本")
        return if (member.current) EditionGroup.from(updated, work) else group(anchor)
    }
}
