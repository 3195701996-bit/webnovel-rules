package com.webnovel.mobile

import android.graphics.Bitmap
import android.os.SystemClock
import androidx.activity.compose.setContent
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID

class PrivateReadingDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val root get() = OfflineStore.runtimeDir(ctx)
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private val run = UUID.randomUUID().toString().take(8)
    private val book = SelfTestBook("private-$run", "航标手册 $run")
    private val comic by lazy { SelfTestComic(comicId = "m-$run", chapterCount = 5) }
    private val comicWork get() = ActivityBook.manga(comic.sourceKey, comic.comicIdValue)
    private val novelWork get() = ActivityBook("novel", book.bookKey)
    private val directory get() = File(root, "books/${book.bookKey}")
    private val widget get() = File(root, "recent_widget_position.json")
    private var originalWidget: String? = null
    private val entry = hasTestTag("private_reading_entry")

    @Before fun prepare() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        originalWidget = widget.takeIf(File::exists)?.readText()
        book.create()
        val chapters = JSONObject(File(directory, "_state.json").readText()).getJSONArray("chapters")
        for (i in 0 until chapters.length()) {
            val row = chapters.getJSONObject(i)
            val lines = (1..60).joinToString("\n") { n -> "第${i + 1}章的航标记录 · 观测点 $n" }
            File(directory, SelfTestBook.cacheKeyOf(row.getString("url")) + ".cache")
                .writeText(row.getString("name") + "\n\n" + lines)
        }
        comic.create()
    }

    @After fun clean() {
        ui.activityRule.scenario.close()
        if (!::ep.isInitialized) return
        gateway.close()
        book.cleanupFixtureOnly()
        comic.cleanupFixtureOnly()
        originalWidget?.let(widget::writeText) ?: widget.delete()
    }

    private fun get(path: String) = runBlocking { gateway.httpText(ep.port, path).parsed() }
    private fun post(path: String, body: JSONObject) = runBlocking { gateway.httpPost(ep.port, path, body.toString()).parsed() }
    private fun position(index: Int, pct: Int) {
        val c = get(bookPath(book.bookKey, "/chapter/$index"))
        post(book.progressUrl, JSONObject().put("idx", index).put("pct", pct).put("name", c.getString("name"))
            .put("chapter_url", c.getString("url")))
    }
    private fun mangaPosition(index: Int, page: Int) {
        val chapter = requireNotNull(EngineData.mangaDetail(get(comic.detailUrl).toString())).readingChapters[index - 1]
        val name = chapter.label
        post("/api/manga/history", JSONObject().put("source", comic.sourceKey).put("comic_id", comic.comicIdValue)
            .put("title", SelfTestComic.TITLE).put("chapter_id", chapter.id).put("chapter_label", name)
            .put("idx", index - 1).put("pos", "$name P$page"))
    }
    private fun progress() = get(book.progressUrl)
    private fun mangaRow() = get("/api/manga/history?source=${comic.sourceKey}&comic_id=${comic.comicIdValue}")
        .getJSONArray("history").getJSONObject(0)
    private fun readIds() = mangaRow().getJSONArray("read_chapter_ids").let { a -> (0 until a.length()).map(a::getString).toSet() }
    // The two feeds that populate HistoryScreen, including timestamps which determine its order.
    private fun history() = EngineData.novels(get("/api/books").toString()).filter { it.started }.map {
        listOf(it.key, it.readIdx, it.readPct, it.lastReadTs)
    } to get("/api/manga/history?view=timeline").getJSONArray("history").toString()

    private fun events(work: ActivityBook) =
        get("/api/book-activity?kind=${work.kind}&key=${work.key}&source=${work.source}&limit=100&tz=UTC").getJSONArray("events").toString()
    private fun stats(): Long {
        // Closing an ordinary reader posts its final interval asynchronously, including in the previous test.
        runBlocking { ReadingIntervals.get(ctx).flush(gateway, ep.port) }
        return get("/api/reading-stats?period=week&tz=UTC").getLong("total_ms")
    }
    private fun recap() = get(bookPath(book.bookKey, "/recap")).getJSONArray("entries").toString()
    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun click(s: String) = wait(hasText(s) and hasClickAction()).performClick()
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun freshShelf() = ui.activityRule.scenario.recreate()
    private fun shot(label: String) {
        val image = inst.uiAutomation.takeScreenshot()
        try {
            val dir = File(ctx.getExternalFilesDir(null), "private-reading-109").apply { mkdirs() }
            File(dir, "${ctx.resources.configuration.screenWidthDp}dp-$label.png").outputStream().use {
                check(image.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { image.recycle() }
    }
    private fun novelChapter(n: Int) {
        wait(hasTestTag("novel_reader_title") and hasText(listOf(SelfTestBook.CHAPTER1_NAME, SelfTestBook.CHAPTER2_NAME,
            SelfTestBook.CHAPTER3_NAME)[n - 1]))
        val lines = ui.onAllNodes(hasText("第${n}章的航标记录", substring = true))
        ui.waitUntil("读到第 ${n} 章的正文", 15_000) {
            lines.fetchSemanticsNodes().indices.any { lines[it].isDisplayed() }
        }
    }
    private fun openManga() {
        ui.openCachedShelf()
        val item = hasTestTag("manga_cached:${comic.sourceKey}:${comic.comicIdValue}")
        wait(hasTestTag("shelf_cached_list")).performScrollToNode(item)
        wait(item).performClick()
    }
    private fun controls() {
        if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) ui.tapReaderCenterAndShowControls()
    }
    private fun readSecondComicChapter() {
        controls()
        click("下一话")
        wait(hasContentDescription("第 1 页")).assertIsDisplayed()
        controls()
        wait(hasTestTag("reader_progress_label") and hasText("2 / 5", substring = true)).assertIsDisplayed()
    }

    @Test fun privateNovelLeavesProgressReadPassagesAndTimelineIntactAcrossRecreation() {
        position(1, 27)
        val initial = progress().toString()
        val timeline = history()
        val intervals = stats()
        val before = events(novelWork)
        val passages = recap()
        freshShelf()
        ui.openCachedNovel(book.title)
        ui.novelTool(entry).performClick()
        novelChapter(1)
        click("下一章")
        novelChapter(2)
        wait(hasTestTag("novel_chapter_body")).performTouchInput { swipeUp() }
        ui.activityRule.scenario.recreate()
        novelChapter(2)
        wait(hasText("退出无痕")).assertIsDisplayed()
        SystemClock.sleep(1800) // Cross both the recap dwell and progress debounce before checking.
        assertEquals(initial, progress().toString())
        assertEquals(timeline, history())
        assertEquals(passages, recap())
        assertEquals(before, events(novelWork))
        shot("小说")
        // An ordinary client may advance the same edition while the private reader is still open.
        position(3, 42)
        val newer = progress().toString()
        val newerTimeline = history()
        back()
        ui.closeNovelTools()
        assertEquals(newer, progress().toString())
        assertEquals(newerTimeline, history())
        assertEquals(intervals, stats())
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        novelChapter(3)
        ui.onNodeWithText("退出无痕").assertDoesNotExist()
        click("上一章")
        novelChapter(2)
        ui.waitUntil(15_000) { progress().optInt("idx") == 2 && recap() != passages && events(novelWork) != before }
    }

    @Test fun privateMangaPreservesSkippedChaptersOriginalPageAndHistoryOrder() {
        mangaPosition(5, 1)
        mangaPosition(1, 2)
        val original = mangaRow().toString()
        val timeline = history()
        val activity = events(comicWork)
        val intervals = stats()
        assertEquals(setOf(SelfTestComic.CH1_ID, "ch-5"), readIds())
        freshShelf()
        openManga()
        ui.openMangaDetailTools()
        wait(entry).performScrollTo().performClick()
        wait(hasContentDescription("第 2 页")).assertIsDisplayed()
        readSecondComicChapter()
        SystemClock.sleep(2200)
        shot("漫画")
        click("退出无痕")
        wait(hasTestTag("detail_pane_title") and hasText("更多操作"))
        assertEquals(original, mangaRow().toString())
        assertEquals(timeline, history())
        assertEquals(activity, events(comicWork))
        assertEquals(intervals, stats())
        pressDetailBack()
        wait(hasTestTag("manga_read_primary")).performScrollTo().performClick()
        wait(hasContentDescription("第 2 页")).assertIsDisplayed()
        ui.onNodeWithText("退出无痕").assertDoesNotExist()
        readSecondComicChapter()
        ui.waitUntil(12_000) { mangaRow().optString("chapter_id") == SelfTestComic.CH2_ID }
        assertEquals(setOf(SelfTestComic.CH1_ID, SelfTestComic.CH2_ID, "ch-5"), readIds())
    }

    @Test fun privateRequestClientRejectsAnAccidentalProgressWriteWhileOrdinaryClientWorks() {
        val c = get(book.chapter1Url)
        val payload = JSONObject().put("idx", 1).put("pct", 55).put("chapter_url", c.getString("url")).toString()
        val client = EngineGateway.requestClient(ctx, ep, privateReading = true)
        try {
            val refused = runBlocking { client.httpPost(ep.port, book.progressUrl, payload) }
            assertEquals(409, refused.code)
            assertEquals("private_reading", JSONObject(refused.body).getString("code"))
            assertEquals(0, book.progressEntryCount())
            position(1, 27)
            assertEquals(27, progress().getInt("pct"))
        } finally { client.close() }
    }

    @Test fun diskReadersDoNotQueuePrivateSessionsOrReplaceTheRecentWidget() {
        val timeline = history()
        val intervals = stats()
        val before = widget.takeIf(File::exists)?.readText()
        assertTrue(runBlocking { gateway.stopEngine() })
        ui.activityRule.scenario.onActivity { host ->
            host.setContent { AppShell(gateway, EngineState.Failed("磁盘模式", ""), "", onRetry = {}) }
        }
        val shelf = hasTestTag("offline_shelf")
        wait(shelf).performScrollToNode(hasText(book.title))
        wait(hasText(book.title) and hasClickAction()).performClick()
        wait(entry).performScrollTo().performClick()
        wait(hasTestTag("offline_novel_body")).performTouchInput { swipeUp() }
        SystemClock.sleep(1500)
        back()
        wait(entry)
        back()
        val detail = hasTestTag("disk_manga_detail:${comic.sourceKey}:${comic.comicIdValue}")
        wait(shelf).performScrollToNode(detail)
        wait(detail).performClick()
        wait(entry).performScrollTo().performClick()
        wait(hasTestTag("offline_manga_pages")).performTouchInput { swipeUp() }
        wait(hasContentDescription("0001.jpg")).assertIsDisplayed()
        SystemClock.sleep(1500)
        click("退出无痕")
        wait(entry)
        val queue = BookSessionQueue.get(ctx)
        for (work in listOf(novelWork, comicWork)) assertEquals(0, runBlocking { queue.count(work) })
        val store = NovelRecapStore(ctx, book.bookKey)
        assertEquals(0, store.count(store.edition()))
        assertEquals(before, widget.takeIf(File::exists)?.readText())
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        assertEquals(timeline, history())
        assertEquals(intervals, stats())
        assertEquals(0, book.progressEntryCount())
        assertEquals(0, get("/api/manga/history?source=${comic.sourceKey}&comic_id=${comic.comicIdValue}").getInt("total"))
    }
}
