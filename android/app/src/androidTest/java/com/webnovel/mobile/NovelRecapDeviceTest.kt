package com.webnovel.mobile

import android.app.Dialog
import android.widget.TextView
import android.database.sqlite.SQLiteDatabase
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.text.TextLayoutResult
import android.graphics.Bitmap
import androidx.activity.compose.setContent
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID

class NovelRecapDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ins get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = ins.targetContext
    private val title = "渡口手记 " + UUID.randomUUID().toString().take(7)
    private val book by lazy { SelfTestBook("recap_" + UUID.randomUUID(), title) }
    private val twin by lazy { SelfTestBook("recap_" + UUID.randomUUID(), title) }
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private val dir get() = File(OfflineStore.runtimeDir(ctx), "books/${book.bookKey}")
    private val db get() = File(dir, "_recap.sqlite3")
    private val long = (1..350).joinToString("") { "第${it}站🌉𠮷野观潮。" }
    private val hidden = "未读的守桥人秘密。"
    private val visited = "船靠北岸后，灯塔亮了。"
    private fun url(i: Int) = "urn:recap:${book.bookKey}:$i"
    private fun tag(name: String) = wait(hasTestTag(name))
    private fun wait(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 25_000) {
            ui.onAllNodes(matcher).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onAllNodes(matcher).onFirst()
    }
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun shot(name: String) {
        ui.waitForIdle()
        ins.uiAutomation.waitForIdle(400, 5000)
        val bitmap = ins.uiAutomation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null), "recap-${ctx.resources.configuration.screenWidthDp}dp-$name.png")
            .outputStream().use { assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)) } }
        finally { bitmap.recycle() }
    }

    @Before fun prepare() {
        Assume.assumeTrue(Shell.run("getprop ro.kernel.qemu").trim() == "1" && ctx.packageName.endsWith(".inboxqa"))
        book.create()
        val file = File(dir, "_state.json")
        val state = JSONObject(file.readText())
        val rows = JSONArray()
        listOf(long, hidden, visited).forEachIndexed { n, body ->
            val name = listOf("潮汐", "不可预告", "北岸")[n]
            rows.put(JSONObject().put("name", name).put("url", url(n + 1)))
            val cache = File(dir, OfflineStore.cacheKeyOf(url(n + 1)) + ".cache")
            cache.writeText(name + "\n\n" + body + "\n")
        }
        file.writeText(state.put("chapters", rows).put("completed", JSONArray()).toString())
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
    }

    @After fun clean() {
        if (!::ep.isInitialized) return
        ui.activityRule.scenario.close()
        gateway.close()
        book.cleanupFixtureOnly()
        if (twin.exists()) twin.cleanupFixtureOnly()
    }
    private fun report(key: String = book.bookKey): JSONObject = runBlocking {
        recapResult(gateway.httpText(ep.port, bookPath(key, "/recap")))
    }
    // Inspect the real engine store rather than inferring the recorded range from the displayed excerpt.
    private fun cursor(): Pair<String, Int>? = runCatching {
        SQLiteDatabase.openDatabase(db.path, null, SQLiteDatabase.OPEN_READONLY).use { handle ->
            handle.rawQuery("SELECT url,end FROM cursor", null).use { r ->
                if (r.moveToFirst()) r.getString(0) to r.getInt(1) else null
            }
        }
    }.getOrNull()
    private fun current(i: Int): Int {
        ui.waitUntil("实际可见的第 $i 章已送达", 15_000) { cursor()?.first == url(i) }
        return cursor()!!.second
    }
    private fun fromDetail(i: Int) {
        ui.novelInfoNode(hasText("查看目录")).performClick()
        val name = listOf("潮汐", "不可预告", "北岸")[i - 1]
        tag("book_detail_list").performScrollToNode(hasText(name))
        wait(hasText(name) and hasClickAction()).performClick()
        tag("novel_chapter_body")
    }
    private fun openRecap() = ui.novelInfoNode(hasTestTag("novel_recap")).performClick()

    @Test fun actualLinesUnicodeScrollJumpRewindAndEditionBoundary() {
        assertEquals(0, report().getJSONArray("entries").length())
        fromDetail(1)
        val end = current(1)
        assertTrue("Only complete visible lines: $end", end in 1 until long.codePointCount(0,long.length)/2)
        assertEquals(visibleEdges().second, end)
        val firstQuote = report().getJSONArray("entries").getJSONObject(0)
        verifyExcerpt(firstQuote, end)
        shot("长段首屏")
        val body = tag("novel_chapter_body")
        body.performTouchInput { swipeUp(startY = height * 0.8f, endY = height * 0.25f, durationMillis = 650) }
        ui.waitUntil("长段的后续可见行", 15_000) { (cursor()?.second ?: 0) > end + 12 }
        val laterEnd = current(1)
        assertTrue(laterEnd < long.codePointCount(0,long.length))
        body.performScrollToIndex(0)
        ui.waitUntil("返回后缩紧最后画面", 15_000) { cursor()?.second == end }
        verifyExcerpt(report().getJSONArray("entries").getJSONObject(0), end)
        back(); fromDetail(3); current(3); back()
        openRecap()
        wait(hasText(visited)).assertIsDisplayed()
        val entries = report().getJSONArray("entries")
        assertEquals(listOf(1,3), List(entries.length()) { entries.getJSONObject(it).getInt("index") })
        assertFalse(entries.toString().contains(hidden))
        assertFalse(entries.toString().contains("不可预告"))
        shot("跳章回顾")
        twin.create()
        val sibling = File(dir.parentFile, twin.bookKey)
        val twinState = JSONObject(File(dir, "_state.json").readText())
        twinState.getJSONObject("book").put("source_uid", twin.bookKey)
        File(sibling, "_state.json").writeText(twinState.toString())
        dir.listFiles().orEmpty().filter { it.extension == "cache" }.forEach { it.copyTo(File(sibling, it.name), overwrite = true) }
        assertEquals(0, report(twin.bookKey).getJSONArray("entries").length())
        wait(hasText("关闭") and hasClickAction()).performClick()
        fromDetail(1); current(1); back(); openRecap()
        val after = report().getJSONArray("entries")
        assertEquals(1, after.length())
        verifyExcerpt(after.getJSONObject(0), end)
        ui.onNodeWithText(visited).assertDoesNotExist()
    }

    private fun verifyExcerpt(row: JSONObject, end: Int) {
        val start = row.getInt("start")
        val quote = row.getString("quote")
        val stop = start + quote.codePointCount(0,quote.length)
        assertTrue(stop <= end && quote.isNotBlank())
        assertEquals(quote, long.substring(long.offsetByCodePoints(0,start),long.offsetByCodePoints(0,stop)))
    }

    private fun visibleEdges(): Pair<Int, Int> {
        val text = wait(hasText(long))
        val results = mutableListOf<TextLayoutResult>()
        text.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(results) }
        val layout = results.single()
        val y = text.fetchSemanticsNode().positionInRoot.y
        val viewport = tag("novel_chapter_body").fetchSemanticsNode().boundsInRoot
        val whole = (0 until layout.lineCount).filter {
            layout.getLineTop(it) + y >= viewport.top && layout.getLineBottom(it) + y <= viewport.bottom
        }
        return long.codePointCount(0, layout.getLineStart(whole.first())) to
            long.codePointCount(0, layout.getLineEnd(whole.last(), visibleEnd = true))
    }

    @Test fun obscuredScrollCannotRecordUntilReaderRegainsFocus() {
        fromDetail(1)
        val before = current(1)
        lateinit var cover: Dialog
        ui.activityRule.scenario.onActivity { host ->
            cover = Dialog(host).apply {
                setContentView(TextView(host).apply { text = "遮挡阅读画面" })
                show()
                window!!.setLayout(-1, -1)
            }
        }
        try {
            ui.waitUntil("阅读器失去窗口焦点", 5_000) { !ui.activity.hasWindowFocus() }
            tag("novel_chapter_body").performScrollToIndex(2)
            // The covered LazyColumn is still measured. Keep the cover past the observation delay.
            android.os.SystemClock.sleep(850)
            assertEquals(before, cursor()!!.second)
        } finally { ui.runOnUiThread { cover.dismiss() } }
        ui.waitUntil("重新可见的末屏", 12_000) { (cursor()?.second ?: 0) > before }
        val edges = visibleEdges()
        assertEquals(edges.second, cursor()!!.second)
        SQLiteDatabase.openDatabase(db.path,null,SQLiteDatabase.OPEN_READONLY).use { handle ->
            handle.rawQuery("SELECT start,end FROM passages WHERE url=? ORDER BY start", arrayOf(url(1))).use { r ->
                assertEquals(2, r.count)
                r.moveToLast()
                assertEquals(edges.first,r.getInt(0))
                assertEquals(edges.second,r.getInt(1))
            }
        }
    }

    @Test fun changedChapterRejectsStaleViewportThenAcceptsReread() {
        fromDetail(1)
        current(1)
        val replacement = "河岸留下了新版航标的记录。"
        File(dir, OfflineStore.cacheKeyOf(url(1)) + ".cache").writeText("潮汐\n\n$replacement\n")
        tag("novel_chapter_body").performTouchInput { swipeUp() }
        tag("recap_record_retry").assertTextContains("HTTP 409", substring = true)
        back()
        openRecap()
        wait(hasText("HTTP 409", substring = true)).assertIsDisplayed()
        wait(hasText("关闭") and hasClickAction()).performClick()
        fromDetail(1)
        wait(hasText(replacement)).assertIsDisplayed()
        ui.waitUntil("新版原文核对成功", 12_000) {
            report().getJSONArray("entries").optJSONObject(0)?.optString("quote") == replacement
        }
        back(); openRecap()
        wait(hasText(replacement)).assertIsDisplayed()
    }

    @Test fun offlineDiskRangesSurviveReopenAndUseServerRevision() {
        File(dir, OfflineStore.cacheKeyOf(url(1)) + ".cache").writeText("潮汐\r\n\r\n潮汐\r\n\r\n$long\r\n")
        assertTrue(runBlocking { gateway.stopEngine() })
        assertFalse(runBlocking { gateway.httpText(ep.port, "/api/books").ok })
        ui.activityRule.scenario.onActivity { host ->
            host.setContent { AppShell(gateway, EngineState.Failed("磁盘模式", ""), "", onRetry = {}) }
        }
        tag("offline_shelf").performScrollToNode(hasText(title))
        wait(hasText(title) and hasClickAction()).performClick()
        tag("disk_resume").performClick()
        tag("offline_novel_body")
        val store = NovelRecapStore(ctx, book.bookKey)
        val edition = store.edition()
        ui.waitUntil("离线可见片段已暂存", 10_000) { store.count(edition) > 0 }
        assertFalse(db.exists())
        back()
        tag("novel_recap").performClick()
        wait(hasText("待核对", substring = true)).assertIsDisplayed()
        shot("离线记录")
        ui.activityRule.scenario.recreate()
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        ui.openCachedNovel(title)
        openRecap()
        tag("recap_entries")
        assertEquals(0, store.count(edition))
        val row = report().getJSONArray("entries").getJSONObject(0)
        assertEquals(1, row.getInt("paragraph"))
        verifyExcerpt(row, current(1))
        wait(hasText(row.getString("quote"))).assertIsDisplayed()
    }

    @Test fun unavailableRecapShowsFailureAndRetryWithoutInventingHistory() {
        db.writeText("not a sqlite database".repeat(100))
        openRecap()
        try { wait(hasText("HTTP 503", substring = true)).assertIsDisplayed() }
        catch (e: Throwable) { shot("故障诊断"); throw AssertionError(ui.onRoot().printToString(), e) }
        assertTrue(db.delete())
        wait(hasText("重试") and hasClickAction()).performClick()
        wait(hasText("还没有可用于回顾", substring = true)).assertIsDisplayed()
        assertFalse(db.exists())
    }
}
