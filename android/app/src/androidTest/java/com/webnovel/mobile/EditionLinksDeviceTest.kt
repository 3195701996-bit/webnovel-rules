package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import android.net.ConnectivityManager
import android.net.Uri
import android.os.Build
import android.os.Process
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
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
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlin.math.abs

/** Local HTTP engine and production navigation. The cold phases run in separate instrumentations. */
@OptIn(ExperimentalTestApi::class)
class EditionLinksDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext.applicationContext
    private lateinit var engine: EngineGateway
    private lateinit var endpoint: EngineEndpoint
    private lateinit var prefs: ReaderPrefs
    private val title = "港口工程复核图册"
    private val label = "监理校订本"
    private val args get() = InstrumentationRegistry.getArguments()
    private val issueRun = UUID.randomUUID().toString()
    private val proof get() = File(ctx.cacheDir, "edition-138-cold.json")
    private val colors = listOf(listOf(0x297477, 0xb95436, 0x70629b), listOf(0x9c416a, 0x386cb0, 0x819038))

    @Before fun connect() {
        assertEquals("Use a disposable API 35 emulator", "1", Shell.run("getprop ro.kernel.qemu").trim())
        assertEquals(35, Build.VERSION.SDK_INT)
        val network = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        assertNull("Run offline to exercise local reading paths", network.activeNetwork)
        engine = EngineGateway(ctx)
        endpoint = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        prefs = ReaderPrefs.load(ctx)
        ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = true, wideSpreads = false))
    }

    @After fun close() {
        if (::prefs.isInitialized) ReaderPrefs.save(ctx, prefs)
        if (::engine.isInitialized) engine.close()
    }

    private fun get(path: String) = runBlocking { engine.httpText(endpoint.port, path).parsed() }

    private fun upload(file: File, collection: String, filename: String): String {
        try {
            val json = runBlocking {
                uploadDocument(ctx, endpoint, Uri.fromFile(file), "/api/$collection/import?filename=${Uri.encode(filename)}")
            }
            assertTrue(json.toString(), json.getBoolean("created"))
            val digest = MessageDigest.getInstance("SHA-256").digest(file.readBytes()).joinToString("") { "%02x".format(it) }
            val key = json.getString("key")
            assertEquals(if (collection == "manga") digest else "local_$digest", key)
            return key
        } finally { file.delete() }
    }

    private fun importAtlas(copy: Int, name: String = title, plates: List<Int> = colors[copy]): String {
        val file = File.createTempFile("field-atlas", ".cbz", ctx.cacheDir)
        ZipOutputStream(file.outputStream()).use { zip ->
            plates.forEachIndexed { index, color ->
                zip.putNextEntry(ZipEntry("断面记录/${index + 1}.png"))
                val image = Bitmap.createBitmap(240, 360, Bitmap.Config.ARGB_8888)
                val canvas = Canvas(image)
                canvas.drawColor(0xff000000.toInt() or color)
                canvas.drawText("Dock survey ${copy + 1} / Plate ${index + 1}", 12f, 32f,
                    Paint(Paint.ANTI_ALIAS_FLAG).apply { this.color = android.graphics.Color.WHITE; textSize = 16f })
                check(image.compress(Bitmap.CompressFormat.PNG, 100, zip))
                image.recycle()
                zip.closeEntry()
            }
            zip.putNextEntry(ZipEntry("ComicInfo.xml"))
            zip.write("<ComicInfo><Title>$name</Title><Writer>港务勘察组</Writer><Summary>$issueRun</Summary></ComicInfo>".toByteArray())
            zip.closeEntry()
        }
        return upload(file, "manga", "$name.cbz")
    }

    private fun group(key: String, bookTitle: String = title): JSONObject {
        val query = if (key.startsWith("local_")) "kind=novel" else "kind=manga&source=local_cbz&local=1"
        return get("/api/edition-links?$query&key=$key&title=${Uri.encode(bookTitle)}")
    }

    private fun checkMembers(key: String, vararg others: String, bookTitle: String = title): List<JSONObject> {
        val list = group(key, bookTitle).getJSONArray("editions")
        val rows = List(list.length()) { list.getJSONObject(it) }
        assertEquals(setOf(key, *others), rows.map { it.getString("key") }.toSet())
        assertEquals(1 + others.size, rows.size)
        assertEquals(key, rows.single { it.getBoolean("current") }.getString("key"))
        if (!key.startsWith("local_")) rows.forEach {
            assertEquals("local_cbz", it.getString("source"))
            assertTrue(it.getBoolean("local"))
        }
        return rows
    }

    private fun node(match: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(match.description, 30_000) {
            ui.onAllNodes(match, useUnmergedTree = true).fetchSemanticsNodes().size == 1
        }
        return ui.onNode(match, useUnmergedTree = true)
    }

    private fun tag(name: String) = hasTestTag(name)
    private fun click(match: SemanticsMatcher) = node(match and isEnabled()).performClick()
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun onList(list: String, match: SemanticsMatcher) {
        val container = node(tag(list))
        ui.waitUntil("Find ${match.description} in $list", 25_000) {
            runCatching { container.performScrollToNode(match) }.isSuccess
        }
        node(match).performScrollTo().assertIsDisplayed()
    }

    private fun cached(card: SemanticsMatcher) {
        ui.openCachedShelf()
        onList("shelf_cached_list", card)
        click(card)
    }

    private fun comic(key: String) = cached(tag("manga_cached:local_cbz:$key"))
    private fun detailAction(list: String, target: SemanticsMatcher) {
        onList(list, target)
        click(target)
    }

    private fun editions(list: String = "manga_detail_list") {
        if (list == "manga_detail_list") {
            ui.openMangaDetailTools()
            detailAction(list, tag("edition_entry"))
        } else ui.novelTool(tag("edition_entry")).performClick()
    }
    private fun identity(key: String) = tag(if (key.startsWith("local_")) "edition_identity:novel::$key"
        else "edition_identity:manga:local_cbz:$key")

    private fun row(key: String) = tag("edition_row") and hasAnyDescendant(identity(key))

    private fun rowAction(key: String, action: String): SemanticsMatcher {
        node(tag("edition_members")).performScrollToNode(row(key))
        val match = tag("edition_$action") and hasAnyAncestor(row(key))
        node(match).performScrollTo()
        return match
    }

    private fun link(other: String, query: String) {
        android.util.Log.i("EditionLinks138", "Open candidate search for $other")
        click(tag("edition_link"))
        node(tag("edition_query")).performTextReplacement(query)
        val choice = tag("edition_candidate") and hasAnyDescendant(identity(other))
        click(choice)
        click(tag("edition_confirm_link"))
        onList("edition_members", row(other))
    }

    private fun setLabel(key: String, name: String) {
        click(rowAction(key, "label"))
        node(hasSetTextAction() and hasAnyAncestor(isDialog())).performTextReplacement(name)
        click(hasText("保存") and hasAnyAncestor(isDialog()))
        node(rowAction(key, "label") and isEnabled())
        if (name.isNotEmpty()) node(hasText(name) and hasAnyAncestor(row(key)))
    }

    private fun toggle(key: String, action: String, selected: Boolean) {
        val control = rowAction(key, action)
        node(control and if (selected) isNotSelected() else isSelected())
        click(control)
        node(control and isEnabled() and if (selected) isSelected() else isNotSelected())
    }

    /** Assert on the decoded artwork. A matching title, URI or page number alone is ambiguous. */
    private fun artwork(surface: String, expected: Int) {
        val image = node(tag(surface))
        ui.waitUntil("$surface must display RGB %06x".format(expected), 25_000) {
            val pixels = image.captureToImage().toPixelMap()
            val rgb = pixels[pixels.width / 2, pixels.height / 2].toArgb()
            listOf(0, 8, 16).all { shift -> abs(((rgb shr shift) and 255) - ((expected shr shift) and 255)) <= 6 }
        }
    }

    private fun cover(copy: Int) {
        onList("manga_detail_list", tag("open_full_cover"))
        artwork("open_full_cover", colors[copy].first())
        if (args.getString("editionEvidence") == "true") {
            val folder = File(ctx.getExternalFilesDir(null), "edition-138")
            check(folder.mkdirs() || folder.isDirectory)
            val bitmap = node(tag("open_full_cover")).captureToImage().asAndroidBitmap()
            File(folder, "cover-${copy + 1}.png").outputStream().use {
                check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        }
    }

    private fun history(key: String, page: Int) {
        val rows = get("/api/manga/history?source=local_cbz&comic_id=$key").getJSONArray("history")
        assertEquals(1, rows.length())
        val row = rows.getJSONObject(0)
        assertEquals(key, row.getString("comic_id"))
        assertTrue(row.toString(), row.getString("pos").endsWith(" P$page"))
    }

    private fun read(key: String, copy: Int, from: Int, to: Int = from) {
        cover(copy)
        detailAction("manga_detail_list", tag("manga_read_primary"))
        artwork("manga_pager", colors[copy][from - 1])
        for (page in from + 1..to) {
            node(tag("manga_pager")).performTouchInput { click(Offset(width * .85f, height * .55f)) }
            artwork("manga_pager", colors[copy][page - 1])
        }
        ui.tapReaderCenterAndShowControls()
        node(tag("reader_progress_label")).assertTextContains("$to/3页", substring = true)
        android.util.Log.i("EditionLinks138", "Verified cover and rendered page $to/3 for local_cbz:$key")
        click(hasContentDescription("返回"))
        node(tag("manga_detail_list"))
        history(key, to)
    }

    private fun seed(): Pair<String, String> {
        val a = importAtlas(0)
        val b = importAtlas(1)
        assertNotEquals(a, b)
        for (key in listOf(a, b)) {
            assertEquals("0", group(key).getString("revision"))
            checkMembers(key)
        }
        ui.activityRule.scenario.recreate()
        comic(b)
        read(b, 1, 1, 3)
        back()
        comic(a)
        read(a, 0, 1, 2)
        editions()
        link(b, title)
        for (key in listOf(a, b)) {
            onList("edition_members", row(key))
            node(identity(key)).assertTextContains("#${key.take(8)}", substring = true)
            ui.onAllNodesWithText(key, substring = true, useUnmergedTree = true).assertCountEquals(0)
        }
        toggle(b, "own", true)
        setLabel(b, label)
        toggle(b, "prefer", true)
        linked(a, b)
        return a to b
    }

    private fun linked(a: String, b: String) {
        val rows = checkMembers(a, b).associateBy { it.getString("key") }
        val first = rows.getValue(a)
        val second = rows.getValue(b)
        assertFalse(first.getBoolean("owned"))
        assertFalse(first.getBoolean("preferred"))
        assertEquals("", first.getString("label"))
        assertTrue(second.getBoolean("owned"))
        assertTrue(second.getBoolean("preferred"))
        assertEquals(label, second.getString("label"))
        node(hasText("当前版本", substring = true) and hasAnyAncestor(row(a)))
        node(rowAction(b, "own") and isSelected())
        node(rowAction(b, "prefer") and isSelected())
        node(hasText(label) and hasAnyAncestor(row(b)))
        history(a, 2)
        history(b, 3)
    }

    private fun switchAndUnlink(a: String, b: String) {
        linked(a, b)
        // Switch in both directions. The second explicit target is the non-preferred edition.
        click(rowAction(b, "open"))
        read(b, 1, 3)
        editions()
        click(rowAction(a, "open"))
        read(a, 0, 2)
        editions()
        toggle(b, "prefer", false)
        assertTrue(checkMembers(a, b).none { it.getBoolean("preferred") })
        toggle(b, "own", false)
        setLabel(b, "")
        assertTrue(checkMembers(a, b).all { it.getString("label").isEmpty() && !it.getBoolean("owned") })
        // Keep ownership after unlink while allowing the other attributes to be cleared.
        toggle(b, "own", true)
        click(rowAction(b, "unlink"))
        ui.onNode(hasText("解除关联") and hasAnyAncestor(isDialog()) and hasClickAction()).performClick()
        ui.waitUntil("Anchor should reload after unlinking the other member", 15_000) {
            ui.onAllNodesWithTag("edition_unlink").fetchSemanticsNodes().isEmpty() &&
                ui.onAllNodes(row(a), useUnmergedTree = true).fetchSemanticsNodes().size == 1
        }
        unlinked(a, b)
    }

    private fun unlinked(a: String, b: String) {
        assertEquals("0", group(a).getString("revision"))
        assertFalse(checkMembers(a).single().getBoolean("owned"))
        val detached = checkMembers(b).single()
        assertTrue(detached.getBoolean("owned"))
        assertFalse(detached.getBoolean("preferred"))
        assertEquals("", detached.getString("label"))
        history(a, 2)
        history(b, 3)
    }

    private fun checkpoint(a: String, b: String, state: String) {
        proof.writeText(JSONObject().put("a", a).put("b", b).put("state", state)
            .put("pid", Process.myPid()).put("engine", endpoint.instanceId).toString())
    }

    /** For a real cold reopen, force-stop between invocations with editionPhase=seed, linked, unlinked. */
    @Test fun ownedIssuesChooseTheSelectedLocalEditionAndKeepOriginalBookmarks() {
        val names = listOf("岸线第1期", "岸线第2期", "岸线第4期", "岸线合订2–4")
        val keys = names.mapIndexed { i, name -> importAtlas(i % 2, name, if (i == 3) colors[1] else colors[0]) }
        fun work(i: Int) = JSONObject().put("kind","manga").put("source","local_cbz").put("local",true)
            .put("title",names[i]).put("key",keys[i])
        fun post(path: String, body: JSONObject): JSONObject = runBlocking {
            engine.httpPost(endpoint.port, path, body.toString()).parsed()
        }
        val api = "/api/edition-links"
        fun revision(i: Int) = group(keys[i], names[i]).getString("revision")
        fun save(i: Int, path: String, data: JSONObject) = post(path, data.put("work",work(i)).put("revision",revision(i)))
        val chapters = keys.map { get("/api/manga/local_cbz/$it?catalog=local").getJSONArray("chapters").getJSONObject(0).getString("id") }
        for (i in keys.indices) {
            if (i > 0) save(i, api, JSONObject().put("action","link").put("other",work(0)).put("other_revision",revision(0)))
            save(i, api, JSONObject().put("action","own").put("owned",true))
        }
        save(0,"$api/issues",JSONObject().put("action","catalog").put("numbers","1–6"))
        for ((i, numbers) in listOf(listOf(1), listOf(2), listOf(4), listOf(2,3,4)).withIndex()) {
            for ((offset,n) in numbers.withIndex()) save(i,"$api/issues",JSONObject().put("action","map")
                .put("issue",n).put("chapter_id",chapters[i]).put("page",offset + 1)
                .put("evidence",if (i == 3 && n == 3) "pending" else "reader"))
        }
        fun marks(i: Int) = "/api/manga/local_cbz/" + keys[i] + "/bookmarks"
        val bookmarkIds = listOf(1,3).associateWith { i ->
            post(marks(i),JSONObject().put("chapter_id",chapters[i]).put("label","断面记录").put("page",3)).getString("id")
        }
        ui.activityRule.scenario.recreate()
        // Cold launch can legitimately restore the last comic. Leave that session through
        // its own controls before choosing this run's newly imported shelf card.
        fun visible(match: SemanticsMatcher) = ui.onAllNodes(match).fetchSemanticsNodes().isNotEmpty()
        fun screen() = when {
            visible(hasText("书架")) -> "shelf"
            visible(tag("manga_pager")) || visible(tag("manga_pages")) -> "reader"
            visible(tag("manga_detail_list")) -> "detail"
            visible(tag("edition_members")) -> "editions"
            visible(hasText("收录期号")) -> "issues"
            else -> ""
        }
        ui.waitUntil(30_000) { screen().isNotEmpty() }
        while (screen() != "shelf") {
            val before = screen()
            if (before == "reader") {
                if (!visible(tag("reader_progress_label"))) ui.tapReaderCenterAndShowControls()
                click(hasContentDescription("返回"))
            } else back()
            ui.waitUntil(15_000) { screen().let { it.isNotEmpty() && it != before } }
        }
        comic(keys[3])
        editions()
        onList("edition_members", hasText("收录期号")); click(hasText("收录期号"))
        fun show(n: Int) {
            val field = node(hasSetTextAction())
            field.performScrollTo().performTextReplacement(n.toString())
            ui.activityRule.scenario.onActivity { activity ->
                val im = activity.getSystemService(android.content.Context.INPUT_METHOD_SERVICE) as android.view.inputmethod.InputMethodManager
                im.hideSoftInputFromWindow(activity.window.decorView.windowToken, 0)
            }
        }
        fun press(text: String) {
            ui.onNodeWithText(text).performScrollTo().performClick()
        }
        node(hasText("缺期：5、6")).assertExists()
        node(hasText("待核对：3")).assertExists()
        show(3)
        press("编辑当前副本收录")
        press("读者已核对")
        press("保存收录")
        node(hasText("待核对：无")).assertExists()
        for ((n,i) in listOf(2 to 1, 2 to 3, 3 to 3)) {
            show(n)
            if (n == 2) assertTrue(keys.slice(listOf(1,3)).all { ui.onAllNodes(tag("issue_copy:$it")).fetchSemanticsNodes().size == 1 })
            val copy = tag("issue_copy:" + keys[i])
            node(copy).performScrollTo(); click(copy)
            val pg = if (n == 3) 2 else 1
            artwork("manga_pager", colors[if (i == 3) 1 else 0][pg - 1])
            if (args.getString("issueEvidence") == "1") {
                val bmp = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
                try { File(ctx.cacheDir, "issue-$n-copy-$i.png").outputStream().use { check(bmp.compress(Bitmap.CompressFormat.PNG, 100, it)) } }
                finally { bmp.recycle() }
            }
            ui.tapReaderCenterAndShowControls()
            click(hasContentDescription("返回"))
            history(keys[i], pg)
            val marksNow = get(marks(i)).getJSONArray("items")
            assertEquals(1, marksNow.length())
            assertEquals(bookmarkIds[i], marksNow.getJSONObject(0).getString("id"))
            assertEquals(3, marksNow.getJSONObject(0).getInt("page"))
        }
    }

    @Test fun sameTitleAtlasesKeepTheirPagesAndOpenTheSelectedCover() {
        val phase = args.getString("editionPhase", "full")
        android.util.Log.i("EditionLinks138", "phase=$phase pid=${Process.myPid()} engine=${endpoint.instanceId}")
        if (phase == "seed" || phase == "full") {
            val (a, b) = seed()
            if (phase == "seed") checkpoint(a, b, "linked") else switchAndUnlink(a, b)
            return
        }
        require(phase == "linked" || phase == "unlinked")
        val saved = JSONObject(proof.readText())
        assertEquals(phase, saved.getString("state"))
        assertNotEquals(saved.getInt("pid"), Process.myPid())
        assertNotEquals(saved.getString("engine"), endpoint.instanceId)
        val a = saved.getString("a")
        val b = saved.getString("b")
        comic(a)
        if (phase == "linked") {
            editions()
            switchAndUnlink(a, b)
            checkpoint(a, b, "unlinked")
        } else {
            unlinked(a, b)
            read(a, 0, 2)
            back()
            comic(b)
            read(b, 1, 3)
            check(proof.delete())
        }
    }

    @Test fun linkedLocalNovelsOpenTheirOwnCachedChapter() {
        val volumes = listOf("港池勘察值班记录", "港池勘察校订记录").map { "$it-${issueRun.take(8)}" }
        val paragraphs = listOf("测量主管完成了东段水深校核。", "监理工程师签发了西段沉降复测记录。")
        val keys = volumes.mapIndexed { index, name ->
            val file = File.createTempFile("survey-ledger", ".txt", ctx.cacheDir)
            file.writeText("CHAPTER I\r\n${paragraphs[index]}\r\nChapter I discussed yesterday.\r\n" +
                "chapter ii.\r\n工程组开始下一班复测。\r\n$issueRun\r\n")
            val key = upload(file, "books", "$name.txt")
            val chapters = get(bookPath(key)).getJSONArray("chapters")
            assertEquals(listOf("CHAPTER I", "chapter ii."),
                List(chapters.length()) { chapters.getJSONObject(it).getString("name") })
            assertTrue(get(bookPath(key, "/chapter/1")).getString("content").contains("Chapter I discussed yesterday."))
            key
        }
        ui.activityRule.scenario.recreate()
        cached(hasText(volumes[0]))
        editions("book_detail_list")
        link(keys[1], volumes[1])
        toggle(keys[1], "prefer", true)
        val rows = checkMembers(keys[0], keys[1], bookTitle = volumes[0])
        assertEquals(keys[1], rows.single { it.getBoolean("preferred") }.getString("key"))
        for (i in listOf(1, 0)) {
            click(rowAction(keys[i], "open"))
            node(tag("book_detail_list"))
            ui.novelInfoNode(hasText("开始阅读")).performClick()
            node(hasText(paragraphs[i], substring = true)).assertIsDisplayed()
            ui.onAllNodesWithText(paragraphs[1 - i], substring = true).assertCountEquals(0)
            back()
            ui.novelInfoNode(hasText(volumes[i])).assertIsDisplayed()
            if (i == 1) editions("book_detail_list")
        }
        // Simulate removal of this imported copy only. Leave its edition record in place.
        val cachedBook = File(ctx.filesDir, "runtime/books/${keys[1]}")
        val parked = File(ctx.cacheDir, "parked-$issueRun")
        check(cachedBook.renameTo(parked))
        try {
            editions("book_detail_list")
            node(rowAction(keys[1], "open")).assertIsNotEnabled()
            node(identity(keys[1])).assertTextContains("本地文件不可用", substring = true)
            node(rowAction(keys[1], "label")).assertIsEnabled()
            node(rowAction(keys[1], "own")).assertIsEnabled()
            node(rowAction(keys[0], "open")).assertIsEnabled()
        } finally { check(parked.renameTo(cachedBook)) }
    }
}
