package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.content.SharedPreferences
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.filters.SdkSuppress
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

@SdkSuppress(minSdkVersion = 36)
class ShortChapterShelfUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val runId = UUID.randomUUID().toString()
    private val key = "survey_$runId"
    private val title = "航道断面测量手册-$runId"
    private val prefsName = "short_chapter_test_$runId"
    private lateinit var gateway: EngineGateway
    private lateinit var context: Context
    private lateinit var shelfContext: Context
    private lateinit var directory: File
    private var isolatedFiles: File? = null
    private var ownedEngineBook = false
    private var enginePort: Int? = null
    private var claimedCheck: String? = null

    private data class Entry(val name: String, val url: String, val text: String, val missingPlate: String? = null)

    @Before fun setUp() {
        assertEquals("仅在测试模拟器运行", "1", Shell.run("getprop ro.kernel.qemu").trim())
        context = ui.activity.applicationContext
        gateway = EngineGateway(context)
    }

    @After fun cleanup() {
        try {
            ui.activityRule.scenario.close()
        } finally {
            claimedCheck?.let { MangaFavoriteStartupCheck.release(it) }
            if (::gateway.isInitialized) gateway.close()
            if (ownedEngineBook) SelfTestBook(key).cleanupFixtureOnly()
            isolatedFiles?.deleteRecursively()
            if (::context.isInitialized) context.deleteSharedPreferences(prefsName)
        }
    }

    private fun entry(number: Int, name: String, text: String) = Entry(name,
        "https://survey.invalid/测区/$runId?line=$number&revision=一次+校核#基准", text)

    private fun cache(e: Entry) = File(directory, OfflineStore.cacheKeyOf(e.url) + ".cache")

    private fun catalog(entries: List<Entry>) {
        val rows = JSONArray()
        entries.forEach { entry ->
            val row = JSONObject().put("name", entry.name).put("url", entry.url)
            entry.missingPlate?.let { row.put("unavailable_images", JSONArray().put(it)) }
            rows.put(row)
        }
        val state = JSONObject().put("book", JSONObject().put("name", title).put("author", "水道测绘组")
            .put("source_uid", "survey").put("book_url", "https://survey.invalid/$runId"))
            .put("chapters", rows).put("completed", JSONArray(entries.map { it.url }))
        val tmp = File(directory, "_state.tmp")
        tmp.writeText(state.toString())
        check(tmp.renameTo(File(directory, "_state.json")))
    }

    private fun seed(files: File, entries: List<Entry>) {
        directory = File(files, "runtime/books/$key")
        check(directory.mkdirs())
        if (isolatedFiles == null) ownedEngineBook = true
        entries.forEach { cache(it).writeText(it.name + "\n\n" + it.text) }
        catalog(entries)
    }

    private fun openShell(state: EngineState, files: File) {
        enginePort = (state as? EngineState.Ready)?.endpoint?.port
        shelfContext = object : ContextWrapper(ui.activity) {
            override fun getFilesDir() = files
            override fun getSharedPreferences(name: String, mode: Int): SharedPreferences =
                super.getSharedPreferences(if (name == "novel_reading_pace") prefsName else name, mode)
        }
        ui.setContent {
            CompositionLocalProvider(LocalContext provides shelfContext) {
                MaterialTheme { AppShell(gateway, state, "", {}) }
            }
        }
    }

    private fun failure(message: String, cause: Throwable? = null): AssertionError {
        val tree = ui.onAllNodes(isRoot()).printToString(maxDepth = 16)
        val books = enginePort?.let { port ->
            val reply = runBlocking { gateway.httpText(port, "/api/books") }
            val rows = EngineData.novels(reply.body)
            "GET /api/books HTTP ${reply.code}, books=${rows.size}, fixture=${rows.any { it.key == key }}"
        } ?: "离线书架"
        return AssertionError("$message\n$key, _state.json=${File(directory, "_state.json").isFile}, $books\n$tree", cause)
    }

    private fun find(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        try {
            ui.waitUntil(60_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        } catch (timeout: ComposeTimeoutException) {
            throw failure("未找到 $matcher", timeout)
        }
        return ui.onNode(matcher)
    }

    private fun click(label: String) = find(hasText(label) and hasClickAction()).performClick()

    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }

    private fun findOnPages(entry: Entry, chapterIndex: Int): SemanticsNodeInteraction {
        val list = hasTestTag("short_chapter_results")
        val itemKey = "${key.length}:$key${entry.url}"
        val target = hasText(entry.name) and hasText("$title · 第 $chapterIndex 章", substring = true) and hasAnyAncestor(list)
        while (true) {
            val results = find(list)
            val indexForKey = results.fetchSemanticsNode().config[SemanticsProperties.IndexForKey]
            if (ui.runOnIdle { indexForKey(itemKey) } >= 0) {
                results.performScrollToKey(itemKey)
                return find(target).assertIsDisplayed()
            }
            val next = hasText("下一页") and hasClickAction() and isEnabled()
            if (ui.onAllNodes(next).fetchSemanticsNodes().isEmpty()) throw failure("全部结果中未找到 $target")
            ui.onNode(next).performClick()
        }
    }

    @Test fun cachedShelfReadsMovedUrlsAndRejectsStaleBudgetsAndMissingFiles() {
        val heading = "断面闭合差复核"
        val wrong = entry(1, heading, "南岸起算点采用独立高程基准。")
        val target = entry(2, heading, "北岸校核点的高程来自二等水准网。").copy(missingPlate = "基准图缺失")
        val ready = runBlocking { gateway.connect() } as EngineState.Ready
        seed(context.filesDir, listOf(wrong, target))
        // Older caches can repeat the title. Only the 600 body characters consume the two-minute budget.
        val extra = "测".repeat(600 - target.text.count(Char::isLetter))
        cache(target).writeText(listOf(heading, heading, requireNotNull(target.missingPlate), target.text, extra)
            .joinToString("\n\n"))
        if (MangaFavoriteStartupCheck.claim(ready.endpoint.instanceId)) claimedCheck = ready.endpoint.instanceId
        openShell(ready, context.filesDir)
        find(hasTestTag("shelf_tab_1")).performClick()
        val cachedList = hasTestTag("shelf_cached_list")
        val entryButton = hasTestTag("open_short_chapters")
        find(cachedList).performScrollToNode(entryButton)
        find(entryButton and hasAnyAncestor(cachedList)).performClick()
        click("2 分钟")

        val stale = findOnPages(target, 2)
        catalog(listOf(target, wrong))
        stale.performClick()
        find(hasText(target.text) and hasAnyAncestor(hasTestTag("novel_chapter_body"))).assertIsDisplayed()
        ui.onNodeWithText(wrong.text).assertDoesNotExist()

        back()
        find(hasText("2 分钟")).assertIsSelected()
        val progress = runBlocking {
            gateway.httpText(ready.endpoint.port, bookPath(key, "/progress")).shelfResponse()
        }
        assertEquals(1, progress.getInt("idx"))
        assertEquals(target.url, progress.getString("chapter_url"))
        val moved = findOnPages(target, 1)
        // Both current speeds are needed to reject this revision: 150/150 + 51/50 > 2 minutes.
        NovelReadingPace(150, 50).save(shelfContext)
        cache(target).writeText(heading + "\n\n" + "测".repeat(150) + "\n" + "datum ".repeat(51))
        moved.performClick()
        find(hasTestTag("short_chapter_unavailable")).assertIsDisplayed()
        ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
        ui.onNodeWithText("在线获取本章").assertDoesNotExist()
        back()
        val remaining = findOnPages(wrong, 2)
        check(cache(wrong).delete())
        remaining.performClick()
        find(hasTestTag("short_chapter_unavailable")).assertIsDisplayed()
        ui.onNodeWithText(wrong.text).assertDoesNotExist()
        ui.onNodeWithText("在线获取本章").assertDoesNotExist()
        assertFalse(cache(wrong).exists())
    }

    @Test fun failedEngineFiltersByMinutesAndPaceAndRestoresTheSecondPageAfterReading() {
        val files = File(context.cacheDir, "short-chapter-$runId").also { isolatedFiles = it }
        val quick = (1..30).map { entry(it, "测线记录 $it", "控制点复测完成。") }
        val marker = "东岸闭合差已复核"
        val two = entry(31, "跨河水准校核", marker + "\n" + "测".repeat(600 - marker.length))
        val over = entry(32, "跨河水准复算", "测".repeat(601))
        val five = entry(33, "岸线测绘", "测".repeat(1500))
        val twenty = entry(34, "控制网复测报告", "测".repeat(6000))
        val english = entry(35, "坐标基准核查记录", "datum ".repeat(650))
        val all = quick + listOf(two, over, five, twenty, english)
        seed(files, all)
        openShell(EngineState.Failed("离线验收", "引擎未就绪"), files)
        find(hasTestTag("open_short_chapters")).performClick()
        find(hasText("预计 5 分钟内 · 共 34 章"))
        click("20 分钟")
        find(hasText("预计 20 分钟内 · 共 35 章"))
        click("2 分钟")
        find(hasText("预计 2 分钟内 · 共 31 章"))
        click("下一页")
        val row = find(hasText(two.name) and hasClickAction())
        catalog(listOf(two) + quick + listOf(over, five, twenty, english))
        row.performClick()
        find(hasText(marker) and hasAnyAncestor(hasTestTag("offline_novel_body"))).assertIsDisplayed()
        back()
        find(hasText("第 2 / 2 页")).assertIsDisplayed()
        find(hasText(two.name)).assertIsDisplayed()

        click("自定时长")
        val field = find(hasTestTag("short_chapter_minutes"))
        for (invalid in listOf("0", "1441", "2.5")) {
            field.performTextReplacement(invalid)
            ui.onNodeWithText("应用").assertIsNotEnabled()
        }
        field.performTextReplacement("3")
        click("应用")
        find(hasText("预计 3 分钟内 · 共 32 章"))
        find(hasText("第 1 / 2 页")).assertIsDisplayed()
        click("下一页")
        find(hasText("$title · 第 32 章 · 约 3 分钟")).assertIsDisplayed()
        click("阅读速度")
        find(hasTestTag("reading_cjk_cpm")).performTextReplacement("49")
        ui.onNodeWithText("保存速度").assertIsNotEnabled()
        find(hasTestTag("reading_cjk_cpm")).performTextReplacement("150")
        find(hasTestTag("reading_wpm")).performTextReplacement("1501")
        ui.onNodeWithText("保存速度").assertIsNotEnabled()
        find(hasTestTag("reading_wpm")).performTextReplacement("250")
        find(hasText("保存速度")).performScrollTo().performClick()
        find(hasText("预计 3 分钟内 · 共 31 章"))
        click("下一页")
        val last = find(hasText(english.name) and hasClickAction())
        last.assertIsDisplayed()
        assertEquals(250, context.getSharedPreferences(prefsName, Context.MODE_PRIVATE).getInt("wpm", -1))
        check(cache(english).delete())
        last.performClick()
        find(hasText("返回筛选")).performClick()
        find(hasText("预计 3 分钟内 · 共 30 章")).assertIsDisplayed()
        ui.onNodeWithText("下一页").assertDoesNotExist()
    }
}
