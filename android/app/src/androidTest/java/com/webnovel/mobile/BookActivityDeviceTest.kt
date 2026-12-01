package com.webnovel.mobile

import android.content.ContentValues
import android.graphics.Bitmap
import android.net.Uri
import android.os.SystemClock
import android.provider.MediaStore
import android.util.Log
import androidx.activity.compose.setContent
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.io.OutputStream
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class BookActivityDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val instrument get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = instrument.targetContext
    private val engine by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private val root get() = OfflineStore.runtimeDir(ctx)
    private val title = "潮汐手册-" + UUID.randomUUID().toString().take(8)
    private val sentence = "西岸记录第一次涨潮。"
    private val created = mutableListOf<File>()
    private val restore = mutableListOf<() -> Unit>()

    @Before fun setup() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
        for (path in listOf("book_progress.json", "recent_widget_position.json", "manga/_library.json",
                "manga/_history.json", "manga/_bookmarks.json")) {
            val file = File(root, path)
            val bytes = file.takeIf { it.isFile }?.readBytes()
            restore += { if (bytes == null) file.delete() else file.writeBytes(bytes) }
        }
    }
    @After fun clean() {
        ui.activityRule.scenario.close()
        if (!::ep.isInitialized) return
        engine.close()
        created.forEach { it.deleteRecursively() }
        restore.forEach { it() }
    }

    private fun import(name: String, mime: String, write: (OutputStream) -> Unit): Dest {
        val uri = requireNotNull(ctx.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
        }))
        try {
            requireNotNull(ctx.contentResolver.openOutputStream(uri)).use(write)
            return runBlocking { importDocument(ctx, ep, uri) }
        } finally { ctx.contentResolver.delete(uri, null, null) }
    }
    private fun novel(): ActivityBook {
        val book = import("$title.txt", "text/plain") { out ->
            out.write(("第一章 渡口\n" + (1..30).joinToString("\n") { sentence } + "\n第二章 回港\n灯塔点亮。\n观测编号 $title").toByteArray())
        } as Dest.Detail
        created += File(root, "books/${book.key}")
        return ActivityBook("novel", book.key)
    }
    private fun comic(): ActivityBook {
        val book = import("$title.cbz", "application/zip") { out ->
            ZipOutputStream(out).use { zip ->
                zip.putNextEntry(ZipEntry("ComicInfo.xml"))
                zip.write("<ComicInfo><Title>${SelfTestComic.TITLE}</Title><Series>$title</Series></ComicInfo>".toByteArray())
                zip.closeEntry()
                for (i in 1..3) {
                    zip.putNextEntry(ZipEntry("潮汐图/$i.jpg")); zip.write(SelfTestComic.makeJpeg(i)); zip.closeEntry()
                }
            }
        } as Dest.MangaDetail
        created += File(root, "manga/downloads/${book.source}/${book.comicId}")
        return ActivityBook.manga(book.source, book.comicId)
    }
    private fun reply(path: String) = runBlocking { engine.httpText(ep.port, path).parsed() }
    private fun post(path: String, body: JSONObject) = runBlocking { engine.httpPost(ep.port, path, body.toString()).parsed() }
    private fun events(book: ActivityBook): List<JSONObject> {
        val obj = reply("/api/book-activity?kind=${book.kind}&key=${Uri.encode(book.key)}&source=${Uri.encode(book.source)}&limit=100&tz=UTC")
        val rows = obj.getJSONArray("events")
        return List(rows.length(), rows::getJSONObject)
    }
    private fun dates(book: ActivityBook, type: String) =
        events(book).filter { it.getString("type") == type }.map { it.getLong("at_ms") }
    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private val entry = hasTestTag("book_activity_entry")
    private val listing get() = wait(hasTestTag("book_activity_list"))
    private fun row(text: String) {
        val panel = listing
        ui.waitUntil(text, 20_000) { runCatching { panel.performScrollToNode(hasText(text, substring = true)) }.isSuccess }
    }
    private fun shot(name: String) {
        ui.waitForIdle()
        instrument.uiAutomation.waitForIdle(320, 3000)
        val image = instrument.uiAutomation.takeScreenshot()
        val path = File(ctx.getExternalFilesDir(null), "activity-118").apply { mkdirs() }
        try { File(path, "${ctx.resources.configuration.screenWidthDp}dp-$name.png").outputStream().use {
            check(image.compress(Bitmap.CompressFormat.PNG, 100, it))
        } } finally { image.recycle() }
    }

    @Test fun novelImportVisibleSessionRereadAnnotationAndReturn() {
        val work = novel()
        val ch = requireNotNull(EngineData.chapter(runBlocking { engine.httpText(ep.port, bookPath(work.key, "/chapter/1")).body }))
        val line = ch.paragraphs.indexOf(sentence)
        check(line >= 0)
        runBlocking { AnnotationApi(engine, ep.port, work.key).create(ch,
            NoteRange(NoteEdge(line, 0), NoteEdge(line, 2), "西岸"), AnnotationColor.Blue, "边读边记") }
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        val button = ui.novelInfoNode(entry)
        val before = button.getUnclippedBoundsInRoot().top
        button.performClick()
        row("写下划线或批注")
        row("加入书库")
        assertEquals(0, dates(work, "session").size)
        back()
        val restored = wait(entry).getUnclippedBoundsInRoot().top
        assertEquals("返回详情要保留滚动位置", before.value, restored.value, 2f)
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        wait(hasTestTag("novel_chapter_body"))
        ui.waitUntil(20_000) { dates(work, "session").size == 1 }
        val first = dates(work, "session").single()
        ui.activityRule.scenario.recreate()
        wait(hasTestTag("novel_chapter_body"))
        back()
        ui.novelInfoNode(hasText("从本地首章重读")).performClick()
        wait(hasTestTag("novel_chapter_body"))
        ui.waitUntil(20_000) { dates(work, "reread").size == 1 }
        back()
        ui.novelInfoNode(entry).performClick()
        row("从头重读")
        row("开始阅读")
        row("最近保存进度")
        assertEquals(listOf(first), dates(work, "session"))
        assertTrue(events(ActivityBook.manga("mangadex", work.key)).isEmpty())
        shot("小说活动")
    }

    @Test fun mangaDetailVisibleImageRereadAndWrongEdition() {
        val work = comic()
        val remote = SelfTestComic(source = "mangadex", comicId = work.key)
        remote.create()
        restore.add(0) { remote.cleanup() }
        val info = JSONObject(File(created.single(), "_info.json").readText())
        val ch = info.getJSONArray("chapters").getJSONObject(0)
        post(mangaPath(work.source, work.key, "/bookmarks"), JSONObject().put("chapter_id", ch.getString("id"))
            .put("label", "潮汐图").put("page", 2))
        val pages = File(created.single(), ch.getString("id")).listFiles().orEmpty().filter { it.extension == "jpg" }
        assertTrue(pages.isNotEmpty())
        val originals = pages.associateWith { it.readBytes() }
        originals.forEach { (file, bytes) -> file.writeBytes(bytes.copyOf(16)) }
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        val item = hasTestTag("manga_cached:${work.source}:${work.key}")
        wait(hasTestTag("shelf_cached_list")).performScrollToNode(item)
        wait(item).performClick()
        wait(entry).performScrollTo().performClick()
        row("添加书签")
        assertTrue(dates(work, "session").isEmpty())
        back()
        try {
            wait(hasTestTag("manga_read_primary")).performScrollTo().performClick()
            wait(hasText("第 1 页加载失败", substring = true))
            assertTrue(dates(work, "session").isEmpty())
        } finally { originals.forEach { (file, bytes) -> file.writeBytes(bytes) } }
        wait(hasText("重试这一页")).performClick()
        wait(hasContentDescription("第 1 页")).assertIsDisplayed()
        ui.waitUntil(20_000) { dates(work, "session").size == 1 }
        back()
        wait(hasText("从本地首话重读")).performScrollTo().performClick()
        wait(hasContentDescription("第 1 页")).assertIsDisplayed()
        ui.waitUntil(20_000) { dates(work, "reread").size == 1 }
        back()
        wait(entry).performScrollTo().performClick()
        row("从头重读")
        row("最近保存进度")
        shot("漫画活动")
        back()
        wait(entry)
        back()
        ui.openCachedShelf()
        val other = hasTestTag("manga_cached:mangadex:${work.key}")
        wait(hasTestTag("shelf_cached_list")).performScrollToNode(other)
        wait(other).performClick()
        wait(entry).performScrollTo().performClick()
        row("本版本暂无带日期的活动记录")
        ui.onNodeWithText("从头重读", substring = true).assertDoesNotExist()
        assertTrue(events(ActivityBook.manga("mangadex", work.key)).isEmpty())
        shot("同名同编号的另一版本")
    }

    @Test fun stoppedEngineRetainsOriginalInstantAndReplaysOnReconnect() {
        val work = novel()
        assertTrue(runBlocking { engine.stopEngine() })
        ui.activityRule.scenario.onActivity { host ->
            host.setContent { AppShell(engine, EngineState.Failed("磁盘模式", ""), "", onRetry = {}) }
        }
        val shelf = wait(hasTestTag("offline_shelf"))
        shelf.performScrollToNode(hasText(title))
        wait(hasText(title) and hasClickAction()).performClick()
        wait(entry).performScrollTo().performClick()
        row("本机引擎未连接")
        ui.onNodeWithText("本版本暂无带日期的活动记录。").assertDoesNotExist()
        back()
        val begin = System.currentTimeMillis()
        wait(hasTestTag("disk_resume")).performScrollTo().performClick()
        wait(hasTestTag("offline_novel_body"))
        val queue = BookSessionQueue.get(ctx)
        ui.waitUntil(12_000) { runBlocking { queue.count(work) } == 1 }
        val end = System.currentTimeMillis()
        back()
        wait(entry).performScrollTo().performClick()
        row("1 条阅读会话待同步")
        shot("离线待传")
        ui.activityRule.scenario.recreate()
        ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
        ui.waitUntil(25_000) { runBlocking { queue.count(work) } == 0 && dates(work, "session").size == 1 }
        assertTrue(dates(work, "session").single() in begin..end)
    }

    @Test fun diskMangaSessionsKeepTheirOwnTimesAndModes() {
        val work = comic()
        assertTrue(runBlocking { engine.stopEngine() })
        ui.activityRule.scenario.onActivity { host ->
            host.setContent { AppShell(engine, EngineState.Failed("磁盘模式", ""), "", onRetry = {}) }
        }
        wait(hasTestTag("offline_shelf")).performScrollToNode(hasText(SelfTestComic.TITLE))
        wait(hasText("作品详情") and hasAnyAncestor(hasAnyDescendant(hasText(SelfTestComic.TITLE))))
            .performScrollTo().assertIsDisplayed().performClick()
        wait(entry).performScrollTo().performClick()
        row("本机引擎未连接")
        back()
        val begin = System.currentTimeMillis()
        wait(hasTestTag("manga_read_primary")).performScrollTo().performClick()
        wait(hasTestTag("offline_manga_pages"))
        val queue = BookSessionQueue.get(ctx)
        ui.waitUntil(15_000) { runBlocking { queue.count(work) } == 1 }
        back()
        wait(hasText("从本地首话重读")).performScrollTo().performClick()
        wait(hasTestTag("offline_manga_pages"))
        ui.waitUntil(15_000) { runBlocking { queue.count(work) } == 2 }
        val end = System.currentTimeMillis()
        back()
        ui.activityRule.scenario.recreate()
        ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
        ui.waitUntil(25_000) { runBlocking { queue.count(work) } == 0 }
        val read = dates(work, "session").single()
        assertTrue(read in begin..end)
        assertTrue(dates(work, "reread").single() in read..end)
    }

    @Test fun refusedReplayKeepsOtherAccountsDeliverable() {
        val queue = BookSessionQueue.get(ctx)
        val a = ActivityBook.manga("komga", UUID.randomUUID().toString().replace("-", "") + "~101")
        val b = ActivityBook.manga("komga", UUID.randomUUID().toString().replace("-", "") + "~101")
        val old = System.currentTimeMillis() - 86_400_000
        val id = UUID.randomUUID().toString()
        post("/api/book-activity/sessions", JSONObject().put("session_id", id).put("kind", a.kind)
            .put("key", a.key).put("source", a.source).put("at_ms", old).put("mode", "read"))
        val other = UUID.randomUUID().toString()
        try {
            queue.enqueue(BookSession(a, id, old, "reread"))
            queue.enqueue(BookSession(b, other, old + 1000, "read"))
            ui.waitUntil(10_000) { runBlocking { queue.count(a) == 1 && (queue.count(b) == 1 || dates(b, "session").isNotEmpty()) } }
            runBlocking { runCatching { queue.flush(engine, ep.port) } }
            assertEquals(listOf(old), dates(a, "session"))
            assertTrue(dates(a, "reread").isEmpty())
            assertEquals(listOf(old + 1000), dates(b, "session"))
            assertEquals(1, runBlocking { queue.count(a) })
            assertEquals(0, runBlocking { queue.count(b) })
            for (alias in listOf(ActivityBook.manga("copymanga_web", id), ActivityBook.manga("jm", "JM2026"))) {
                val page = runBlocking { fetchBookActivity(engine, ep.port, alias, "Asia/Shanghai", "desc", null) }
                assertTrue(page.rows.isEmpty())
            }
        } finally {
            queue.writableDatabase.delete("pending", "id IN (?,?)", arrayOf(id, other))
        }
    }

    @Test fun longCatalogPagedDaysSortAndStorageFailureRetry() {
        val work = novel()
        val stateFile = File(created.single(), "_state.json")
        val state = JSONObject(stateFile.readText())
        val chapters = state.getJSONArray("chapters")
        for (i in 3..5000) chapters.put(JSONObject().put("name", "附表 $i").put("url", "local:survey-$i"))
        stateFile.writeText(state.toString())
        val oldest = 1728000000000L
        for (i in 0..81) post("/api/book-activity/sessions", JSONObject().put("session_id", UUID.randomUUID().toString())
            .put("kind", "novel").put("key", work.key).put("mode", if (i == 0) "reread" else "read")
            .put("at_ms", oldest + i * 1000))
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        val button = ui.novelInfoNode(entry)
        val store = File(root, "book_progress.json")
        val orig = store.takeIf { it.exists() }?.readBytes()
        try {
            store.writeText("{")
            button.performClick()
            row("503")
        } finally { if (orig == null) store.delete() else store.writeBytes(orig) }
        val start = SystemClock.elapsedRealtime()
        wait(hasText("重试")).performClick()
        row("加载更多")
        Log.i("BookActivity118", "5000 chapters · first 40 events and scroll: ${SystemClock.elapsedRealtime()-start} ms")
        repeat(2) {
            listing.performScrollToNode(hasText("加载更多"))
            wait(hasText("加载更多")).performClick()
            ui.waitUntil(10_000) { ui.onAllNodesWithText("正在读取活动…").fetchSemanticsNodes().isEmpty() }
        }
        row("从头重读")
        listing.performScrollToIndex(0)
        wait(hasText("最近在前", substring = true)).performClick()
        row("从头重读")
        val snapshot = runBlocking { fetchBookActivity(engine, ep.port, work, "Asia/Shanghai", "asc", null) }
        assertEquals(40, snapshot.rows.size)
        assertEquals("从头重读", snapshot.rows.first().label)
        val second = runBlocking { fetchBookActivity(engine, ep.port, work, "Asia/Shanghai", "asc", snapshot.next!!) }
        assertEquals(snapshot.rows.last().day, second.rows.first().day)
        assertEquals(80, (snapshot.rows + second.rows).distinctBy { it.id }.size)
        shot("同日分页")
    }
}
