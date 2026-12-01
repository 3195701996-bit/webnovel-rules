package com.webnovel.mobile

import android.content.ContentValues
import android.os.SystemClock
import android.provider.MediaStore
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.unit.Density
import coil.ImageLoader
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class ReadingTimelineDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val book = SelfTestBook("timeline-" + UUID.randomUUID(), "岸线调查手册")
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var loader: ImageLoader
    private lateinit var root: File
    private lateinit var bookDir: File
    private lateinit var urls: List<String>
    private var comic = ""
    private var chapterIds = emptyList<String>()
    private var offline = false
    private val restores = mutableListOf<() -> Unit>()
    private val tag = "timeline_track"
    private fun line(ch: Int, n: Int) = "🌊测点${ch}号 · 第${n}行，潮高与盐度均以现场记录为准。"

    @Before fun setup() {
        val app = ui.activity.applicationContext
        check(app.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        root = OfflineStore.runtimeDir(app)
        gateway = EngineGateway(app)
        ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        loader = engineImageLoader(app, ep)
        for (path in listOf("novel_bookmarks.json", "recent_widget_position.json", "manga/_bookmarks.json",
                "manga/_history.json", "manga/_library.json")) {
            val file = File(root, path)
            val original = file.takeIf { it.isFile }?.readBytes()
            restores += { if (original == null) file.delete() else file.writeBytes(original) }
        }
        book.create()
        bookDir = File(root, "books/${book.bookKey}")
    }

    @After fun cleanup() {
        ui.activityRule.scenario.close()
        if (!::loader.isInitialized) return
        releaseEngineImageLoader(loader)
        if (!offline) runBlocking { gateway.stopEngine() }
        gateway.close()
        book.cleanupFixtureOnly()
        if (comic.isNotBlank()) File(root, "manga/downloads/local_cbz/$comic").deleteRecursively()
        restores.forEach { it() }
    }

    private fun get(path: String) = runBlocking { gateway.httpText(ep.port, path).parsed() }
    private fun post(path: String, json: JSONObject) = runBlocking { gateway.httpPost(ep.port, path, json.toString()).parsed() }

    private fun novel() {
        val stateFile = File(bookDir, "_state.json")
        val state = JSONObject(stateFile.readText())
        val rows = state.getJSONArray("chapters")
        urls = List(2) { rows.getJSONObject(it).getString("url") }
        state.put("completed", JSONArray(urls))
        stateFile.writeText(state.toString())
        for (i in 0..1) {
            val title = rows.getJSONObject(i).getString("name")
            // The disk reader collapses repeated headings; the engine retains the second copy.
            val heading = if (i == 1) "$title\n\n$title\n" else "$title\n\n"
            File(bookDir, SelfTestBook.cacheKeyOf(urls[i]) + ".cache").writeText(
                heading + (1..35).joinToString("\n") { line(i + 1, it) })
        }
        val path = bookPath(book.bookKey, "/bookmarks")
        fun mark(ch: Int, n: Int, note: String) {
            val c = get(bookPath(book.bookKey, "/chapter/$ch"))
            val paragraph = if (ch == 2) n else n - 1
            val anchor = JSONObject().put("url", urls[ch - 1]).put("revision", c.getString("revision"))
                .put("paragraph", paragraph).put("start", 1).put("quote", "测点")
            post(path, JSONObject().put("anchor", anchor))
            val marks = get(path).getJSONArray("items")
            val id = (0 until marks.length()).map(marks::getJSONObject)
                .single { it.getString("url") == urls[ch - 1] && it.getInt("paragraph") == paragraph }.getString("id")
            post("$path/$id", JSONObject().put("note", note))
        }
        mark(1, 12, "潮高甲点")
        mark(1, 13, "潮高乙点")
        mark(2, 18, "盐度复核")
    }

    private fun manga() {
        val app = ui.activity.applicationContext
        val uri = requireNotNull(app.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, "timeline-${UUID.randomUUID()}.cbz")
            put(MediaStore.MediaColumns.MIME_TYPE, "application/zip")
        }))
        try {
            ZipOutputStream(requireNotNull(app.contentResolver.openOutputStream(uri))).use { zip ->
                fun add(name: String, bytes: ByteArray) {
                    zip.putNextEntry(ZipEntry(name)); zip.write(bytes); zip.closeEntry()
                }
                for (n in 0..22) add((if (n < 20) "A" else "B") + "/${100 + n}.jpg", SelfTestComic.makeJpeg(n))
                add("ComicInfo.xml", """<ComicInfo><Title>船闸图谱</Title><Pages><Page Image="21" Bookmark="复核断面图"/></Pages></ComicInfo>""".toByteArray())
            }
            comic = (runBlocking { importDocument(app, ep, uri) } as Dest.MangaDetail).comicId
        } finally { app.contentResolver.delete(uri, null, null) }
        val info = JSONObject(File(root, "manga/downloads/local_cbz/$comic/_info.json").readText())
        chapterIds = List(2) { info.getJSONArray("chapters").getJSONObject(it).getString("id") }
        val path = mangaPath("local_cbz", comic, "/bookmarks")
        for ((page, name) in listOf(12 to "左岸水尺", 13 to "右岸水尺")) {
            val id = post(path, JSONObject().put("chapter_id", chapterIds[0]).put("label", "A").put("page", page)).getString("id")
            post("$path/$id", JSONObject().put("note", name))
        }
    }

    private fun mount(disk: Boolean, novel: Boolean) {
        offline = disk
        if (disk) assertTrue(runBlocking { gateway.stopEngine() })
        ui.setContent {
            val density = LocalDensity.current
            CompositionLocalProvider(LocalDensity provides Density(density.density, 2f)) {
                MaterialTheme {
                    when {
                        novel && disk -> OfflineNovelReaderScreen(book.bookKey, 1, {})
                        novel -> NovelReaderScreen(gateway, ep, book.bookKey, 1, 0, {})
                        disk -> OfflineMangaReaderScreen("local_cbz", comic, loader, onBack = {})
                        else -> MangaReaderScreen(gateway, ep, "local_cbz", comic, 0, 1, loader, {},
                            localCatalog = true)
                    }
                }
            }
        }
    }

    private fun has(m: SemanticsMatcher) = ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty()
    private fun waitFor(m: SemanticsMatcher) = ui.waitUntil(25_000) { has(m) }
    private fun waitDisplayed(text: String) = ui.waitUntil(25_000) { ui.onNodeWithText(text).isDisplayed() }
    private fun open() {
        if (comic.isNotBlank() && !offline && !has(hasTestTag("open_reading_timeline"))) {
            val page = hasTestTag("manga_pages") or hasTestTag("manga_pager")
            waitFor(page)
            ui.onNode(page).performTouchInput { click(center) }
        }
        waitFor(hasTestTag("open_reading_timeline"))
        ui.onNodeWithTag("open_reading_timeline").performClick()
        waitFor(hasTestTag("timeline_panel"))
        val panel = ui.onNodeWithTag("timeline_panel")
        ui.waitUntil(15_000) { !has(hasText("读取章节和书签…")) }
        try {
            panel.performScrollToNode(hasTestTag(tag))
        } catch (e: AssertionError) {
            throw AssertionError(panel.printToString(), e)
        }
        ui.onNodeWithTag(tag).performScrollTo()
    }

    private fun holdMark(name: String, fraction: Float = 1f) {
        ui.onNodeWithTag(tag).performTouchInput {
            down(Offset(1f, centerY))
            moveTo(Offset((width - 2f) * fraction + 1f, centerY))
        }
        ui.onNodeWithTag("timeline_preview").assertTextEquals(name)
    }
    private fun selectFromGroup(name: String) {
        val panel = ui.onNodeWithTag("timeline_panel")
        val group = hasText("个相邻位置", substring = true) and hasText("展开", substring = true)
        panel.performScrollToNode(group)
        ui.onAllNodes(group)[0].performClick()
        val mark = hasText(name) and hasClickAction()
        panel.performScrollToNode(mark)
        ui.onNode(mark).performClick()
    }
    private fun cursor(novel: Boolean): String {
        if (offline) return WidgetDiskReading.latest(root)?.record.toString()
        val (file, key) = if (novel) "book_progress.json" to book.bookKey else "manga/_history.json" to "local_cbz:$comic"
        return File(root, file).takeIf { it.isFile }?.let { JSONObject(it.readText()).optJSONObject(key) }.toString()
    }

    private fun exerciseNovel(disk: Boolean) {
        novel()
        mount(disk, true)
        waitFor(hasText(line(1, 1)))
        open()
        ui.waitUntil(25_000) { cursor(true).contains("chapter-1") }
        val before = cursor(true)
        // The full catalog includes one unavailable chapter. The disk catalog ends at chapter two.
        val markFraction = if (disk) 1f else .5f
        if (!disk) {
            holdMark("章首 · 第三章 转 · 正文不可用")
            ui.onNodeWithTag(tag).performTouchInput { up() }
            waitFor(hasText("本章没有可定位的本地正文", substring = true))
            assertEquals(before, cursor(true))
        }
        holdMark("盐度复核", markFraction)
        assertEquals(before, cursor(true))
        ui.onNodeWithTag(tag).performTouchInput { cancel() }
        assertEquals(before, cursor(true))
        holdMark("盐度复核", markFraction)
        ui.onNodeWithTag(tag).performTouchInput { up() }
        waitDisplayed(line(2, 18))
        open()
        selectFromGroup("潮高乙点")
        waitDisplayed(line(1, 13))
        open()
        ui.onNodeWithTag(tag).performTouchInput {
            down(Offset(1f, centerY))
            up()
        }
        waitDisplayed(line(1, 1))
        open()
        // Edit the target while the preview is open. The stored offsets no longer identify this edition.
        File(bookDir, SelfTestBook.cacheKeyOf(urls[1]) + ".cache").appendText("\n新增的实测记录。")
        holdMark("盐度复核", markFraction)
        ui.onNodeWithTag(tag).performTouchInput { up() }
        waitFor(hasText("书签原文或版本已变化", substring = true))
        assertTrue(cursor(true).contains("chapter-1"))
    }
    @Test fun engineNovelChecksRealBookmarksDuringPreviewAndOnRelease() = exerciseNovel(false)
    @Test fun stoppedEngineNovelChecksSameBookmarksAndEdition() = exerciseNovel(true)

    @OptIn(ExperimentalTestApi::class)
    private fun exerciseManga(disk: Boolean) {
        manga()
        mount(disk, false)
        ui.waitUntil(25_000) { mangaAt(0, 1) }
        // The engine saves on entry and again after 1.2 s at rest. Drain both before
        // measuring drag writes, including timestamps, to distinguish them from preview.
        var before = cursor(false)
        if (!disk) {
            var unchangedSince = SystemClock.elapsedRealtime()
            ui.waitUntil(10_000) {
                val row = cursor(false)
                if (row != before) {
                    before = row
                    unchangedSince = SystemClock.elapsedRealtime()
                }
                SystemClock.elapsedRealtime() - unchangedSince >= 1500
            }
        }
        open()
        holdMark("复核断面图")
        // Keep the pointer down through the ordinary trailing-save window.
        SystemClock.sleep(1500)
        ui.waitForIdle()
        assertEquals(before, cursor(false))
        ui.onNodeWithTag(tag).performTouchInput { up() }
        assertMangaPage(1, 2)
        open()
        selectFromGroup("右岸水尺")
        assertMangaPage(0, 13)
        // Each dense mark remains a distinct keyboard stop. Arrows preview, Enter confirms.
        open()
        val track = ui.onNodeWithTag(tag)
        track.performSemanticsAction(SemanticsActions.RequestFocus)
        track.performKeyInput { pressKey(Key.DirectionLeft) }
        ui.onNodeWithTag("timeline_preview").assertTextEquals("左岸水尺")
        assertTrue(mangaAt(0, 13))
        track.performKeyInput { pressKey(Key.Enter) }
        assertMangaPage(0, 12)

        // A vanished disk file or a bookmark beyond the engine manifest must preserve the cursor.
        if (!disk) {
            post(mangaPath("local_cbz", comic, "/bookmarks"), JSONObject()
                .put("chapter_id", chapterIds[1]).put("label", "B").put("page", 99))
        }
        open()
        if (disk) {
            val catalog = OfflineStore.mangaFileCatalog(root, "local_cbz", comic)
            catalog.chapters.single { it.first == chapterIds[1] }.second[1].writeText("invalid")
        }
        holdMark(if (disk) "复核断面图" else "第 99 页书签")
        track.performTouchInput { up() }
        waitFor(hasText("已保留当前位置", substring = true))
        assertTrue(mangaAt(0, 12))
    }
    private fun assertMangaPage(index: Int, page: Int) {
        ui.waitUntil(25_000) { !has(hasTestTag("timeline_panel")) }
        val description = if (offline) {
            val catalog = OfflineStore.mangaFileCatalog(root, "local_cbz", comic)
            catalog.chapters.single { it.first == chapterIds[index] }.second[page - 1].name
        } else "第 $page 页"
        ui.waitUntil(25_000) { mangaAt(index, page) && ui.onNodeWithContentDescription(description).isDisplayed() }
    }

    private fun mangaAt(index: Int, page: Int): Boolean {
        val current = cursor(false)
        if (current == "null") return false
        val row = JSONObject(current)
        return row.optString("chapter_id") == chapterIds[index] && row.optString("pos").endsWith(" P$page")
    }
    @Test fun engineCbzCombinesFileAndPersonalMarks() = exerciseManga(false)
    @Test fun diskCbzUsesFileAndPersonalMarksWithEngineStopped() = exerciseManga(true)
}
