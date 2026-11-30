package com.webnovel.mobile

import org.junit.Assert.*
import org.junit.Test

class PublicationNavigationTest {
    private val anchor = PublicationAnchor(2, "entry/b", "revision-b", 0)
    private val chapter = ChapterContent(2, "调查笔记", true, "调查笔记\n\n样本。", 1, null, 2,
        url = anchor.url, revision = anchor.revision)

    @Test fun opaqueLabelsKeepOrderAndFilterWithoutChangingCoordinates() {
        fun row(label: String) = """{"label":"$label","url":"entry/b","revision":"revision-b","index":2,"paragraph":0}"""
        val rows = listOf(row("iv"), row("A－2"), row("A－2"), row("42"), row(""), row("bad").replace("\"index\":2", "\"index\":0"))
        val nav = PublicationNavigation.parse("""{"pages":[${rows.joinToString(",")}],"landmarks":[]}""")!!
        assertEquals(listOf("iv", "A－2", "42"), nav.pages.map { it.label })
        assertEquals(PublicationEntry("A－2", anchor), filterPublicationEntries(nav.pages, " a-2 ").single())
        assertEquals("iv", filterPublicationEntries(nav.pages, "Ⅳ").single().label)
        assertTrue(filterPublicationEntries(nav.pages, "missing").isEmpty())
        assertNull(PublicationNavigation.parse("""{"pages":[]}"""))
    }

    @Test fun missingChaptersAndDuplicateLandmarksAreHiddenWithoutRemovingDistinctPages() {
        val heading = anchor.copy(paragraph = -1)
        val toc = listOf(ChapterItem(2, "调查笔记", true, false, "", "entry/b"),
            ChapterItem(3, "附录", false, false, "", "entry/c"))
        val page = PublicationEntry("iv", anchor)
        val landmark = PublicationEntry("正文起点", heading)
        val nav = PublicationNavigation(listOf(page, page.copy(label = "v"),
            page.copy(anchor = anchor.copy(index = 1)), page.copy(anchor = anchor.copy(url = "replaced")),
            page.copy(anchor = anchor.copy(index = 3, url = "entry/c"))),
            listOf(landmark.copy(label = "调查笔记"), landmark, landmark.copy(label = "另一个正文入口"),
                PublicationEntry("数据表", anchor)))
        val available = nav.availableIn(toc)
        assertEquals(listOf("iv", "v"), available.pages.map { it.label })
        assertEquals(listOf("正文起点", "数据表"), available.landmarks.map { it.label })
        assertEquals(PublicationNavigation(emptyList(), emptyList()), nav.availableIn(emptyList()))
    }

    @Test fun identityAndBoundsAreCheckedAgainstFreshContentIncludingHeadingOnlyChapters() {
        assertTrue(anchor.matches(chapter))
        assertTrue(anchor.matches(chapter.copy(index = 7)))
        assertFalse(anchor.matches(chapter.copy(url = "new")))
        assertFalse(anchor.matches(chapter.copy(revision = "new")))
        assertFalse(anchor.matches(chapter.copy(downloaded = false)))
        assertFalse(anchor.copy(paragraph = 1).matches(chapter))
        assertFalse(anchor.copy(paragraph = -2).matches(chapter))
        val onlyHeading = chapter.copy(content = chapter.name)
        assertTrue(anchor.copy(paragraph = -1).matches(onlyHeading))
        assertFalse(anchor.matches(onlyHeading))
    }
}
