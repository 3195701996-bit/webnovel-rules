package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import android.view.WindowManager
import org.json.JSONObject
import org.junit.Assume.assumeTrue
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File

class ReadingPagesDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val novel = SelfTestBook("pages103-survey-a", "潮滩测量手记")
    private val twin = SelfTestBook("pages103-survey-b", novel.title)
    private val comic = SelfTestComic(comicId = "pages103-comic")
    private val offsetPx = 15
    private val stage get() = InstrumentationRegistry.getArguments().getString("pagesStage").orEmpty()
    private var ownsFixtures = false
    private fun persisted() = ReadingPages(ctx)
    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 35000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun tag(text: String) = node(hasTestTag(text))
    private fun tap(text: String) = node(hasText(text) and hasClickAction()).performClick()
    private fun pagesFromNovel() {
        node(hasContentDescription("阅读设置")).performClick()
        tag("reader_pages").performClick()
        tag("reading_pages_list")
    }
    private fun screen(name: String) {
        val dir = File(ctx.getExternalFilesDir(null), "reading-pages-103").apply { mkdirs() }
        ui.waitForIdle()
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        automation.waitForIdle(500, 5000)
        val bitmap = automation.takeScreenshot()
        try { File(dir, "$name.png").outputStream().use { assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)) } }
        finally { bitmap.recycle() }
    }

    @Before fun setup() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        assumeTrue("Requires an isolated reader library", persisted().pages.all {
            it.book.key in setOf(novel.bookKey, twin.bookKey, comic.comicIdValue)
        } && !ctx.getSharedPreferences("reader_interface_lock", 0).contains("timing"))
        ownsFixtures = true
        if (stage == "restored") return
        novel.create()
        val folder = File(ctx.filesDir, "runtime/books/${novel.bookKey}")
        val file = folder.listFiles()!!.single { it.name.endsWith(".cache") }
        file.writeText(SelfTestBook.CHAPTER1_NAME + "\n\n" + (1..120).joinToString("\n") { "测线第 ${it} 站记录了高程与闭合差。" })
        comic.create()
        ui.activityRule.scenario.recreate()
    }
    @After fun cleanup() {
        ui.activityRule.scenario.close()
        if (!ownsFixtures || stage == "prepare") return
        ctx.getSharedPreferences("reader_interface_lock", 0).edit().remove("timing").commit()
        ctx.getSharedPreferences("reading_pages", Context.MODE_PRIVATE).edit().clear().commit()
        novel.cleanupFixtureOnly()
        twin.cleanupFixtureOnly()
        comic.cleanupFixtureOnly()
    }

    @Test fun novelAndComicSwitchCloseReturnAndRestart() {
        if (stage == "restored") {
            tag("novel_chapter_body")
            tag("novel_chapter_body").assert(hasAnyDescendant(hasText("测线第 45 站记录了高程与闭合差。")))
            assertEquals(offsetPx, persisted().active?.scroll?.offset)
            assertEquals(2, persisted().pages.size)
            pagesFromNovel()
            node(hasText(SelfTestComic.TITLE) and hasClickAction()).performClick()
            node(hasTestTag("manga_pages") or hasTestTag("manga_pager"))
            ui.tapReaderCenterAndShowControls()
            tag("reader_progress_label").assertTextContains("2/2页", substring = true)
            return
        }
        ui.openCachedNovel(novel.title)
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        val body = tag("novel_chapter_body")
        body.performScrollToIndex(45)
        body.performSemanticsAction(SemanticsActions.ScrollBy) { scroll -> scroll(0f, offsetPx.toFloat()) }
        ui.waitUntil(10000) { persisted().active?.scroll?.let { it.paragraph == 44 && it.offset == offsetPx } == true }
        pagesFromNovel()
        tap("去书架选书")
        ui.openCachedShelf()
        val shelfTag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
        tag("shelf_cached_list").performScrollToNode(hasTestTag(shelfTag))
        tag(shelfTag).performClick()
        tag("manga_detail_list").performScrollToNode(hasTestTag("detail_chapter:${SelfTestComic.CH1_ID}"))
        tag("detail_chapter:${SelfTestComic.CH1_ID}").assertTextContains(SelfTestComic.CH1_NAME, substring = true).performClick()
        val images = node(hasTestTag("manga_pages") or hasTestTag("manga_pager"))
        images.performScrollToIndex(1)
        ui.waitUntil(12000) { (persisted().active?.dest as? Dest.Manga)?.page == 2 }
        ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
        ui.tapReaderCenterAndShowControls()
        ui.openMangaReaderTools()
        tag("reader_pages").performClick()
        val saved = persisted()
        assertEquals(2, saved.pages.size)
        assertEquals(SelfTestComic.CH1_ID, (saved.active?.dest as Dest.Manga).startChapterId)
        node(hasText(SelfTestComic.TITLE) and hasClickAction()).assertIsSelected()
        node(hasText("当前阅读")).assertIsDisplayed()
        screen("two-pages")
        node(hasText(novel.title) and hasClickAction()).performClick()
        tag("novel_chapter_body").assert(hasAnyDescendant(hasText("测线第 45 站记录了高程与闭合差。")))
        ui.onNodeWithTag("manga_pages").assertDoesNotExist()
        ui.waitUntil(10000) { persisted().active?.scroll?.paragraph == 44 }
        assertEquals(offsetPx, persisted().active?.scroll?.offset)
        if (stage == "prepare") return
        ui.activityRule.scenario.recreate()
        tag("novel_chapter_body")
        pagesFromNovel()
        node(hasContentDescription("关闭阅读页 " + SelfTestComic.TITLE, substring = true)).performClick()
        assertEquals(listOf(novel.bookKey), persisted().pages.map { it.book.key })
        node(hasContentDescription("关闭阅读页 " + novel.title, substring = true)).performClick()
        ui.rootShelfAction("shelf_pages").performClick()
        node(hasText("从书架打开小说或漫画后，可在这里切换阅读页。")).assertIsDisplayed()
        tap("返回")
        tag("shelf_tools").assertIsDisplayed()
    }

    @Test fun equalTitlesPrivateEntryBackAndLockedSwitcher() {
        ui.openCachedNovel(novel.title)
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        tag("novel_chapter_body").performScrollToIndex(45)
        ui.waitUntil(10000) { persisted().active?.scroll?.paragraph == 44 }
        pagesFromNovel()
        tap("去书架选书")
        tag("shelf_tools").assertIsDisplayed()
        assertNull(persisted().active)
        twin.create()
        val manifest = File(ctx.filesDir, "runtime/books/${twin.bookKey}/_state.json")
        val state = JSONObject(manifest.readText())
        state.getJSONObject("book").put("author", "南岸复核组")
        manifest.writeText(state.toString())
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        val edition = hasText("南岸复核组", substring = true) and hasClickAction()
        tag("shelf_cached_list").performScrollToNode(edition)
        node(edition).performClick()
        val baseline = ctx.getSharedPreferences("reading_pages", 0).getString("pages", "")
        ui.novelTool(hasTestTag("private_reading_entry")).performClick()
        tag("novel_chapter_body")
        node(hasContentDescription("阅读设置")).performClick()
        ui.onNodeWithTag("reader_pages").assertDoesNotExist()
        assertEquals(baseline, ctx.getSharedPreferences("reading_pages", 0).getString("pages", ""))
        tap("关闭")
        tap("退出无痕")
        if (ui.onAllNodesWithTag("novel_detail_tools").fetchSemanticsNodes().isNotEmpty()) ui.closeNovelTools()
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        tag("novel_chapter_body")
        node(hasContentDescription("返回")).performClick()
        tag("book_detail_list")
        assertNull(persisted().active)
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        tag("novel_chapter_body")
        pagesFromNovel()
        assertEquals(listOf(novel.title, twin.title), persisted().pages.map { it.title })
        node(hasText("小说 · " + novel.bookKey)).assertIsNotSelected()
        node(hasText("小说 · " + twin.bookKey)).assertIsSelected()
        node(hasContentDescription("关闭阅读页 ${twin.title}，小说 · ${twin.bookKey}")).performClick()
        tag("novel_chapter_body")
        ui.waitUntil(10000) { persisted().active?.book?.key == novel.bookKey && persisted().active?.scroll?.paragraph == 44 }
        pagesFromNovel()
        ctx.getSharedPreferences("reader_interface_lock", 0).edit().putString("timing", "IMMEDIATE").commit()
        ui.activityRule.scenario.recreate()
        node(hasText("阅读应用已锁定")).assertIsDisplayed()
        ui.onNodeWithTag("reading_pages_list").assertDoesNotExist()
        ui.onNodeWithText(novel.title).assertDoesNotExist()
        ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
        ui.activityRule.scenario.onActivity {
            assertTrue(it.window.attributes.flags and WindowManager.LayoutParams.FLAG_SECURE != 0)
        }
        screen("locked")
    }
}
