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

    private fun manifest(source: String, rows: List<Pair<String, String>>, media: Set<String>,
                         annotate: (JSONObject) -> Unit = {}) {
        val dir = File(tmp.root, "manga/downloads/$source/book").apply { mkdirs() }
        val entries = JSONArray()
        for ((id, label) in rows) {
            entries.put(JSONObject().put("id", id).put("name", label).also(annotate))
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

    @Test fun separateEditionsKeepTheirOwnPagesAndHistory() {
        fun edition(alias: String, id: String, group: String) {
            manifest(alias, listOf(id to "第41话"), setOf(id)) { it.put("group", group) }
        }
        edition("copymanga", "first", "初版")
        edition("copymanga_web", "revised", "修订版")
        val catalog = OfflineStore.mangaFileCatalog(tmp.root, "copymanga", "book")
        assertEquals(mapOf("first" to "初版", "revised" to "修订版"),
            catalog.readingChapters.associate { it.id to it.group })
        for ((id, pages) in catalog.chapters) {
            assertEquals(id, pages.single().parentFile?.name)
            assertEquals(id, catalog.resolveReadId(id, "第41话"))
        }
        assertNull(catalog.resolveReadId("", "第41话"))
        File(tmp.root, "manga/downloads/copymanga/book/first").deleteRecursively()
        OfflineStore.invalidateMangaIndex(tmp.root, "copymanga", "book")
        val remaining = OfflineStore.mangaFileCatalog(tmp.root, "copymanga", "book")
        assertNull(remaining.resolveReadId("first", "第41话"))
        assertNull(remaining.resolveReadId("", "第41话"))
    }

    @Test fun namedReleasesAndArchivedRowsRequireExactIds() {
        val rows = listOf("edition" to "第1话", "slot" to "第2话", "archive" to "第3话")
        manifest("copymanga", rows, rows.map { it.first }.toSet()) { row ->
            when (row.getString("id")) {
                "edition" -> row.put("release", JSONObject().put("language", "zh"))
                "slot" -> row.put("release_slot", "slot-2")
                "archive" -> row.put("local_archive", true)
            }
        }
        manifest("copymanga_web", rows.dropLast(1).map { "old-" + it.first to it.second }, emptySet())
        val catalog = OfflineStore.mangaFileCatalog(tmp.root, "copymanga", "book")
        for ((id, label) in rows) {
            assertEquals(id, catalog.resolveReadId(id, label))
            assertNull(catalog.resolveReadId("old-$id", label))
            assertNull(catalog.resolveReadId("", label))
        }
    }

    @Test fun cachedReleaseNamesFollowExactChapterIdsAcrossBothOfflineCatalogs() {
        val rows = listOf("a" to "第2话", "b" to "第2话", "missing" to "第3话")
        manifest("mangadex", rows, setOf("a", "b"))
        val dir = File(tmp.root, "manga/_cache/mangadex/book").apply { mkdirs() }
        val chapters = JSONArray()
        for ((id, name) in rows) {
            val groups = JSONArray().put(JSONObject.NULL).put(JSONObject().put("name", "译组-$id"))
            chapters.put(JSONObject().put("id", id).put("name", name)
                .put("release", JSONObject().put("language", "zh").put("groups", groups)))
        }
        File(dir, "_info_full.json").writeText(JSONObject().put("data", JSONObject().put("chapters", chapters)).toString())
        val catalog = OfflineStore.mangaFileCatalog(tmp.root, "mangadex", "book")
        for (chapter in catalog.recordedChapters + catalog.readingChapters) {
            assertEquals("简体中文 · 译组-${chapter.id}", chapter.releaseLabel)
        }
        assertEquals(setOf("a", "b"), catalog.readingChapters.map { it.id }.toSet())
        assertEquals(3, catalog.recordedChapters.size)
        assertNull(catalog.resolveReadId("", "第2话"))
    }

    @Test fun equivalentMainGroupNamesStillShareLegacyIds() {
        manifest("copymanga", listOf("new" to "第2话"), setOf("new")) { it.put("group", "默認") }
        manifest("copymanga_web", listOf("old" to "第2话"), emptySet()) { it.put("group", "正篇") }
        val catalog = OfflineStore.mangaFileCatalog(tmp.root, "copymanga", "book")
        assertEquals("new", catalog.resolveReadId("old", "第2话"))
    }

    @Test fun fullCatalogRecoversExactDiskChaptersWithoutPromotingReaderCache() {
        manifest("copymanga", listOf("old" to "第41话"), setOf("old")) { it.put("group", "初版") }
        val book = File(tmp.root, "manga/downloads/copymanga/book")
        val cache = File(tmp.root, "manga/_cache/copymanga/book")
        val page = File(book, "old/0000.jpg").readBytes()
        for (id in listOf("volume", "new", "short", "old.repair_old")) {
            File(book, id).apply { mkdirs() }.resolve("0000.jpg").writeBytes(page)
        }
        File(cache, "preview").apply { mkdirs() }.resolve("0000.jpg").writeBytes(page)
        val file = File(cache, "_info_full.json")
        val snapshot = """{"data":{"title":"测绘集","volumes":[{"id":"volume","name":"上册"}],
            "chapters":[{"id":"new","name":"第41话","group":"修订版"},
            {"id":"short","name":"第42话","download_page_count":2},{"id":"preview","name":"第43话"}]}}"""
        file.writeText(snapshot)
        fun catalog() = OfflineStore.mangaFileCatalog(tmp.root, "copymanga", "book")
        val recovered = catalog()
        assertEquals(listOf("volume", "old", "new"), recovered.readingChapters.map { it.id })
        assertEquals(listOf("volume", "old", "new", "short", "preview"), recovered.recordedChapters.map { it.id })
        assertEquals(listOf("上册", "第41话", "第41话"), recovered.readingChapters.map { it.label })
        assertEquals(setOf("初版", "修订版"), recovered.readingChapters.drop(1).map { it.group }.toSet())
        assertNull(recovered.resolveReadId("", "第41话"))
        assertNull(recovered.resolveReadId("preview", "第43话"))
        assertEquals("volume", recovered.resolveReadId("", "上册"))
        assertEquals("测绘集", OfflineStore.diskManga(tmp.root, "copymanga", "book")?.title)
        file.writeText(snapshot.replace("上册", "上册修订"))
        assertEquals("上册修订", catalog().readingChapters.first().label)
        assertSame(catalog(), catalog())
    }

    @Test fun compatibleFragmentsNeedAllExpectedPagesAndTheSameId() {
        val name = listOf("v" to "第一卷")
        manifest("copymanga", name, setOf("v")) { it.put("download_page_count", 3) }
        manifest("copymanga_web", name, emptySet())
        val canonical = File(tmp.root, "manga/downloads/copymanga/book/v")
        val legacy = File(tmp.root, "manga/downloads/copymanga_web/book/v").apply { mkdirs() }
        val page = File(canonical, "0000.jpg").readBytes()
        File(legacy, "0002.jpg").writeBytes(page)
        fun catalog() = OfflineStore.mangaFileCatalog(tmp.root, "copymanga", "book")
        assertTrue(catalog().chapters.isEmpty())
        File(legacy, "0001.jpg").writeBytes(page)
        OfflineStore.invalidateMangaIndex(tmp.root, "copymanga", "book")
        assertEquals(listOf(File(canonical, "0000.jpg"), File(legacy, "0001.jpg"), File(legacy, "0002.jpg")),
            catalog().chapters.single().second)
        manifest("copymanga_web", name, emptySet()) { it.put("download_page_count", 4) }
        assertTrue(catalog().chapters.isEmpty())
    }

    @Test fun onlyIdentityAliasesOfTheSameWorkCanSupplyReadHistory() {
        assertTrue(OfflineStore.matchesMangaHistoryKey("copymanga_web:series:one", "copymanga", "series:one"))
        assertTrue(OfflineStore.matchesMangaHistoryKey("jm:JM 0123", "jm", "0123"))
        assertFalse(OfflineStore.matchesMangaHistoryKey("jm:123", "jm", "0123"))
        assertFalse(OfflineStore.matchesMangaHistoryKey("other:series", "copymanga", "series"))
        assertFalse(OfflineStore.matchesMangaHistoryKey("copymanga:other", "copymanga_web", "series"))
    }
}
