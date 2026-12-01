package com.webnovel.mobile

import android.graphics.Bitmap
import android.net.Uri
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.SemanticsProperties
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

class ShelfReadTextDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val context get() = inst.targetContext
    private val root get() = OfflineStore.runtimeDir(context)
    private val gateway by lazy { EngineGateway(context) }
    private lateinit var ep: EngineEndpoint
    private val run = UUID.randomUUID().toString().take(7)
    private val query = "潮票𠮷"
    private val title = "渡口手记-$run"
    private val books = mutableListOf<SelfTestBook>()

    private fun excerpt(label: String, n: Int) = "$label $n 号🚢$query"
    private fun line(label: String, n: Int) = excerpt(label, n) + "，收在密封信内。"
    private fun folder(book: SelfTestBook) = File(root, "books/" + book.bookKey)
    private fun manifest(book: SelfTestBook) = File(folder(book), "_state.json")
    private fun book(label: String): SelfTestBook {
        val book = SelfTestBook("qa048-$label-$run", title)
        book.create()
        books.add(book)
        val state = JSONObject(manifest(book).readText())
        state.getJSONObject("book").put("source_uid", label)
        manifest(book).writeText(state.toString())
        cache(book).writeText(SelfTestBook.CHAPTER1_NAME + "\n\n" +
            (0 until 58).joinToString("\n") { line(label, it) })
        return book
    }
    private fun cache(book: SelfTestBook): File {
        val url = JSONObject(manifest(book).readText()).getJSONArray("chapters").getJSONObject(0).getString("url")
        return File(folder(book), OfflineStore.cacheKeyOf(url) + ".cache")
    }
    private fun record(book: SelfTestBook, label: String, paragraphs: IntRange) {
        val ch = runBlocking { gateway.httpText(ep.port, bookPath(book.bookKey, "/chapter/1")).parsed() }
        val passages = JSONArray()
        for (n in paragraphs) {
            val text = excerpt(label, n)
            passages.put(JSONObject().put("paragraph", n).put("start", 0).put("end", text.codePointCount(0, text.length)))
        }
        val data = JSONObject().put("chapter_url", ch.getString("url")).put("revision", ch.getString("revision")).put("passages", passages)
        runBlocking { gateway.httpPost(ep.port, bookPath(book.bookKey, "/recap/passages"), data.toString()).parsed() }
    }
    private fun serviceHits(q: String) = runBlocking {
        gateway.httpText(ep.port, "/api/shelves/read-text?q=" + Uri.encode(q)).parsed().getJSONArray("items")
    }
    private fun find(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 25_000) {
            ui.onAllNodes(matcher).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onAllNodes(matcher).onFirst()
    }
    private fun tag(name: String) = find(hasTestTag(name))
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun enter() {
        tag("open_shelf_search").assertIsDisplayed().performTouchInput { click() }
        tag("read_text_entry").assertIsDisplayed().performTouchInput { click() }
    }
    private fun search(q: String) {
        tag("read_text_list").performScrollToIndex(0)
        tag("read_text_query").performTextReplacement(q)
        tag("read_text_query").performImeAction()
    }
    private fun row(text: String): SemanticsNodeInteraction {
        val match = hasText(text) and hasClickAction()
        val list = tag("read_text_list")
        ui.waitUntil("结果包含 $text", 20_000) { runCatching { list.performScrollToNode(match) }.isSuccess }
        return find(match)
    }
    private fun shot(name: String) {
        ui.waitForIdle()
        inst.uiAutomation.waitForIdle(250, 4000)
        val image = inst.uiAutomation.takeScreenshot()
        val dir = File(context.getExternalFilesDir(null), "read-text-048").apply { mkdirs() }
        try {
            File(dir, "${context.resources.configuration.screenWidthDp}dp-$name.png").outputStream().use {
                check(image.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { image.recycle() }
    }
    @Before fun start() {
        check(context.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
    }
    @After fun finish() {
        if (!::ep.isInitialized) return
        ui.activityRule.scenario.close()
        gateway.close()
        books.forEach { it.cleanupFixtureOnly() }
    }

    @Test fun sameTitlePaginationReturnsToSelectedHitAndReorderOpensOriginalCharacters() {
        val a = book("A")
        val b = book("B")
        record(a, "A", 0..32)
        record(b, "B", 24..24)
        assertEquals(0, serviceHits("密封信").length())
        enter()
        search(query)
        find(hasText("第 1 页 · 本页 30 处"))
        find(hasText("下一页") and isEnabled()).performClick()
        find(hasText("第 2 页 · 本页 4 处"))
        val selected = excerpt("B", 24)
        val hit = row(selected)
        hit.assertTextContains(title).assertTextContains("B · ${b.bookKey}")
        shot("第二页同名版本")

        val file = manifest(b)
        val state = JSONObject(file.readText())
        val old = state.getJSONArray("chapters")
        file.writeText(state.put("chapters", JSONArray().put(old[1]).put(old[0]).put(old[2])).toString())
        hit.assertIsDisplayed().performTouchInput { click() }
        val paragraph = find(hasText(line("B", 24)) and hasAnyAncestor(hasTestTag("novel_chapter_body")))
        paragraph.assertIsDisplayed()
        val marked = paragraph.fetchSemanticsNode().config[SemanticsProperties.Text].single()
        val highlight = marked.spanStyles.single { it.item.background == Color(0xFFFFDC77) }
        assertEquals(query, marked.text.substring(highlight.start, highlight.end))
        shot("重排后原段高亮")
        back()
        find(hasText(selected) and isSelected()).assertIsDisplayed()
        ui.activityRule.scenario.recreate()
        // The reader may have exposed more context around this same occurrence.
        find(hasText(selected, substring = true) and isSelected()).assertIsDisplayed()
        shot("返回保留选择")
        tag("read_text_list").performScrollToIndex(1)
        find(hasText("上一页") and isEnabled()).performClick()
        find(hasText("第 1 页 · 本页 30 处"))
        back()
        tag("read_text_entry").assertExists()
    }

    @Test fun staleSourceAndModifiedBodyKeepResultsAndDoNotWriteReaderProgress() {
        val a = book("A")
        val b = book("B")
        record(a, "A", 5..5)
        record(b, "B", 5..5)
        enter()
        search(query)
        find(hasText("第 1 页 · 本页 2 处"))
        val f = manifest(a)
        val state = JSONObject(f.readText())
        state.getJSONObject("book").put("source_uid", "新来源")
        f.writeText(state.toString())
        cache(b).appendText("\n" + line("B", 5))
        for (label in listOf("A", "B")) {
            row(excerpt(label, 5)).performClick()
            val error = hasText("这条结果的版本或正文已变化，请重新查找。")
            tag("read_text_list").performScrollToNode(error)
            find(error).assertIsDisplayed()
            find(hasText(excerpt(label, 5)) and isSelected())
            ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
        }
        assertEquals(0, a.progressEntryCount())
        assertEquals(0, b.progressEntryCount())
        shot("改版拒跳")
        search(query)
        find(hasText("本页没有匹配的已读原文。"))
    }

    @Test fun changedShelfInvalidatesCursorAndCanRestartTheSameQuery() {
        val a = book("A")
        record(a, "A", 0..35)
        enter()
        search(query)
        find(hasText("第 1 页 · 本页 30 处"))
        val b = book("B")
        record(b, "B", 0..0)
        find(hasText("下一页") and isEnabled()).performClick()
        find(hasText("从首页重新查找") and hasClickAction()).performClick()
        find(hasText("第 1 页 · 本页 30 处"))
        tag("read_text_query").assertTextContains(query)
        find(hasText("下一页") and isEnabled()).performClick()
        find(hasText("第 2 页 · 本页 7 处"))
        row(excerpt("B", 0)).assertIsDisplayed()
    }

    @Test fun realViewportProducesSearchablePassagesWithoutIncludingLaterUnreadParagraphs() {
        val a = book("A")
        assertEquals(0, serviceHits("A 0 号").length())
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        find(hasText(line("A", 0)) and hasAnyAncestor(hasTestTag("novel_chapter_body"))).assertIsDisplayed()
        ui.waitUntil("实际可见字符进入检索", 20_000) { serviceHits("A 0 号").length() == 1 }
        assertEquals(0, serviceHits("A 57 号").length())
        back()
        ui.novelInfoNode(hasTestTag("novel_detail_read")).assertExists()
        back()
        enter()
        search("A 0 号")
        val item = serviceHits("A 0 号").getJSONObject(0)
        assertEquals(a.bookKey, item.getString("key"))
        row(item.getString("excerpt")).performClick()
        find(hasText(line("A", 0)) and hasAnyAncestor(hasTestTag("novel_chapter_body"))).assertIsDisplayed()
    }
}
