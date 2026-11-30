package com.webnovel.mobile

import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class ResegmentedTxtResumeTest {
    @get:Rule val temp = TemporaryFolder()
    private val digest = "a".repeat(64)
    private val key = "local_$digest"
    private val old = "urn:webnovel:local:$digest:2"
    private val newUrl = "urn:webnovel:txt:$digest:" + "b".repeat(64)
    private val first = "urn:webnovel:local:$digest:1"
    private val progress get() = File(temp.root, "book_progress.json")

    private fun manifest(vararg urls: String, revised: Boolean = true, format: String = "txt") {
        val dir = File(temp.root, "books/$key").apply { mkdirs() }
        val imported = JSONObject().put("format", format).put("sha256", digest)
        if (revised) imported.put("chapter_apply_revision", "reviewed")
        val chapters = JSONArray()
        for (url in urls) {
            // Equal titles cannot be used to guess which section survived.
            chapters.put(JSONObject().put("name", "复测手记").put("url", url))
            File(dir, OfflineStore.cacheKeyOf(url) + ".cache").writeText("断面复核 $url")
        }
        File(dir, "_state.json").writeText(JSONObject().put("local_import", imported)
            .put("chapters", chapters).toString())
    }

    private fun save(record: JSONObject) = progress.writeText(JSONObject().put(key, record).toString())
    private fun shelf() = OfflineStore.novelsFrom(temp.root).single()
    private fun catalog() = OfflineStore.novelCatalogFrom(temp.root, key)
    private fun cursor(record: JSONObject) = DiskCursor(key, record, 10.0, false)

    // RecentReadingWidget freezes only these three novel fields in its PendingIntent.
    private fun widgetAnchor(record: JSONObject): String {
        val bound = bindNovelShortcutOrdinal(temp.root, cursor(record)).record
        val snapshot = JSONObject()
        for (field in listOf("chapter_url", "name", "pct")) if (bound.has(field)) snapshot.put(field, bound.get(field))
        return JSONObject().put("key", key).put("manga", false)
            .put("record", snapshot).toString()
    }

    @Test fun bothLegacyOrdinalFieldsFollowTheOriginalOnShelfReaderAndFrozenWidget() = runBlocking {
        manifest(first, newUrl, old)
        for (field in listOf("idx", "index")) {
            val bare = JSONObject().put(field, 2).put("pct", 61)
            save(bare)
            val before = progress.readText()
            assertEquals(3, shelf().startIndex)
            assertFalse(shelf().needsSelection)
            assertEquals(old, catalog().startRow(2)?.url)
            val offline = resolveReadingCursor(temp.root, cursor(bare), null) as ShortcutResult.Open
            val target = offline.dest as Dest.OfflineNovel
            assertEquals(3, target.index)
            assertEquals(old, target.row?.url)
            assertEquals(61, target.pct)
            val anchor = widgetAnchor(bare)
            assertFalse(bare.has("chapter_url"))
            assertEquals(before, progress.readText())

            save(JSONObject().put("chapter_url", newUrl).put("idx", 2))
            val tapped = openWidgetReading(temp.root, anchor) { error("小组件必须使用发布时的章节") }
            val online = (tapped as ShortcutResult.Open).dest as Dest.Novel
            assertEquals(key, online.key)
            assertEquals(3, online.index)
            assertEquals(61, online.pct)
            assertEquals(old, online.url)
        }
    }

    @Test fun removedOriginalRequiresSelectionButNewChapterCanBeSelectedAndResumed() = runBlocking {
        manifest(first, old)
        val bare = JSONObject().put("idx", 2).put("pct", 76)
        save(bare)
        val anchor = widgetAnchor(bare)
        manifest(first, newUrl)
        assertTrue(shelf().needsSelection)
        assertEquals(0, shelf().startIndex)
        val current = catalog()
        assertNull(current.startRow(2))
        assertTrue(resolveReadingCursor(temp.root, cursor(bare), null) is ShortcutResult.Unavailable)
        for (snapshot in listOf(anchor, widgetAnchor(bare))) {
            assertTrue(openWidgetReading(temp.root, snapshot, null) is ShortcutResult.Unavailable)
        }
        // The reader's explicit TOC branch passes the selected row directly.
        val selected = current.downloaded.getValue(2)
        assertEquals(newUrl, current.read(selected)?.chapter?.url)
        val explicit = JSONObject().put("idx", 1).put("chapter_url", newUrl).put("pct", 24)
        save(explicit)
        assertEquals(2, shelf().startIndex)
        assertEquals(selected, catalog().startRow(1))
        val tap = openWidgetReading(temp.root, widgetAnchor(explicit), null) as ShortcutResult.Open
        assertEquals(Dest.OfflineNovel(key, 2, selected, 24), tap.dest)
        assertEquals(newUrl, JSONObject(progress.readText()).getJSONObject(key).getString("chapter_url"))
    }

    @Test fun missingOriginalCacheAndMalformedOrdinalDoNotOpenTheOtherCachedRow() = runBlocking {
        manifest(first, newUrl, old)
        File(temp.root, "books/$key/" + OfflineStore.cacheKeyOf(old) + ".cache").delete()
        for (ordinal in listOf(2, "2", 2.5, 0)) {
            val record = JSONObject().put("idx", ordinal).put("index", 1)
            save(record)
            assertTrue(shelf().needsSelection)
            assertNull(catalog().startRow(2))
            assertTrue(openWidgetReading(temp.root, widgetAnchor(record), null) is ShortcutResult.Unavailable)
        }
    }

    @Test fun ordinaryOrdinalAndNamedProgressKeepTheirExistingRules() = runBlocking {
        val bare = JSONObject().put("idx", 2)
        save(bare)
        for ((revised, format) in listOf(false to "txt", true to "epub")) {
            manifest(first, newUrl, old, revised = revised, format = format)
            assertEquals(2, shelf().startIndex)
            assertEquals(newUrl, catalog().startRow(2)?.url)
            assertTrue(openWidgetReading(temp.root, widgetAnchor(bare), null) is ShortcutResult.Unavailable)
        }
        manifest(first, newUrl, old)
        val ambiguous = JSONObject().put("idx", 2).put("name", "复测手记")
        save(ambiguous)
        assertTrue(shelf().needsSelection)
        assertNull(catalog().startRow(2))
        assertTrue(openWidgetReading(temp.root, widgetAnchor(ambiguous), null) is ShortcutResult.Unavailable)
    }
}
