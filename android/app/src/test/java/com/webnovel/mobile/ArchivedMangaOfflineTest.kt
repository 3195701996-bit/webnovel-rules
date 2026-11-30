package com.webnovel.mobile

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.Base64

class ArchivedMangaOfflineTest {
    @get:Rule val temp = TemporaryFolder()

    @Test fun sameComicAndChapterIdsRemainReadableAcrossRetiredSources() {
        val root = temp.root
        val sources = listOf("wukong_friends", "peppercarrot")
        val index = JSONArray()
        // Two distinct, valid PNG pages from synthetic 2×4 and 3×4 images.
        val pagesBySource = listOf(
            "iVBORw0KGgoAAAANSUhEUgAAAAIAAAAECAIAAAArjXluAAAAFElEQVR4nGNkatBgYGBgYgADVAoAEaoAslbnXa8AAAAASUVORK5CYII=",
            "iVBORw0KGgoAAAANSUhEUgAAAAMAAAAECAIAAADETxJQAAAAE0lEQVR4nGNkbtBgAAMmCIWDBQAaBQCzVqbRkwAAAABJRU5ErkJggg==",
        ).map { Base64.getDecoder().decode(it) }
        sources.forEachIndexed { i, source ->
            val comic = root.resolve("manga/downloads/$source/edition")
            val chapter = comic.resolve("001").apply { mkdirs() }
            val page = chapter.resolve("0000.png")
            page.writeBytes(pagesBySource[i])
            comic.resolve("_info.json").writeText("""{"chapters":[{"id":"001","name":"第一话","download_page_count":1},{"id":"002","name":"第二话"}]}""")
            index.put(JSONObject().put("source", source).put("comic_id", "edition").put("title", "存档 $i"))
        }
        root.resolve("manga/_library.json").writeText(index.toString())

        val shelf = OfflineStore.mangaFrom(root).associateBy { it.source }
        assertEquals(sources.toSet(), shelf.keys)
        sources.forEachIndexed { i, source ->
            val book = shelf.getValue(source)
            assertEquals("edition", book.comicId)
            assertEquals("存档 $i", book.title)
            assertEquals(1, book.chapterCount)
            val (id, pages) = OfflineStore.mangaChaptersFrom(root, source, book.comicId).single()
            assertEquals("001", id)
            val page = pages.single()
            assertEquals(root.resolve("manga/downloads/$source/edition/001/0000.png"), page)
            assertArrayEquals(pagesBySource[i], page.readBytes())
        }
    }
}
