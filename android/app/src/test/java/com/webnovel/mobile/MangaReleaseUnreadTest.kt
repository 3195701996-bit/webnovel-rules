package com.webnovel.mobile

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class MangaReleaseUnreadTest {
    private val releases = listOf("b1", "e1", "a1", "e2", "b2", "a2").map {
        MangaChapter(it, it.last().toString(), "卷一")
    }

    @Test fun unreadUsesExactPublishedIdsAndKeepsOriginalCatalogIndices() {
        val selected = setOf("a1", "a2")
        assertEquals(2, nextUnreadMangaChapter(releases, 0, emptySet(), selected))
        assertEquals(5, nextUnreadMangaChapter(releases, 0, setOf("a1"), selected))
        assertNull(nextUnreadMangaChapter(releases, 2, setOf("a2"), selected))
        assertNull(nextUnreadMangaChapter(releases, 0, emptySet(), emptySet()))
        assertEquals(1, nextUnreadMangaChapter(releases, 0, emptySet(), null))
    }

    @Test fun selectionInputRetainsReleaseIdentityEvenWhenTheDisplayNameIsUnknown() {
        val group = JSONObject().put("id", "estuary").put("name", "")
        val release = JSONObject().put("language", "zh").put("volume", "01").put("chapter", "03.50")
            .put("groups", JSONArray().put(group)).put("published_at", "2025-02-03T10:05:00Z")
        val c = JSONObject().put("id", "alternate").put("name", "3.5").put("release", release)
        val body = JSONObject().put("source", "mangadex").put("comic_id", "atlas").put("chapters", JSONArray().put(c))
        val chapter = requireNotNull(EngineData.mangaDetail(body.toString())).readingChapters.single()
        assertEquals("alternate", chapter.id)
        assertEquals("简体中文 · 未知译组", chapter.releaseLabel)
        val saved = JSONObject(requireNotNull(chapter.releaseJson))
        assertEquals("estuary", saved.getJSONArray("groups").getJSONObject(0).getString("id"))
        for (field in listOf("language", "volume", "chapter", "published_at")) assertEquals(release[field], saved[field])
    }
}
