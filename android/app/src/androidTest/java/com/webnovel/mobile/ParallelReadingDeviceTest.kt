package com.webnovel.mobile

import android.graphics.Bitmap
import android.net.Uri
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.security.MessageDigest
import java.util.UUID

class ParallelReadingDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val context get() = inst.targetContext
    private val root get() = OfflineStore.runtimeDir(context)
    private val gateway by lazy { EngineGateway(context) }
    private lateinit var ep: EngineEndpoint
    private val suffix = UUID.randomUUID().toString().take(8)
    private val title = "港湾导读-$suffix"
    private val twinTitle = "观潮对校-$suffix"
    private val wide get() = context.resources.configuration.screenWidthDp >= 720
    private val cleanup = mutableListOf<() -> Unit>()
    private lateinit var anchor: String

    @Before fun start() {
        check(context.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        for (name in listOf("book_progress.json", "recent_widget_position.json")) {
            val file = File(root, name)
            val previous = file.takeIf { it.isFile }?.readBytes()
            cleanup += { if (previous == null) file.delete() else file.writeBytes(previous) }
        }
        anchor = importBook(title, "甲本")
        cleanup += { sessionFile().delete() }
    }

    @After fun finish() {
        ui.activityRule.scenario.close()
        if (::ep.isInitialized) gateway.close()
        cleanup.asReversed().forEach { it() }
    }

    private fun importBook(name: String, marker: String): String {
        val file = File.createTempFile("parallel", ".txt", context.cacheDir)
        try {
            file.bufferedWriter().use { out ->
                for (heading in listOf("第一章 出航", "第二章 灯塔", "第三章 回港")) {
                    out.appendLine(heading)
                    for (i in 1..65) out.appendLine("$marker · $heading · 观测记录 $i。潮水从灯塔旁流过，这是合成原文。")
                }
            }
            val key = runBlocking {
                uploadDocument(context, ep, Uri.fromFile(file), "/api/books/import?filename=" + Uri.encode("$name.txt")).getString("key")
            }
            cleanup += { File(root, "books/$key").deleteRecursively() }
            return key
        } finally { file.delete() }
    }

    private fun sessionFile(): File {
        val hash = MessageDigest.getInstance("SHA-256").digest(anchor.toByteArray()).joinToString("") { "%02x".format(it) }
        return File(root, "parallel_reading/$hash.json")
    }
    private fun get(path: String) = runBlocking { gateway.httpText(ep.port, path).parsed() }
    private fun post(path: String, data: JSONObject) = runBlocking { gateway.httpPost(ep.port, path, data.toString()).parsed() }
    private val path get() = bookPath(anchor, "/parallel-reading")
    private fun pair() = get(path)
    private fun saved(key: String) = pair().getJSONObject("positions").optJSONObject(key)?.let(ParallelCursor::parse)
    private fun chapter(key: String, index: Int) = get(bookPath(key)).getJSONArray("chapters").getJSONObject(index - 1)
    private fun normal(key: String): Triple<Int, Int, String> {
        val row = JSONObject(File(root, "book_progress.json").readText()).getJSONObject(key)
        return Triple(row.getInt("idx"), row.getInt("pct"), row.getString("chapter_url"))
    }
    private fun seed(key: String, index: Int, pct: Int) {
        val row = chapter(key, index)
        post(bookPath(key, "/progress"), JSONObject().put("idx", index).put("pct", pct)
            .put("chapter_url", row.getString("url")).put("name", row.getString("name")))
    }
    private fun waitFor(description: String, check: () -> Boolean) = ui.waitUntil(description, 25_000, check)
    private fun find(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        try {
            waitFor(matcher.description) { ui.onAllNodes(matcher).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        } catch (e: ComposeTimeoutException) {
            val roots = ui.onAllNodes(isRoot()).fetchSemanticsNodes().indices
            roots.forEach { ui.onAllNodes(isRoot())[it].printToLog("Parallel055") }
            throw e
        }
        return ui.onAllNodes(matcher)[0]
    }
    private fun tag(name: String) = find(hasTestTag(name))
    private fun click(name: String) = find(hasTestTag(name) and isEnabled()).performClick()
    private fun enter() {
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        tag("novel_chapter_body")
    }
    private fun open() {
        click("parallel_entry")
        tag("parallel_close")
    }
    private fun side(side: String) {
        if (!wide) click("parallel_tab_$side")
        tag("parallel_body_$side")
    }
    private fun select(key: String) {
        val matcher = hasTestTag("parallel_pick_$key")
        tag("parallel_books").performScrollToNode(matcher)
        find(matcher).performClick()
        waitFor("右书切换到 $key") { pair().optString("right_key") == key }
        find(hasText(key) and hasAnyAncestor(hasTestTag("parallel_pane_right")))
        tag("parallel_body_right")
        find(hasTestTag("parallel_book_right") and isEnabled())
    }
    private fun firstRight(key: String) {
        click(if (wide) "parallel_book_right" else "parallel_tab_right")
        select(key)
    }
    private fun move(side: String, key: String, item: Int): ParallelCursor {
        val body = tag("parallel_body_$side")
        body.performScrollToIndex(item)
        body.performSemanticsAction(SemanticsActions.ScrollBy) { it(0f, 27f) }
        waitFor("保存 $side 第 ${item - 1} 段及段内偏移") {
            saved(key)?.let { it.paragraph == item - 1 && it.fraction > 0 } == true
        }
        return requireNotNull(saved(key))
    }
    private fun visible(side: String, marker: String) {
        find(hasAnyAncestor(hasTestTag("parallel_body_$side")) and hasText(marker, substring = true)).assertIsDisplayed()
    }
    private fun shot(name: String) {
        ui.waitForIdle()
        inst.uiAutomation.waitForIdle(250, 4000)
        val image = inst.uiAutomation.takeScreenshot()
        val dir = File(context.getExternalFilesDir(null), "parallel-055").apply { mkdirs() }
        try {
            File(dir, "${context.resources.configuration.screenWidthDp}dp-$name.png").outputStream().use {
                check(image.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { image.recycle() }
    }

    @Test fun sameTitleVersionsRestoreEachPaneAndLeaveOrdinaryReadingUntouched() {
        val b = importBook(twinTitle, "乙本")
        val c = importBook(twinTitle, "丙本")
        assertNotEquals(b, c)
        seed(b, 2, 40)
        seed(c, 3, 98)
        enter()
        tag("novel_chapter_body").performScrollToIndex(12)
        waitFor("普通续读已保存") { runCatching { normal(anchor).second > 0 }.getOrDefault(false) }
        val ordinary = listOf(anchor, b, c).associateWith { normal(it) }
        open()
        waitFor("从普通阅读器可见段落进入") { saved(anchor)?.paragraph == 11 }
        click(if (wide) "parallel_book_right" else "parallel_tab_right")
        for (key in listOf(b, c)) {
            tag("parallel_books").performScrollToNode(hasTestTag("parallel_pick_$key"))
            tag("parallel_pick_$key").assertTextContains(twinTitle).assertTextContains(key)
        }
        shot("同名版本")
        select(b)
        visible("right", "乙本 · 第二章")
        val right = move("right", b, 26)
        side("left")
        if (!wide) ui.onNodeWithTag("parallel_body_right").assertDoesNotExist()
        val left = move("left", anchor, 20)
        side("right")
        if (!wide) ui.onNodeWithTag("parallel_body_left").assertDoesNotExist()
        click("parallel_book_right")
        select(c)
        visible("right", "丙本 · 第三章 回港 · 观测记录 64。")
        waitFor("章末位置按原文段号与偏移恢复") { saved(c)?.let { it.paragraph == 63 && it.fraction == 700 } == true }
        val third = move("right", c, 30)
        click("parallel_book_right")
        select(b)
        visible("right", "乙本 · 第二章 灯塔 · 观测记录 26。")
        assertEquals(right, saved(b))
        assertEquals(left, saved(anchor))
        shot(if (wide) "双栏独立进度" else "右书恢复")
        click("parallel_book_right")
        find(hasText("互换左右书")).performClick()
        waitFor("交换保留原活动书") { pair().getString("left_key") == b && pair().getString("active") == "left" }
        visible("left", "乙本")
        click("parallel_book_left")
        find(hasText("互换左右书")).performClick()
        waitFor("交换回来") { pair().getString("right_key") == b }
        click("parallel_close")
        tag("parallel_entry")
        for ((key, record) in ordinary) assertEquals(record, normal(key))
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        find(hasAnyAncestor(hasTestTag("novel_chapter_body")) and hasText("甲本 · 第一章 出航 · 观测记录 12。", substring = true)).assertIsDisplayed()
        shot("普通续读")
        open()
        visible("right", "乙本 · 第二章 灯塔 · 观测记录 26。")
        assertEquals(left, saved(anchor))
        click("parallel_book_right")
        select(c)
        visible("right", "丙本 · 第三章 回港 · 观测记录 30。")
        assertEquals(third, saved(c))
        ui.activityRule.scenario.recreate()
        visible("right", "丙本 · 第三章 回港 · 观测记录 30。")
        Shell.run("input keyevent 4")
        waitFor("系统返回关闭对读") { ui.onAllNodesWithTag("parallel_close").fetchSemanticsNodes().isEmpty() }
        tag("parallel_entry")
        for ((key, record) in ordinary) assertEquals(record, normal(key))
    }

    @Test fun privateEntryAndDamagedSessionDoNotWriteComparisonPositions() {
        seed(anchor, 1, 20)
        val ordinary = normal(anchor)
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        ui.novelTool(hasTestTag("private_reading_entry")).performClick()
        tag("novel_chapter_body")
        ui.onNodeWithTag("parallel_entry").assertDoesNotExist()
        find(hasText("退出无痕")).performClick()
        ui.closeNovelTools()
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        tag("novel_chapter_body")
        assertEquals(ordinary, normal(anchor))
        val file = sessionFile()
        assertFalse(file.exists())
        file.parentFile!!.mkdirs()
        file.writeText("{")
        open()
        find(hasText("重新读取"))
        assertEquals("{", file.readText())
        assertTrue(file.delete())
        find(hasText("重新读取")).performClick()
        visible("left", "甲本")
        waitFor("修复后记录真实可见段") { saved(anchor) != null }
        click("parallel_close")
        tag("parallel_entry")
    }

    @Test fun lateWideViewportSampleAfterReloadCannotReplaceServerParagraph() {
        val api = ParallelReadingApi(gateway, ep.port, anchor)
        val b = importBook(twinTitle, "乙本")
        val text = runBlocking { api.body(b, api.catalog(b).second, null, null) }
        val at14 = text.at.copy(paragraph = 13, fraction = 125)
        val scope = kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.Main + kotlinx.coroutines.SupervisorJob())
        val model = ParallelSession("conflict-test", api, scope)
        try {
            runBlocking {
                val selected = api.change(api.session().revision, rightKey = b, active = "right")
                api.change(selected.revision, position = b to at14)
            }
            ui.runOnIdle { model.reload() }
            waitFor("初次读取真实书对") { ui.runOnIdle { !model.busy && model.pair != null } }
            val first = ui.runOnIdle { model.generation }
            runBlocking { api.change(api.session().revision, active = "left") }
            val unsaved = at14.copy(paragraph = 17)
            ui.runOnIdle { model.observe(first, b, "right", unsaved, true); model.retry() }
            waitFor("收到 409") { ui.runOnIdle { model.conflict && !model.busy } }
            ui.runOnIdle { model.reload() }
            waitFor("刷新取得新修订") { ui.runOnIdle { !model.busy && model.generation != first } }
            // A frame from the old column may arrive before its DisposableEffect is removed.
            ui.runOnIdle { model.observe(first, b, "right", unsaved, true); model.leave() }
            waitFor("已保存退出") { ui.runOnIdle { model.closed } }
            assertEquals(at14, saved(b))
            assertEquals("left", pair().getString("active"))
        } finally { scope.coroutineContext[kotlinx.coroutines.Job]?.cancel() }
    }

    @Test fun staleSessionAndEditedTextRequireExplicitRecovery() {
        val b = importBook(twinTitle, "乙本")
        enter()
        open()
        firstRight(b)
        val old = move("right", b, 14)
        waitFor("右书已选") { pair().getString("active") == "right" }
        post(path, JSONObject().put("revision", pair().getLong("revision")).put("active", "left"))
        tag("parallel_body_right").performScrollToIndex(18)
        val reload = find(hasText("重新读取") and isEnabled())
        assertEquals("冲突操作必须保留已确认的第14段", old, saved(b))
        reload.performClick()
        side("right")
        visible("right", "乙本 · 第一章 出航 · 观测记录 14。")
        assertEquals(old, saved(b))
        waitFor("重读后活动侧稳定") { pair().getString("active") == (if (wide) "left" else "right") }
        val file = File(root, "books/$b/" + OfflineStore.cacheKeyOf(old.url) + ".cache")
        assertTrue(file.isFile)
        file.appendText("\n新修订的一段。")
        tag("parallel_body_right").performScrollToIndex(22)
        waitFor("过期正文停止上报") { ui.onAllNodesWithTag("parallel_body_right").fetchSemanticsNodes().isEmpty() }
        assertEquals(old, saved(b))
        click("parallel_toc_right")
        click("parallel_chapter_2")
        visible("right", "乙本 · 第二章")
        waitFor("读者明确选章后保存新位置") { saved(b)?.index == 2 }
        click("parallel_close")
        tag("parallel_entry")
    }
}
