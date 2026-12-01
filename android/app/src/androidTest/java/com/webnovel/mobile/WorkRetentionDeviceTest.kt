package com.webnovel.mobile

import android.content.ContentValues
import android.graphics.Bitmap
import android.provider.MediaStore
import android.system.Os
import androidx.activity.compose.setContent
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import java.util.UUID

class WorkRetentionDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val instrument get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = instrument.targetContext
    private val engine by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private val root get() = OfflineStore.runtimeDir(ctx)
    private val id = UUID.randomUUID().toString().take(8)
    private val title = "航线记录-$id"
    private val cleanup = mutableListOf<() -> Unit>()

    @Before fun start() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
        for (name in listOf("book_progress.json", "recent_widget_position.json", "manga/_library.json", "manga/_history.json")) {
            val file = File(root, name)
            val before = file.takeIf(File::isFile)?.readBytes()
            cleanup += { if (before == null) file.delete() else file.writeBytes(before) }
        }
    }
    @After fun finish() {
        ui.activityRule.scenario.close()
        if (::ep.isInitialized) engine.close()
        cleanup.asReversed().forEach { it() }
    }

    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 20_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun inPanel(m: SemanticsMatcher): SemanticsNodeInteraction {
        val list = wait(hasTestTag("retention_list"))
        ui.waitUntil(m.description, 15_000) { runCatching { list.performScrollToNode(m) }.isSuccess }
        return ui.onNode(m and hasAnyAncestor(hasTestTag("retention_list")))
    }
    private fun button(text: String) = inPanel(hasText(text) and hasClickAction())
    private fun tag(text: String) = inPanel(hasTestTag(text))
    private fun chapter(id: String) = tag("retention_chapter:$id")
    private fun putRule(keep: String) {
        tag("retention_enable").assertIsOff().performClick()
        tag("retention_keep").performTextReplacement(keep)
        button("保存规则").performClick()
        inPanel(hasText("已保存本书规则"))
    }
    private fun shot(name: String) {
        ui.waitForIdle()
        val img = instrument.uiAutomation.takeScreenshot()
        try {
            val folder = File(ctx.getExternalFilesDir(null), "retention-116").apply { mkdirs() }
            File(folder, "${ctx.resources.configuration.screenWidthDp}dp-$name.png").outputStream().use {
                check(img.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { img.recycle() }
    }
    private fun post(path: String, data: JSONObject) =
        runBlocking { engine.httpPost(ep.port, path, data.toString()).parsed() }
    private fun diskShelf() {
        assertTrue(runBlocking { engine.stopEngine() })
        ui.activityRule.scenario.onActivity { host ->
            host.setContent { AppShell(engine, EngineState.Failed("磁盘模式", ""), "", onRetry = {}) }
        }
        wait(hasTestTag("offline_shelf"))
    }

    private val bookKey = "retention_$id"
    private val source = "rule-$id"
    private lateinit var base: String
    private fun serveNovel() {
        val server = java.net.ServerSocket(0, 8, java.net.InetAddress.getByName("127.0.0.1"))
        base = "http://127.0.0.1:${server.localPort}"
        val worker = kotlin.concurrent.thread(name = "retention-test-source") {
            try {
                while (!server.isClosed) server.accept().use { socket ->
                    val input = socket.getInputStream().bufferedReader()
                    val path = input.readLine().substringAfter(' ').substringBefore(' ')
                    while (!input.readLine().isNullOrEmpty()) { /* finish reading HTTP headers */ }
                    val n = path.substringAfterLast('/').toIntOrNull()
                    val html = if (n in 1..6) "<article>${text(requireNotNull(n))}</article>" else
                        (1..6).joinToString("", "<h1>$title</h1><ul>", "</ul>") { "<li><a href='/books/shore/$it'>航段 $it</a></li>" }
                    val bytes = html.toByteArray()
                    socket.getOutputStream().apply {
                        write("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: ${bytes.size}\r\nConnection: close\r\n\r\n".toByteArray())
                        write(bytes)
                        flush()
                    }
                }
            } catch (e: java.io.IOException) { if (!server.isClosed) throw e }
        }
        cleanup += { server.close(); worker.join(2000) }
    }
    private fun url(n: Int) = "$base/books/shore/$n"
    private fun text(n: Int) = "第${n}座灯塔的航线。"
    private fun novel(recognized: Boolean): List<File> {
        serveNovel()
        val folder = File(root, "books/$bookKey")
        check(folder.mkdirs())
        cleanup += { folder.deleteRecursively() }
        val uid = if (recognized) source else "unknown-$id"
        if (recognized) {
            val rule = File(root, "sources/$uid.json")
            check(!rule.exists())
            cleanup += { rule.delete() }
            rule.writeText(JSONObject().put("uid", uid).put("enabled", true).put("valid", true)
                .put("bookSourceName", title).put("bookSourceUrl", base)
                .put("ruleBookInfo", JSONObject().put("name", "h1@text"))
                .put("ruleToc", JSONObject().put("chapterList", "li").put("chapterName", "a@text").put("chapterUrl", "a@href"))
                .put("ruleContent", JSONObject().put("content", "article@text")).toString())
            val rules = EngineData.bookSources(runBlocking { engine.httpText(ep.port, "/api/sources").body })
            assertTrue(rules.any { it.uid == uid && it.enabled })
        }
        // A reachable URL alone must never qualify an unidentified edition for disposal.
        assertTrue(java.net.URL("$base/books/shore").readText().contains("<h1>$title</h1>"))
        assertTrue(java.net.URL(url(2)).readText().contains(text(2)))
        File(folder, "_state.json").writeText(JSONObject().put("book", JSONObject().put("name", title)
            .put("source_uid", uid).put("book_url", "$base/books/shore"))
            .put("chapters", JSONArray((1..6).map { JSONObject().put("name", "航段 $it").put("url", url(it)) }))
            .put("completed", JSONArray((1..6).map(::url))).toString())
        val files = (1..6).map { n -> File(folder, SelfTestBook.cacheKeyOf(url(n)) + ".cache").apply { writeText(text(n)) } }
        for (n in listOf(1,2,3,5,6)) {
            val raw = runBlocking { engine.httpText(ep.port, bookPath(bookKey, "/chapter/$n")).parsed() }
            post(bookPath(bookKey, "/recap/passages"), JSONObject().put("chapter_url", url(n)).put("revision", raw.getString("revision"))
                .put("passages", JSONArray().put(JSONObject().put("paragraph", 0).put("start", 0).put("end", text(n).length))))
            post(bookPath(bookKey, "/progress"), JSONObject().put("idx", n).put("pct", 100).put("name", "航段 $n").put("chapter_url", url(n)))
        }
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        ui.novelTool(hasTestTag("retention_entry")).performClick()
        return files
    }

    @Test fun novelConflictPreservesPicksAndOfflineShelfRereadsOriginalChapter() {
        val files = novel(true)
        val original = files.map(File::readBytes)
        tag("retention_protection").assertTextContains("排除", substring = true)
        ui.onNodeWithTag("retention_summary").assertDoesNotExist()
        putRule("2")
        tag("retention_summary").assertTextContains("保留 3 章 · 可回收 3 章", substring = true)
        val api = WorkRetention(engine, ep.port, bookKey)
        val preview = runBlocking { api.preview() }
        assertEquals((1..3).map(::url), preview.chapters.map { it.id })
        assertEquals(files.take(3).sumOf(File::length), preview.bytes)
        button("全选").performClick()
        button("取消全选").performClick()
        tag("retention_review").assertIsNotEnabled()
        chapter(url(1)).performClick()
        chapter(url(3)).performClick()
        shot("预览已选章节")
        tag("retention_review").performClick()
        tag("retention_confirm").assertTextContains("确认回收 2 章")
        shot("按章核对")
        wait(hasText("返回选择")).performClick()
        assertTrue(files.all(File::exists))
        // Lose the catalog between review and confirmation. Both apply and follow-up
        // preview fail; restoring it enables a read-only retry, never an automatic delete.
        tag("retention_review").performClick()
        val state = File(root, "books/$bookKey/_state.json")
        val moved = File(state.parentFile, "test-state.json")
        assertTrue(state.renameTo(moved))
        try {
            tag("retention_confirm").performClick()
            inPanel(hasText("无法更新预览", substring = true))
            tag("retention_review").assertIsNotEnabled()
            chapter(url(3)).assertIsOn().assertIsNotEnabled()
        } finally { assertTrue(moved.renameTo(state)) }
        button("刷新预览").performClick()
        chapter(url(1)).assertIsOn()
        chapter(url(3)).assertIsOn()
        assertTrue(files.all(File::exists))
        tag("retention_review").performClick()
        assertEquals(setOf(url(1)), runBlocking { api.apply(preview, listOf(url(1))).removed })
        tag("retention_confirm").performClick()
        tag("retention_notice").assertTextContains("变化", substring = true)
        chapter(url(2)).assertIsOff()
        chapter(url(3)).assertIsOn()
        tag("retention_review").performClick()
        tag("retention_confirm").assertTextContains("确认回收 1 章").performClick()
        inPanel(hasText("实际释放", substring = true))
        assertFalse(files[0].exists())
        assertFalse(files[2].exists())
        for (n in listOf(2,4,5,6)) assertArrayEquals(original[n-1], files[n-1].readBytes())
        shot("小说回收结果")
        wait(hasText("返回详情")).performClick()
        diskShelf()
        wait(hasTestTag("offline_shelf")).performScrollToNode(hasText(title))
        wait(hasText(title) and hasClickAction()).performClick()
        wait(hasTestTag("book_detail_list")).performScrollToNode(hasTestTag("disk_chapter_2"))
        wait(hasTestTag("disk_chapter_2")).performClick()
        wait(hasText(text(2))).assertIsDisplayed()
        shot("离线小说原文")
    }

    @Test fun reachableLegacySourceIsProtectedEvenAfterOptIn() {
        val files = novel(false)
        val before = files.map(File::readBytes)
        putRule("0")
        inPanel(hasText("缺少可重新下载的书源", substring = true))
        ui.onNodeWithTag("retention_summary").assertDoesNotExist()
        ui.onNodeWithTag("retention_review").assertDoesNotExist()
        tag("retention_enable").assertIsOn()
        shot("缺少原书源")
        wait(hasText("返回详情")).performClick()
        ui.novelTool(hasTestTag("retention_entry")).performClick()
        tag("retention_enable").assertIsOn().performClick()
        button("保存规则").performClick()
        inPanel(hasText("排除", substring = true))
        files.forEachIndexed { index, f -> assertArrayEquals(before[index], f.readBytes()) }
    }

    private fun importOriginal(extension: String, bytes: ByteArray): Dest {
        val uri = requireNotNull(ctx.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, "$title.$extension")
            put(MediaStore.MediaColumns.MIME_TYPE, if (extension == "txt") "text/plain" else "application/zip")
        }))
        try {
            requireNotNull(ctx.contentResolver.openOutputStream(uri)).use { it.write(bytes) }
            return runBlocking { importDocument(ctx, ep, uri) }
        } finally { ctx.contentResolver.delete(uri, null, null) }
    }

    @Test fun importedOriginalsAreProtectedAtBothRealDetailEntries() {
        val txt = "第一章 入港\n记录 $id。".toByteArray()
        val cbz = ByteArrayOutputStream().apply {
            ZipOutputStream(this).use {
                it.putNextEntry(ZipEntry("图册/$id.jpg"))
                it.write(SelfTestComic.makeJpeg(3))
                it.closeEntry()
            }
        }.toByteArray()
        val novel = importOriginal("txt", txt) as Dest.Detail
        val book = File(root, "books/${novel.key}")
        cleanup += { book.deleteRecursively() }
        val manga = importOriginal("cbz", cbz) as Dest.MangaDetail
        val comic = File(root, "manga/downloads/${manga.source}/${manga.comicId}")
        cleanup += { comic.deleteRecursively() }
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        val novelCard = hasText(title) and hasText("1/1 章", substring = true)
        wait(hasTestTag("shelf_cached_list")).performScrollToNode(novelCard)
        wait(novelCard).performClick()
        ui.novelTool(hasTestTag("retention_entry")).performClick()
        putRule("0")
        tag("retention_protection").assertTextContains("本地导入", substring = true)
        ui.onNodeWithTag("retention_summary").assertDoesNotExist()
        ui.onNodeWithTag("retention_review").assertDoesNotExist()
        wait(hasText("返回详情")).performClick()
        ui.closeNovelTools()
        pressDetailBack()
        ui.openCachedShelf()
        val item = hasTestTag("manga_cached:${manga.source}:${manga.comicId}")
        wait(hasTestTag("shelf_cached_list")).performScrollToNode(item)
        wait(item).performClick()
        ui.openMangaDetailTools()
        wait(hasTestTag("retention_entry")).performScrollTo().performClick()
        putRule("0")
        tag("retention_protection").assertTextContains("本地导入", substring = true)
        ui.onNodeWithTag("retention_summary").assertDoesNotExist()
        ui.onNodeWithTag("retention_review").assertDoesNotExist()
        assertArrayEquals(txt, File(book, "original.txt").readBytes())
        assertArrayEquals(cbz, File(comic, "original.cbz").readBytes())
    }

    @Test fun partialMangaRemovalRetainsOnlySurvivingChoicesAndDiskImage() {
        val comic = SelfTestComic(comicId = "retention-$id", chapterCount = 6)
        comic.create()
        cleanup += { comic.cleanup() }
        val key = comic.comicIdValue
        val folder = File(root, "manga/downloads/mangadex/$key")
        val pages = (1..6).map { File(folder, "ch-$it/0000.jpg") }
        val before = pages.map(File::readBytes)
        for (n in listOf(1,2,3,5,6)) post("/api/manga/history", JSONObject().put("source", "mangadex")
            .put("comic_id", key).put("title", SelfTestComic.TITLE).put("idx", n-1)
            .put("chapter_id", "ch-$n").put("chapter_label", "第 $n 话").put("pos", "第 $n 话 P1"))
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        val item = hasTestTag("manga_cached:mangadex:$key")
        wait(hasTestTag("shelf_cached_list")).performScrollToNode(item)
        wait(item).performClick()
        ui.openMangaDetailTools()
        wait(hasTestTag("retention_entry")).performScrollTo().performClick()
        putRule("2")
        val p = runBlocking { WorkRetention(engine, ep.port, key, "mangadex").preview() }
        assertEquals(listOf("ch-1","ch-2","ch-3"), p.chapters.map { it.id })
        assertEquals(pages[0].parentFile!!.listFiles()!!.sumOf(File::length), p.chapters.first().bytes)
        chapter("ch-1").performClick()
        chapter("ch-2").performClick()
        tag("retention_review").performClick()
        val locked = pages[1].parentFile!!
        Os.chmod(locked.path, 365) // 0555: app can preview the page but cannot unlink it.
        try {
            tag("retention_confirm").performClick()
            inPanel(hasText("部分", substring = true))
            assertFalse(pages[0].exists())
            assertTrue(pages[1].exists())
            chapter("ch-2").assertIsOn()
            chapter("ch-3").assertIsOff()
            shot("漫画部分失败保留选择")
        } finally { Os.chmod(locked.path, 493) } // 0755
        tag("retention_review").performClick()
        tag("retention_confirm").performClick()
        inPanel(hasText("实际释放", substring = true))
        assertFalse(pages[1].exists())
        for (n in 3..6) assertArrayEquals(before[n-1], pages[n-1].readBytes())
        wait(hasText("返回详情")).performClick()
        diskShelf()
        val card = hasText(SelfTestComic.TITLE) and hasClickAction()
        wait(hasTestTag("offline_shelf")).performScrollToNode(card)
        wait(card).performScrollTo().performClick()
        wait(hasContentDescription("0000.jpg")).assertIsDisplayed()
        shot("离线漫画页图")
    }
}
