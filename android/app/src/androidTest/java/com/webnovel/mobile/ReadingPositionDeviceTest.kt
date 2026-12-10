package com.webnovel.mobile

import android.graphics.Bitmap
import android.net.Uri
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
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class ReadingPositionDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val context get() = inst.targetContext
    private val root get() = OfflineStore.runtimeDir(context)
    private val gateway by lazy { EngineGateway(context) }
    private lateinit var ep: EngineEndpoint
    private val title = "港湾测绘-" + UUID.randomUUID().toString().take(8)
    private val restore = mutableListOf<() -> Unit>()

    @Before fun start() {
        check(context.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        for (name in listOf("book_progress.json", "manga/_history.json", "manga/_library.json", "manga/_favorites.json", "recent_widget_position.json")) {
            val file = File(root, name)
            val bytes = file.takeIf(File::exists)?.readBytes()
            restore += { if (bytes == null) file.delete() else file.writeBytes(bytes) }
        }
    }
    @After fun finish() {
        ui.activityRule.scenario.close()
        if (::ep.isInitialized) gateway.close()
        restore.asReversed().forEach { it() }
    }

    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun panel(m: SemanticsMatcher): SemanticsNodeInteraction {
        val list = wait(hasTestTag("position_list"))
        ui.waitUntil(m.description, 20_000) { runCatching { list.performScrollToNode(m) }.isSuccess }
        return ui.onNode(m and hasAnyAncestor(hasTestTag("position_list")))
    }
    private fun tag(s: String) = panel(hasTestTag(s))
    private fun button(s: String) = panel(hasText(s) and hasClickAction())
    private fun shot(name: String) {
        ui.waitForIdle()
        inst.uiAutomation.waitForIdle(350, 4000)
        val image = inst.uiAutomation.takeScreenshot()
        val dir = File(context.getExternalFilesDir(null), "reading-position-129").apply { mkdirs() }
        try {
            File(dir, "${context.resources.configuration.screenWidthDp}dp-$name.png").outputStream().use {
                check(image.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { image.recycle() }
    }
    private fun get(path: String) = runBlocking { gateway.httpText(ep.port, path).parsed() }
    private fun post(path: String, body: JSONObject) = runBlocking { gateway.httpPost(ep.port, path, body.toString()).parsed() }
    private fun folder(w: PositionWork) = if (w.kind == "novel") File(root, "books/${w.key}")
        else File(root, "manga/downloads/${w.source}/${w.key}")
    private fun upload(bytes: ByteArray, manga: Boolean, ext: String = if (manga) "cbz" else "txt"): PositionWork {
        val collection = if (manga) "manga" else "books"
        val file = File.createTempFile("position", ".$ext", context.cacheDir)
        try {
            file.writeBytes(bytes)
            val row = runBlocking { uploadDocument(context, ep, Uri.fromFile(file), "/api/$collection/import?filename=${Uri.encode(title)}.$ext") }
            return PositionWork(if (manga) "manga" else "novel", row.getString("key"), row.optString("source").takeIf { manga }.orEmpty()).also {
                restore += { folder(it).deleteRecursively() }
            }
        } finally { file.delete() }
    }
    private fun removeMedia(w: PositionWork) {
        val saved = File(context.cacheDir, "removed-${w.key}")
        assertTrue(folder(w).renameTo(saved))
        restore += { saved.deleteRecursively() }
    }
    private fun stored(w: PositionWork): JSONObject {
        val path = if (w.kind == "novel") "book_progress.json" else "manga/_history.json"
        val key = if (w.kind == "novel") w.key else "${w.source}:${w.key}"
        return JSONObject(File(root, path).readText()).getJSONObject(key)
    }
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun openTarget(w: PositionWork) {
        ui.activityRule.scenario.recreate()
        if (w.kind == "novel") {
            ui.openCachedNovel(title)
            ui.novelTool(hasTestTag("position_entry")).performClick()
        } else {
            ui.openCachedShelf()
            val item = hasTestTag("manga_cached:${w.source}:${w.key}")
            wait(hasTestTag("shelf_cached_list")).performScrollToNode(item)
            wait(item).performClick()
            ui.openMangaDetailTools()
            wait(hasTestTag("position_entry")).performScrollTo().performClick()
        }
    }
    private fun chooseOld(w: PositionWork) {
        tag("position_query").performTextReplacement(w.key)
        button("搜索").performClick()
        tag("position_record:" + w.key).performClick()
    }
    private fun manuscript(revised: Boolean): ByteArray = buildString {
        val names = mutableListOf("第一章 出发", "第二章 回港")
        if (revised) {
            names.add(0, "第零章 前言")
            names += (3..26).map { "第${it}章 潮表" }
        }
        for (name in names) {
            appendLine(name)
            for (n in 1..40) appendLine("$title · ${if (revised) "修订" else "初版"} · $name · 观测记录 $n")
        }
    }.toByteArray()

    @Test fun movedNovelReimportAndRevisedCatalogRequireFreshConfirmation() {
        val bytes = manuscript(false)
        val old = upload(bytes, false)
        val oldRows = get(bookPath(old.key)).getJSONArray("chapters")
        val oldRow = oldRows.getJSONObject(1)
        fun record(w: PositionWork, index: Int, row: JSONObject, pct: Int) {
            post(bookPath(w.key, "/progress"), JSONObject().put("idx", index).put("chapter_url", row.getString("url"))
                .put("name", row.getString("name")).put("pct", pct))
        }
        record(old, 2, oldRow, 50)
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        wait(hasText("初版 · 第二章 回港", substring = true)).assertIsDisplayed()
        back()
        wait(hasTestTag("novel_detail_read"))
        back()
        val originalPct = stored(old).getInt("pct")
        assertTrue(originalPct > 0)
        val initial = stored(old).toString()
        removeMedia(old)
        assertEquals(old, upload(bytes, false))
        assertEquals(initial, stored(old).toString())
        // Remove the reimported media, retaining only the real historical cursor.
        assertTrue(folder(old).deleteRecursively())
        val target = upload(manuscript(true), false)
        assertNotEquals(old, target)
        val catalog = get(bookPath(target.key)).getJSONArray("chapters")
        val fresh = catalog.getJSONObject(0)
        val wanted = catalog.getJSONObject(2)
        record(target, 1, fresh, 5)
        val initialTarget = stored(target).toString()
        openTarget(target)
        chooseOld(old)
        val wantedTag = "position_chapter:" + wanted.getString("url")
        tag(wantedTag).assertTextContains("建议章节", substring = true)
        button("下一页").performClick()
        panel(hasText("显示 21", substring = true))
        button("上一页").performClick()
        tag("position_query").performTextReplacement("回港")
        button("搜索").performClick()
        tag(wantedTag).performClick()
        tag("position_apply").assertIsNotEnabled()
        tag("position_previous").performClick()
        wait(hasText("重选目标章")).performClick()
        assertEquals(initialTarget, stored(target).toString())
        tag(wantedTag).performClick()
        tag("position_previous").performClick()
        record(target, 1, fresh, 9)
        tag("position_apply").performClick()
        tag("position_error").assertTextContains("变化", substring = true)
        assertEquals(9, stored(target).getInt("pct"))
        ui.onNodeWithTag("position_apply").assertDoesNotExist()
        button("重新读取").performClick()
        tag(wantedTag).performClick()
        tag("position_previous").performClick()
        shot("小说确认")
        tag("position_apply").performClick()
        tag("position_saved").assertTextContains(wanted.getString("name"), substring = true)
        assertEquals(initial, stored(old).toString())
        assertEquals(3, stored(target).getInt("idx"))
        assertEquals(originalPct, stored(target).getInt("pct"))
        wait(hasText("返回详情")).performClick()
        ui.closeNovelTools()
        ui.novelInfoNode(hasTestTag("novel_detail_read")).assertTextContains("第 3 章", substring = true).performClick()
        wait(hasText("修订 · 第二章 回港", substring = true)).assertIsDisplayed()
        shot("小说续读")
    }

    @Test fun reimportedEpubReorderingUsesStableChapterAndOpensItsOriginalText() {
        val source = SelfTestBook("position-epub-" + UUID.randomUUID().toString().take(8), title)
        source.create()
        restore += { source.cleanupFixtureOnly() }
        val sourceDir = File(root, "books/" + source.bookKey)
        val stateFile = File(sourceDir, "_state.json")
        val state = JSONObject(stateFile.readText())
        val rows = JSONArray()
        for (id in listOf("a", "b")) {
            val url = "urn:survey:$id"
            rows.put(JSONObject().put("name", "雨夜").put("url", url))
            File(sourceDir, OfflineStore.cacheKeyOf(url) + ".cache").writeText(
                (1..90).joinToString("\n") { "$id 号观测，原始记录第 $it 段，潮水漫过石阶。" })
        }
        state.put("chapters", rows).put("completed", JSONArray(listOf("urn:survey:a", "urn:survey:b")))
        stateFile.writeText(state.toString())
        val options = "clean=0&omit_promotions=0&vertical=0"
        fun exchange(path: String, body: ByteArray? = null): ByteArray {
            val connection = java.net.URL("http://127.0.0.1:${ep.port}$path").openConnection() as java.net.HttpURLConnection
            return try {
                connection.setRequestProperty("X-Mobile-Token", ep.token)
                connection.connectTimeout = 10000
                connection.readTimeout = 30000
                if (body != null) {
                    connection.requestMethod = "POST"
                    connection.doOutput = true
                    connection.setRequestProperty("Content-Type", EPUB_MIME)
                    connection.outputStream.use { it.write(body) }
                }
                assertEquals(200, connection.responseCode)
                connection.inputStream.use { it.readBytes() }
            } finally { connection.disconnect() }
        }
        val route = bookPath(source.bookKey, "/epub")
        val revision = get("$route/preview?$options").getString("revision")
        val original = exchange("$route?$options&revision=$revision")
        val old = upload(original, false, "epub")
        val oldChapter = get(bookPath(old.key)).getJSONArray("chapters").getJSONObject(1)
        post(bookPath(old.key, "/progress"), JSONObject().put("idx", 2).put("name", oldChapter.getString("name"))
            .put("chapter_url", oldChapter.getString("url")).put("pct", 38))
        val oldCursor = stored(old).toString()
        state.put("chapters", JSONArray().put(rows.getJSONObject(1)).put(rows.getJSONObject(0)))
        stateFile.writeText(state.toString())
        val proof = JSONObject(String(exchange("$route/update/preview?$options", original)))
        val updated = exchange("$route/update?$options&revision=${proof.getString("revision")}", original)
        for (directory in listOf(sourceDir, folder(old))) {
            val file = File(directory, "_state.json")
            val info = JSONObject(file.readText())
            info.getJSONObject("book").put("name", title + "-旧版-" + directory.name)
            file.writeText(info.toString())
        }
        val target = upload(updated, false, "epub")
        val wanted = get(bookPath(target.key)).getJSONArray("chapters").getJSONObject(0)
        openTarget(target)
        chooseOld(old)
        tag("position_chapter:" + wanted.getString("url")).assertTextContains("建议章节", substring = true).performClick()
        tag("position_previous").performClick()
        assertEquals(oldCursor, stored(old).toString())
        tag("position_apply").performClick()
        tag("position_saved")
        assertEquals(1, stored(target).getInt("idx"))
        assertEquals(38, stored(target).getInt("pct"))
        wait(hasText("返回详情")).performClick()
        ui.closeNovelTools()
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        ui.waitUntil("修订目录中所选原文可见", 15_000) {
            val visible = ui.onAllNodes(hasText("b 号观测", substring = true))
            visible.fetchSemanticsNodes().indices.any { visible[it].isDisplayed() }
        }
        assertEquals(oldCursor, stored(old).toString())
        shot("EPUB修订原文")
        ReadingPages(context).close(ActivityBook("novel", target.key))
    }

    @Test fun searchableOldHistorySurvivesFiveHundredBooksAndFailedRead() {
        val target = upload(manuscript(false), false)
        val progress = File(root, "book_progress.json")
        val rows = progress.takeIf(File::isFile)?.let { JSONObject(it.readText()) } ?: JSONObject()
        for (i in 1..505) rows.put("archive-$i", JSONObject().put("idx", 2).put("name", "旧章")
            .put("book_title", "勘测卷 $i").put("ts", 1600000000L + i))
        progress.writeText(rows.toString())
        openTarget(target)
        tag("position_query").performTextReplacement("勘测卷")
        button("搜索").performClick()
        panel(hasText("共 505 项", substring = true))
        button("下一页").performClick()
        panel(hasText("显示 21–40", substring = true))
        button("上一页").performClick()
        tag("position_query").performTextReplacement("archive-1")
        val original = progress.readBytes()
        try {
            progress.writeText("{")
            button("搜索").performClick()
            tag("position_error").assertTextContains("无法核对", substring = true)
        } finally { progress.writeBytes(original) }
        button("重新读取").performClick()
        // The first query also matches archive-10. Choose an unambiguous archived identity.
        tag("position_query").performTextReplacement("archive-505")
        button("搜索").performClick()
        tag("position_record:archive-505").performClick()
        panel(hasText("尚无阅读位置"))
        val local = get(bookPath(target.key)).getJSONArray("chapters").getJSONObject(1)
        tag("position_chapter:" + local.getString("url")).performClick()
        tag("position_previous").assertIsNotEnabled()
        tag("position_start").performClick()
        tag("position_apply").performClick()
        tag("position_saved")
        val saved = JSONObject(progress.readText())
        for (i in 1..505) assertEquals(rows.getJSONObject("archive-$i").toString(), saved.getJSONObject("archive-$i").toString())
        assertEquals(0, saved.getJSONObject(target.key).getInt("pct"))
    }

    @Test fun diskHistorySeparatesClaimedCursorFromBothStoredReadCollections() {
        val directory = File(context.cacheDir, UUID.randomUUID().toString()).apply { mkdirs() }
        restore += { directory.deleteRecursively() }
        val file = File(directory, "manga/_history.json").apply { parentFile!!.mkdirs() }
        val labels = mapOf("one" to "启航", "two" to "测深", "three" to "锚地")
        val catalog = OfflineStore.MangaFileCatalog(labels.keys.map { it to emptyList<File>() }, labels, emptyMap())
        val row = JSONObject().put("chapter_id", "two").put("pos", "测深 P2").put("position_claimed", true)
            .put("read_chapter_ids", JSONArray().put("one"))
            .put("read_chapters", JSONArray().put(JSONObject().put("label", "锚地")))
        fun read(): OfflineStore.MangaFileHistory {
            file.writeText(JSONObject().put("copymanga_web:book", row).toString())
            return OfflineStore.mangaFileHistory(directory, "copymanga", "book", catalog)
        }
        assertEquals(setOf("one", "three"), read().readIds)
        assertEquals(2, read().claimedPosition?.page)
        row.getJSONArray("read_chapter_ids").put("two")
        assertEquals(labels.keys, read().readIds)
        row.remove("position_claimed")
        row.put("read_chapter_ids", JSONArray().put("one"))
        assertEquals(labels.keys, read().readIds)
        assertNull(read().claimedPosition)
    }

    private fun atlas(revised: Boolean): ByteArray = ByteArrayOutputStream().apply {
        ZipOutputStream(this).use { zip ->
            val names = mutableListOf("01 水位", "02 航标", "03 锚地", "04 测站")
            if (revised) names.add(0, "00 前言")
            for ((i, name) in names.withIndex()) for (p in 1..(if (name == "00 前言") 1 else 3)) {
                zip.putNextEntry(ZipEntry("$name/$p.jpg"))
                zip.write(SelfTestComic.makeJpeg(i + p + if (revised) 7 else 1))
                zip.closeEntry()
            }
            zip.putNextEntry(ZipEntry("ComicInfo.xml"))
            zip.write("<ComicInfo><Title>$title</Title><Summary>${if (revised) "修订" else "旧版"}</Summary></ComicInfo>".toByteArray())
            zip.closeEntry()
        }
    }.toByteArray()

    @Test fun recognizedMangaCursorOpensOriginalPageWithoutInflatingOfflineUnreadBadge() {
        val oldBytes = atlas(false)
        val old = upload(oldBytes, true)
        fun digest(bytes: ByteArray) = java.security.MessageDigest.getInstance("SHA-256").digest(bytes)
            .joinToString("") { "%02x".format(it) }
        fun media(w: PositionWork) = folder(w).walk().filter { it.isFile && it.extension in setOf("jpg", "cbz") }
            .associate { file -> file.relativeTo(folder(w)).path to
                Triple(android.system.Os.stat(file.path).st_ino, file.lastModified(), digest(file.readBytes())) }
        val oldMedia = media(old)
        assertEquals(digest(oldBytes), oldMedia.getValue("original.cbz").third)
        val oldChapters = JSONObject(File(folder(old), "_info.json").readText()).getJSONArray("chapters")
        fun record(w: PositionWork, idx: Int, row: JSONObject, page: Int) {
            val name = row.getString("name")
            post("/api/manga/history", JSONObject().put("source", w.source).put("comic_id", w.key).put("title", title)
                .put("chapter_id", row.getString("id")).put("chapter_label", name).put("idx", idx).put("pos", "$name P$page"))
        }
        record(old, 1, oldChapters.getJSONObject(1), 2)
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        val oldCard = hasTestTag("manga_cached:${old.source}:${old.key}")
        wait(hasTestTag("shelf_cached_list")).performScrollToNode(oldCard)
        wait(oldCard).performClick()
        wait(hasTestTag("manga_read_primary")).performScrollTo().performClick()
        wait(hasContentDescription("第 2 页")).assertIsDisplayed()
        back()
        wait(hasTestTag("manga_read_primary"))
        back()
        val original = stored(old).toString()
        removeMedia(old)
        assertEquals(old, upload(oldBytes, true))
        assertEquals(original, stored(old).toString())
        assertTrue(folder(old).deleteRecursively())
        val revised = atlas(true)
        val target = upload(revised, true)
        val baseline = media(target)
        assertEquals(digest(revised), baseline.getValue("original.cbz").third)
        assertNotEquals(oldMedia.getValue("cover.jpg").third, baseline.getValue("cover.jpg").third)
        val rows = JSONObject(File(folder(target), "_info.json").readText()).getJSONArray("chapters")
        assertEquals(5, rows.length())
        val first = rows.getJSONObject(0)
        val wanted = rows.getJSONObject(2)
        // Two non-consecutive chapters really read. The recovered chapter is a third identity.
        record(target, 3, rows.getJSONObject(3), 1)
        record(target, 0, first, 1)
        val originalRead = listOf(first.getString("id"), rows.getJSONObject(3).getString("id")).toSet()
        post("/api/manga/favorites", JSONObject().put("source", target.source).put("comic_id", target.key).put("title", title))
        openTarget(target)
        chooseOld(old)
        tag("position_chapter:" + first.getString("id")).performClick()
        tag("position_previous").assertIsNotEnabled()
        tag("position_start").assertIsEnabled()
        wait(hasText("重选目标章")).performClick()
        tag("position_chapter:" + wanted.getString("id")).performClick()
        tag("position_previous").performClick()
        tag("position_apply").performClick()
        tag("position_saved")
        val claimed = stored(target)
        assertTrue(claimed.getBoolean("position_claimed"))
        assertTrue(claimed.getString("pos").endsWith(" P2"))
        assertEquals(original, stored(old).toString())
        val diskCatalog = OfflineStore.mangaFileCatalog(root, target.source, target.key)
        assertEquals(originalRead, OfflineStore.mangaFileReadIds(root, target.source, target.key, diskCatalog))
        wait(hasText("返回详情")).performClick()
        val heading = hasTestTag("detail_pane_title")
        wait(heading and hasText("更多操作")).assertIsDisplayed()
        wait(hasContentDescription("返回")).performClick()
        wait(heading and hasText("漫画详情")).assertIsDisplayed()
        wait(hasContentDescription("返回")).performClick()
        ui.openCachedShelf()
        ui.onNodeWithText("收藏").performClick()
        val badge = hasText(title) and hasText("未读 3")
        val grid = SemanticsMatcher.keyIsDefined(androidx.compose.ui.semantics.SemanticsProperties.VerticalScrollAxisRange) and
            hasAnyDescendant(hasTestTag("favorite_filter_unread"))
        wait(grid).performScrollToNode(badge)
        wait(badge).assertIsDisplayed()
        shot("断网收藏未读徽章")
        assertTrue(runBlocking { gateway.stopEngine() })
        ui.activityRule.scenario.onActivity { host ->
            host.setContent { AppShell(gateway, EngineState.Failed("磁盘模式", ""), "", onRetry = {}) }
        }
        val shelf = wait(hasTestTag("offline_shelf"))
        val detail = hasTestTag("disk_manga_detail:${target.source}:${target.key}")
        shelf.performScrollToNode(detail)
        wait(detail).performScrollTo().performClick()
        wait(hasTestTag("disk_manga_unread")).assertTextEquals("本地未读 3 话")
        shot("未打开认领章节的离线未读数")
        wait(hasTestTag("manga_read_primary")).assertTextContains("第 2 页", substring = true).performScrollTo().performClick()
        wait(hasTestTag("offline_manga_pages"))
        ui.waitUntil(15_000) {
            val cursor = WidgetDiskReading.latest(root)
            cursor?.key == "${target.source}:${target.key}" && cursor.record.optString("chapter_id") == wanted.getString("id") &&
                cursor.record.optString("pos").endsWith(" P2")
        }
        val secondPage = diskCatalog.chapters.single { it.first == wanted.getString("id") }.second[1]
        assertEquals(digest(SelfTestComic.makeJpeg(11)), digest(secondPage.readBytes()))
        assertEquals(baseline, media(target))
        wait(hasContentDescription(secondPage.name)).assertIsDisplayed()
        shot("离线续读原页")
        ui.activityRule.scenario.recreate()
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        // Reopen through the normal downloaded detail as well. Only a real reader visit consumes the claim.
        ui.activityRule.scenario.onActivity { host -> host.setContent { AppShell(gateway, EngineState.Ready(ep), "", onRetry = {}) } }
        // The app restores the disk reader we just left on screen, even after the engine is ready.
        wait(hasTestTag("offline_manga_pages"))
        wait(hasContentDescription(secondPage.name)).assertIsDisplayed()
        wait(hasContentDescription("返回")).performClick()
        val shelfTab = hasTestTag("nav_shelf")
        ui.waitUntil(15_000) { ui.onAllNodes(shelfTab or hasTestTag("disk_manga_unread")).fetchSemanticsNodes().isNotEmpty() }
        if (ui.onAllNodes(shelfTab).fetchSemanticsNodes().isEmpty()) wait(hasContentDescription("返回")).performClick()
        ui.openCachedShelf()
        val card = hasTestTag("manga_cached:${target.source}:${target.key}")
        wait(hasTestTag("shelf_cached_list")).performScrollToNode(card)
        wait(card).performClick()
        wait(hasTestTag("manga_read_primary")).performScrollTo().performClick()
        wait(hasContentDescription("第 2 页")).assertIsDisplayed()
        ui.waitUntil(15_000) { !stored(target).optBoolean("position_claimed") }
        assertEquals(originalRead + wanted.getString("id"), OfflineStore.mangaFileReadIds(root, target.source, target.key, diskCatalog))
        assertEquals(baseline, media(target))
        shot("本机引擎续读原页")
    }
}
