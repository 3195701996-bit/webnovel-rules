package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MangaNextUnreadTest {
    private val chapters = (1..31).map { MangaChapter("ch-$it", "第 $it 话", "") }
    private val readIds = ((1..13) + (19..30)).map { "ch-$it" }.toSet()

    @Test fun staleIdsOnlyMigrateToAUniqueChapterOfTheSameKind() {
        val catalog = listOf(
            MangaChapter("volume", "第24卷", ""),
            MangaChapter("bonus", "24话的店长", "其他系列"),
            MangaChapter("issue", "第24話", "默认"),
        )
        assertEquals(2, MangaResumeResolver.resolve(catalog, "retired", "第二十四话", -1))
        assertEquals(-1, MangaResumeResolver.resolve(catalog.take(2), "retired", "第24话", -1))
        assertEquals(-1, MangaResumeResolver.resolve(listOf(MangaChapter("split", "第3.10话", "")),
            "retired", "第03.1話", -1))
        val editions = catalog + MangaChapter("another-issue", "第024话", "其他版本")
        assertEquals(-1, MangaResumeResolver.resolve(editions, "retired", "第24话", -1))
        assertEquals(3, MangaResumeResolver.resolve(editions, "another-issue", "旧话名", -1))
    }

    @Test fun gapsAndLastChapterFollowTheCurrentIndexWithoutWrapping() {
        assertEquals(13, nextUnreadMangaChapter(chapters, 11, readIds))
        assertEquals(30, nextUnreadMangaChapter(chapters, 17, readIds))
        assertNull(nextUnreadMangaChapter(chapters, 17, readIds + "ch-31"))
        assertNull(nextUnreadMangaChapter(chapters, 30, readIds))
        assertNull(nextUnreadMangaChapter(chapters, -1, readIds))
        assertNull(nextUnreadMangaChapter(emptyList(), 0, readIds))
    }

    @Test fun usesOnlyIdsAndOrderFromTheOpenCatalog() {
        val catalog = listOf(
            MangaChapter("volume", "第 1 卷", "卷"),
            MangaChapter("volume", "第 1 卷", "卷"),
            MangaChapter("", "未知", ""),
            MangaChapter("z", "番外", "乙"),
            MangaChapter("a", "番外", "甲"),
        )
        assertEquals(3, nextUnreadMangaChapter(catalog, 0, emptySet()))
        assertEquals(4, nextUnreadMangaChapter(catalog, 0, setOf("z", "remote-only")))
        assertNull(nextUnreadMangaChapter(catalog.dropLast(1), 0, setOf("z")))
    }

    @Test fun onlyAValidSingleBookResponseEstablishesTheReadSet() {
        fun parse(body: String, status: Int = 200) =
            EngineData.mangaReadChapterIds(HttpText(status, body), "copymanga_web", "series")
        fun history(fields: String) = """{"history":[{"source":"copymanga","comic_id":"series",$fields}]}"""
        assertEquals(emptySet<String>(), parse("""{"history":[]}"""))
        assertEquals(emptySet<String>(), parse(history(""""read_chapter_ids":[]""")))
        assertEquals(setOf("ch-2"), parse(history(""""idx":27,"read_chapter_ids":["ch-2","ch-2"]""")))
        assertNull(parse("""{"history":[]}""", 503))
        assertNull(parse("""{"recoverable":true,"history":[]}"""))
        assertNull(parse("""{"error":"unavailable","history":[]}"""))
        assertNull(parse("invalid JSON"))
        assertNull(parse("""{}"""))
        assertNull(parse(history(""""idx":27""")))
        assertNull(parse(history(""""read_chapter_ids":["ch-2",null]""")))
        assertNull(parse("""{"history":[{"source":"copymanga","comic_id":"other","read_chapter_ids":[]}]}"""))
        assertNull(parse("""{"history":[{},{}]}"""))
    }
}
