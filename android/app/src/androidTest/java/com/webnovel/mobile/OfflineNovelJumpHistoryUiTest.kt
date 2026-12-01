package com.webnovel.mobile

import android.content.ContextWrapper
import android.view.View
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.text.TextLayoutResult
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

class OfflineNovelJumpHistoryUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    private val key = "survey-jump"
    private val book = "海岸控制网测绘记录"
    private val titles = mapOf("A" to "基准点复核", "B" to "潮位联测", "C" to "横断面采集", "D" to "闭合差复算")
    private lateinit var files: File
    private lateinit var gateway: EngineGateway
    private val root get() = File(files, "runtime")
    private val dir get() = File(root, "books/$key")
    private val progress get() = File(root, "book_progress.json")
    private val body get() = rule.onNodeWithTag("offline_novel_body")
    private val release = CountDownLatch(1)
    private fun url(id: String) = "local://survey/coast/$id"
    private fun cache(id: String) = File(dir, OfflineStore.cacheKeyOf(url(id)) + ".cache")
    private fun longRow(id: String) = (1..120).joinToString("") { "测线 $id 的第 $it 个控制点已复测。" }

    private fun writeCatalog(vararg ids: String) {
        val rows = JSONArray(ids.map { JSONObject().put("name", titles[it] ?: it).put("url", url(it)) })
        File(dir, "_state.json").writeText(JSONObject().put("book", JSONObject().put("name", book))
            .put("chapters", rows).toString())
    }

    @Before fun prepare() {
        val context = rule.activity.applicationContext
        files = File(context.cacheDir, "offline-jump-${UUID.randomUUID()}")
        check(dir.mkdirs())
        writeCatalog("B", "D", "A", "C")
        for ((id, title) in titles) {
            val lines = (1..45).map { if (it == 5) longRow(id) else "测线 $id 第 $it 组平差记录。" }
            cache(id).writeText(title + "\n\n" + lines.joinToString("\n"))
        }
        // The old ordinal now belongs to B. The saved URL still belongs to A.
        progress.writeText(JSONObject().put(key, JSONObject().put("idx", 1).put("chapter_url", url("A"))
            .put("name", titles.getValue("A")).put("pct", 37)).toString())
        gateway = EngineGateway(context)
    }

    @After fun cleanup() {
        release.countDown()
        if (::gateway.isInitialized) gateway.close()
        if (::files.isInitialized) files.deleteRecursively()
    }

    private fun show(hostId: Int? = null, content: @Composable () -> Unit) {
        rule.activityRule.scenario.onActivity { activity ->
            val isolated = object : ContextWrapper(activity) { override fun getFilesDir() = files }
            val fixture: @Composable () -> Unit = {
                CompositionLocalProvider(LocalContext provides isolated) {
                    MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) { content() }
                }
            }
            if (hostId == null) {
                activity.setContent(content = fixture)
            } else {
                activity.setContentView(ComposeView(activity).apply {
                    id = hostId
                    setContent(fixture)
                })
            }
        }
    }

    private fun showOfflineApp(hostId: Int? = null) {
        show(hostId) { AppShell(gateway, EngineState.Failed("磁盘夹具", "引擎未就绪"), "", onRetry = {}) }
    }

    private fun open() {
        showOfflineApp()
        enterFromShelf()
    }

    private fun enterFromShelf() {
        clickShelfBook()
        waitFor(hasTestTag("disk_resume"))
        rule.onNodeWithTag("disk_resume").performClick()
        at("A")
    }

    private fun clickShelfBook() {
        waitFor(hasTestTag("offline_shelf"))
        rule.onNodeWithTag("offline_shelf").performScrollToNode(hasText(book))
        rule.onNodeWithText(book).performClick()
    }

    private fun waitFor(matcher: SemanticsMatcher) {
        rule.waitUntil(15_000) { rule.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }

    private fun at(id: String) {
        // A history row can contain the same title as the app bar.
        rule.waitUntil(15_000) {
            rule.onAllNodesWithTag("novel_jump_list").fetchSemanticsNodes().isEmpty() &&
                rule.onAllNodesWithTag("offline_toc_list").fetchSemanticsNodes().isEmpty() &&
                rule.onAllNodesWithText(titles.getValue(id)).fetchSemanticsNodes().size == 1
        }
        body.assertExists()
    }

    private fun openToc() = rule.onNodeWithTag("offline_toc").performClick()
    private fun toc(index: Int, id: String) {
        openToc()
        rule.onNodeWithText("第 $index 章").performClick()
        at(id)
    }
    private fun history() = rule.onNodeWithContentDescription("最近跳转").performClick()
    private fun closeDialog() = rule.onNodeWithText("关闭").performClick()
    private fun row(i: Int) = rule.onNodeWithTag("novel_jump_row_$i")
    private fun move(tag: String, id: String) {
        history()
        rule.onNodeWithTag("novel_jump_$tag").performClick()
        at(id)
    }

    private fun top(id: String) = with(rule.density) {
        (rule.onNodeWithText(longRow(id)).getUnclippedBoundsInRoot().top - body.getUnclippedBoundsInRoot().top).toPx()
    }
    private fun layout(id: String): TextLayoutResult {
        val layouts = mutableListOf<TextLayoutResult>()
        rule.onNodeWithText(longRow(id)).performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        return layouts.single()
    }
    private fun clip(id: String, line: Int): Float {
        body.performScrollToIndex(4)
        val edge = top(id)
        val layout = layout(id)
        val offset = layout.getLineTop(line) + 3f
        body.performSemanticsAction(SemanticsActions.ScrollBy) { it(0f, offset) }
        val actual = top(id)
        assertEquals(line, layout.getLineForVerticalPosition(edge - actual))
        assertEquals(offset, edge - actual, 2f)
        return actual
    }

    @Test fun controllerBackRestoresOfflineJumpAndClosesTheBook() {
        open()
        val origin = clip("A", 5)
        toc(1, "B")
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_B)
        at("A")
        assertEquals(origin, top("A"), 2f)
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_B)
        waitFor(hasTestTag("book_detail_list"))
    }

    @Test fun traversesExactClippedLinesBranchesAndClearsOnClosingTheBook() {
        val saved = progress.readBytes()
        open()
        val a = clip("A", 5)
        toc(1, "B")
        val b = clip("B", 8)
        toc(4, "C")
        val c = clip("C", 11)
        move("back", "B")
        assertEquals(b, top("B"), 2f)
        move("back", "A")
        assertEquals(a, top("A"), 2f)
        move("forward", "B")
        assertEquals(b, top("B"), 2f)
        move("row_2", "C")
        assertEquals(c, top("C"), 2f)
        move("row_0", "A")
        assertEquals(a, top("A"), 2f)
        toc(2, "D")
        history()
        row(1).assertIsSelected()
        row(0).assertExists()
        row(2).assertDoesNotExist()
        rule.onNodeWithTag("novel_jump_forward").assertIsNotEnabled()
        closeDialog()
        rule.onNodeWithContentDescription("返回").performClick()
        waitFor(hasTestTag("disk_resume"))
        rule.onNodeWithTag("disk_resume").performClick()
        at("A")
        history()
        row(0).assertDoesNotExist()
        closeDialog()
        toc(1, "B")
        rule.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        waitFor(hasTestTag("disk_resume"))
        rule.onNodeWithTag("disk_resume").performClick()
        at("A")
        history()
        row(0).assertDoesNotExist()
        assertArrayEquals(saved, progress.readBytes())
    }

    private fun writeUnnamedCache(ambiguous: Boolean) {
        val state = File(dir, "_state.json")
        val manifest = JSONObject(state.readText())
        val rows = manifest.getJSONArray("chapters")
        rows.getJSONObject(2).remove("url")
        if (ambiguous) rows.getJSONObject(1).put("url", "")
        state.writeText(manifest.toString())
        File(dir, ".cache").writeText("基准点复核\n\n旧测站高程已复核。")
        progress.writeText(JSONObject().put(key, JSONObject().put("idx", 3)).toString())
    }

    @Test fun uniqueUnnamedCacheReadsByOrdinalWithoutEnteringHistory() {
        writeUnnamedCache(ambiguous = false)
        assertEquals("旧测站高程已复核。", OfflineStore.readNovelChapterFrom(root, key, 3)?.second)
        open()
        rule.onNodeWithText("旧测站高程已复核。").assertIsDisplayed()
        toc(1, "B")
        history()
        row(0).assertDoesNotExist()
        closeDialog()
        toc(4, "C")
        toc(3, "A")
        rule.onNodeWithText("旧测站高程已复核。").assertIsDisplayed()
        history()
        row(0).assert(hasText(titles.getValue("B")))
        row(1).assertIsSelected().assert(hasText(titles.getValue("C")))
        row(2).assertDoesNotExist()
        rule.onNodeWithTag("novel_jump_back").performClick()
        at("B")
    }

    @Test fun ambiguousUnnamedCacheRequiresChoosingAnotherChapter() {
        writeUnnamedCache(ambiguous = true)
        assertNull(OfflineStore.readNovelChapterFrom(root, key, 2))
        assertNull(OfflineStore.readNovelChapterFrom(root, key, 3))
        showOfflineApp()
        clickShelfBook()
        waitFor(hasTestTag("book_detail_list"))
        rule.onNodeWithText("多个旧章节共用同一份正文缓存，无法唯一定位。").assertIsDisplayed()
        rule.onNodeWithTag("disk_chapter_2").assertDoesNotExist()
        rule.onNodeWithTag("disk_chapter_3").assertDoesNotExist()
        rule.onNodeWithTag("disk_resume").assertDoesNotExist()
        body.assertDoesNotExist()
        rule.onNodeWithTag("disk_chapter_1").performClick()
        at("B")
    }

    @Test fun activityRecreationRetainsTheOpenTrailAndClosingTheBookClearsIt() {
        val savedProgress = progress.readBytes()
        // Keep the fixture's saved state separate from MainActivity's default ComposeView.
        val hostId = View.generateViewId()
        showOfflineApp(hostId)
        enterFromShelf()
        val a = clip("A", 5)
        toc(1, "B")

        val previousActivity = rule.activity
        rule.activityRule.scenario.recreate()
        rule.activityRule.scenario.onActivity { assertNotSame(previousActivity, it) }
        // Only remount the isolated files and offline shell. Android restores the open reader.
        showOfflineApp(hostId)
        at("B")
        history()
        row(1).assertIsSelected()
        row(0).assertIsEnabled()
        rule.onNodeWithTag("novel_jump_back").performClick()
        at("A")
        assertEquals("重建后应回到离开 A 章时的段内位置", a, top("A"), 2f)
        move("forward", "B")

        rule.onNodeWithContentDescription("返回").performClick()
        waitFor(hasTestTag("disk_resume"))
        rule.onNodeWithTag("disk_resume").performClick()
        at("A")
        history()
        rule.onNodeWithText("最近跳转").assertIsDisplayed()
        row(0).assertDoesNotExist()
        rule.onNodeWithTag("novel_jump_list").assertDoesNotExist()
        assertArrayEquals(savedProgress, progress.readBytes())
    }

    @Test fun restoresTheSameCharacterAfterReflowAndResolvesAnOpenTocRowByUrl() {
        val narrow = mutableStateOf(false)
        show {
            Box(Modifier.fillMaxSize().padding(end = if (narrow.value) 80.dp else 0.dp)) {
                OfflineNovelReaderScreen(key, 1, onBack = {})
            }
        }
        at("A")
        body.performScrollToIndex(4)
        val edge = top("A")
        val original = layout("A")
        val clipped = edge - clip("A", 9)
        val line = original.getLineForVerticalPosition(clipped)
        val character = original.getLineStart(line)
        val partial = clipped - original.getLineTop(line)
        // Establish the exact directory on screen before replacing its contents.
        cache("E").writeText("补充观测。")
        writeCatalog("B", "D", "A", "C", "E")
        openToc()
        waitFor(hasText("已下载章节（5 章中 5 章）"))
        writeCatalog("C", "A", "D", "E", "B")
        rule.onNodeWithText("第 1 章").performClick()
        at("B")
        rule.onNodeWithText("正文来自本机缓存，5 / 5", substring = true).assertIsDisplayed()
        rule.runOnIdle { narrow.value = true }
        move("back", "A")
        val reflowed = layout("A")
        val newLine = reflowed.getLineForOffset(character)
        assertTrue("窄栏应改变原字符所在行", newLine > line)
        assertEquals(reflowed.getLineTop(newLine) + partial, edge - top("A"), 2f)
    }

    @Test fun rereadsCacheAndCatalogOnEachAttemptAndKeepsFailedHistorySelectable() {
        open()
        val a = clip("A", 7)
        toc(1, "B")
        val file = cache("A")
        val original = file.readBytes()
        val time = file.lastModified()
        history()
        assertTrue(file.delete())
        row(0).performClick()
        waitFor(hasText("该章节缓存已失效", substring = true))
        row(1).assertIsSelected()
        row(0).assertIsEnabled()

        val changed = original.toString(Charsets.UTF_8).replace("复测", "复算").toByteArray()
        assertEquals(original.size, changed.size)
        file.writeBytes(changed)
        assertTrue(file.setLastModified(time))
        row(0).performClick()
        waitFor(hasText("章节内容已变更", substring = true))
        row(1).assertIsSelected()
        file.writeBytes(original)
        writeCatalog("D", "A", "A", "B", "C")
        row(0).performClick()
        waitFor(hasText("该章节缓存已失效", substring = true))
        row(1).assertIsSelected()

        writeCatalog("D", "A", "C", "B")
        row(0).performClick()
        at("A")
        assertEquals(a, top("A"), 2f)
        rule.onNodeWithText("正文来自本机缓存，2 / 4", substring = true).assertIsDisplayed()
        rule.onNodeWithText("下一章").performClick()
        at("C")
        history()
        row(0).assertIsSelected()
        row(2).assertDoesNotExist()
    }

    @Test fun ordinaryReadingDismissalsAndDisappearingTocRowsKeepHistoryEmpty() {
        open()
        clip("A", 4)
        openToc()
        closeDialog()
        rule.onNodeWithText("下一章").performClick()
        at("C")
        rule.onNodeWithText("上一章").performClick()
        at("A")
        // Wait until the dialog has finished its fresh disk scan, then remove a visible row's file.
        cache("E").writeText("补充观测。")
        writeCatalog("B", "D", "A", "C", "E")
        openToc()
        waitFor(hasText("已下载章节（5 章中 5 章）"))
        assertTrue(cache("D").delete())
        rule.onNodeWithText("第 2 章").performClick()
        waitFor(hasText("该章节缓存已失效", substring = true))
        closeDialog()
        at("A")
        history()
        row(0).assertDoesNotExist()
    }

    @Test fun cancelledDiskReadCannotCommitAfterAnotherJump() {
        val catalog = OfflineStore.novelCatalogFrom(root, key)
        val initial = requireNotNull(catalog.startRow(1)?.let(catalog::read))
        val holdNextRead = AtomicBoolean(false)
        val entered = CountDownLatch(1)
        val finished = CountDownLatch(1)
        show {
            OfflineNovelContent(key, catalog, initial, readCatalog = {
                val fresh = OfflineStore.novelCatalogFrom(root, key)
                if (holdNextRead.compareAndSet(true, false)) {
                    entered.countDown()
                    try { check(release.await(20, TimeUnit.SECONDS)) } finally { finished.countDown() }
                }
                fresh
            }, onOpened = {}, onBack = {})
        }
        at("A")
        toc(1, "B")
        history()
        holdNextRead.set(true)
        row(0).performClick()
        // The click schedules LaunchedEffect(request) on the next Compose test frame.
        rule.waitUntil(5_000) { entered.count == 0L }
        closeDialog()
        toc(4, "C")
        release.countDown()
        rule.waitUntil(5_000) { finished.count == 0L }
        at("C")
        history()
        row(2).assertIsSelected()
        row(3).assertDoesNotExist()
        row(0).performClick()
        at("A")
    }
}
