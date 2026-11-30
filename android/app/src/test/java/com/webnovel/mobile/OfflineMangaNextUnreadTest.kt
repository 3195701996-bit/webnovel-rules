package com.webnovel.mobile

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class OfflineMangaNextUnreadTest {
    @get:Rule val tmp = TemporaryFolder()

    private fun manifest(source: String, rows: List<Pair<String, String>>, media: Set<String>) {
        val dir = File(tmp.root, "manga/downloads/$source/book").apply { mkdirs() }
        val entries = JSONArray()
        for ((id, label) in rows) {
            entries.put(JSONObject().put("id", id).put("name", label))
            if (id in media) File(dir, id).apply { mkdirs() }.resolve("0000.jpg")
                .writeBytes(byteArrayOf(0xff.toByte(), 0xd8.toByte()) + ByteArray(16))
        }
        File(dir, "_info.json").writeText(JSONObject().put("chapters", entries).toString())
    }

    @Test fun localOrderAndHistoryAliasesUseTheSameReadableUnits() {
        val rows = listOf("e10" to "第10话", "v10" to "10卷", "e2" to "第2话",
            "v2" to "Volume 2", "v1" to "第一卷", "missing" to "第3话")
        manifest("copymanga", rows, setOf("v1", "v2", "v10", "e2", "e10"))
        manifest("copymanga_web", listOf("old-v2" to "Ｖｏｌｕｍｅ ２"), emptySet())
        val catalog = OfflineStore.mangaFileCatalog(tmp.root, "copymanga_web", "book")
        assertEquals(listOf("v1", "v2", "v10", "e2", "e10"), catalog.readingChapters.map { it.id })
        assertEquals("v2", catalog.resolveReadId("old-v2", "第2话"))
        assertEquals("v2", catalog.resolveReadId("", "第二卷"))
        assertEquals("e2", catalog.resolveReadId("old", "第０２話"))
        assertNull(catalog.resolveReadId("missing", "第2话"))
        assertNull(catalog.resolveReadId("", "2-3话"))
        assertNull(catalog.resolveReadId("", "番外2"))
        assertEquals(emptySet<String>(), OfflineStore.mangaFileReadIds(tmp.root, "copymanga", "book", catalog))
    }

    @Test fun sameNamesStayAmbiguousEvenIfOnlyOneCopyHasPages() {
        val rows = listOf("a" to "番外", "b" to "番外", "c" to "第2–3话", "d" to "第2卷 第3话")
        manifest("copy", rows, setOf("a", "c", "d"))
        val catalog = OfflineStore.mangaFileCatalog(tmp.root, "copy", "book")
        assertNull(catalog.resolveReadId("removed", "番外"))
        assertEquals("a", catalog.resolveReadId("a", "重命名"))
        assertEquals("c", catalog.resolveReadId("", "２至３話"))
        assertNull(catalog.resolveReadId("", "第2话"))
        assertNull(catalog.resolveReadId("", "第3话"))
    }

    @Test fun onlyIdentityAliasesOfTheSameWorkCanSupplyReadHistory() {
        assertTrue(OfflineStore.matchesMangaHistoryKey("copymanga_web:series:one", "copymanga", "series:one"))
        assertTrue(OfflineStore.matchesMangaHistoryKey("jm:JM 0123", "jm", "0123"))
        assertFalse(OfflineStore.matchesMangaHistoryKey("jm:123", "jm", "0123"))
        assertFalse(OfflineStore.matchesMangaHistoryKey("other:series", "copymanga", "series"))
        assertFalse(OfflineStore.matchesMangaHistoryKey("copymanga:other", "copymanga_web", "series"))
    }
}
