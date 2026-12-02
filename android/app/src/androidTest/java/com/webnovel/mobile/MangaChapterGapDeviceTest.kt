package com.webnovel.mobile

import android.graphics.Bitmap
import android.view.KeyEvent
import androidx.activity.compose.setContent
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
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

class MangaChapterGapDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = ui.activity.applicationContext
    private lateinit var book: SelfTestComic
    private lateinit var gateway: EngineGateway
    private lateinit var manga: File
    private val key get() = "${book.sourceKey}:${book.comicIdValue}"
    private val history get() = File(manga, "_history.json")
    private val title = hasText("跨话前确认")

    @Before fun prepare() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        gateway = EngineGateway(ctx)
        check(runBlocking { gateway.connect() } is EngineState.Ready)
        manga = File(ctx.filesDir, "runtime/manga")
    }
    @After fun finish() {
        val context = ctx
        ui.activityRule.scenario.close()
        if (::book.isInitialized) {
            ReadingPages(context).close(ActivityBook.manga(book.sourceKey, book.comicIdValue))
            book.cleanup()
        }
        if (::gateway.isInitialized) gateway.close()
    }
    private fun node(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 25_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }
    private fun seed(names: List<String>, available: List<String> = names, partial: Boolean = false,
                     groups: Map<String, String> = emptyMap(), source: String = "mangadex") {
        book = SelfTestComic(source = source).also { it.create() }
        val dir = File(manga, "downloads/${book.sourceKey}/${book.comicIdValue}")
        dir.listFiles().orEmpty().filter { it.isDirectory }.forEach { it.deleteRecursively() }
        val rows = JSONArray()
        for ((i, id) in names.withIndex()) {
            val group = groups[id] ?: "第一卷"
            val name = when (id) {
                "extra" -> "番外"
                "restart" -> "第1话"
                else -> "第${id}话"
            }
            val row = JSONObject().put("id", id).put("name", name).put("group", group)
            if (source == "mangadex") {
                row.put("release", JSONObject().put("chapter", if (id == "extra") "" else id)
                    .put("volume", if (group == "第一卷") "1" else "2")
                    .put("language", "zh").put("groups", JSONArray()).put("published_at", ""))
            }
            rows.put(row)
            if (id in available) File(dir, id).apply { mkdirs() }.resolve("0000.jpg").writeBytes(SelfTestComic.makeJpeg(i))
        }
        val manifest = File(dir, "_info.json")
        val data = JSONObject(manifest.readText()).put("chapters", rows)
        manifest.writeText(data.toString())
        if (partial) data.put("warning", "来源仅返回部分章节")
        val cache = File(manga, "_cache/${book.sourceKey}/${book.comicIdValue}/_info_full.json")
        cache.writeText(JSONObject().put("ts", System.currentTimeMillis()/1000.0).put("data", data).toString())
    }
    private fun shelf(full: Boolean) {
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        node(hasTestTag("manga_cached:$key")).performClick()
        if (full) node(hasText("查看完整目录")).performClick()
        node(hasText(if (full) "完整目录" else "本地目录"))
    }
    private fun at(id: String) {
        ui.waitUntil("打开 $id 并持久保存进度", 25_000) {
            runCatching { JSONObject(history.readText()).getJSONObject(key).getString("chapter_id") == id }
                .getOrDefault(false)
        }
        node(hasTestTag("manga_pages"))
    }
    private fun unread13() {
        val record = JSONObject(history.readText()).getJSONObject(key)
        assertEquals("10", record.getString("chapter_id"))
        val ids = record.getJSONArray("read_chapter_ids")
        assertFalse((0 until ids.length()).any { ids.getString(it) == "13" })
    }
    private fun tail() {
        val next = hasText("下一话") and hasAnyAncestor(hasTestTag("manga_pages"))
        node(hasTestTag("manga_pages")).performScrollToNode(hasText("下一话"))
        node(next).performClick()
    }
    private fun keyNext() = ControllerInput.press(KeyEvent.KEYCODE_BUTTON_R1)
    private fun screenshot() {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        automation.waitForIdle(300, 5_000)
        val picture = automation.takeScreenshot()
        try {
            File(ctx.cacheDir, "gap-143.png").outputStream().use { picture.compress(Bitmap.CompressFormat.PNG,100,it) }
        } finally { picture.recycle() }
    }

    @Test fun localTailCancelShortcutAndFullCatalog() {
        seed(listOf("9","10","11","12","13","13.5","extra"), listOf("10","13"))
        shelf(false)
        node(hasTestTag("detail_chapter:10")).performClick()
        at("10")
        ui.waitUntil("阅读窗口已取得焦点", 5_000) { ui.activity.hasWindowFocus() }
        InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(KeyEvent.KEYCODE_MOVE_END)
        node(title)
        node(hasText("本地目录只列出可读章节。可能缺少第 11–12 话", substring = true))
        screenshot()
        node(hasText("取消")).performClick()
        unread13()
        tail()
        node(title)
        node(hasText("查看完整目录") and hasAnyAncestor(isDialog())).performClick()
        node(hasText("完整目录"))
        node(hasTestTag("manga_detail_list")).performScrollToNode(hasTestTag("detail_chapter:11"))
        node(hasTestTag("detail_chapter:11")).assertExists()
        unread13()
    }

    @Test fun completeCatalogCancelThenAcceptAndReadSpecials() = verifySourceGap(false)
    @Test fun incompleteCatalogCancelThenAcceptAndReadSpecials() = verifySourceGap(true)

    private fun verifySourceGap(partial: Boolean) {
        seed(listOf("9","10","13","13.5","extra"), partial = partial)
        shelf(true)
        node(hasTestTag("detail_chapter:10")).performScrollTo().performClick()
        at("10")
        tail()
        val reason = if (partial) "来源目录可能不完整" else "当前目录的话号不连续"
        node(hasText(reason + "。可能缺少第 11–12 话", substring = true))
        node(hasText("取消")).performClick()
        unread13()
        tail()
        node(hasText("继续阅读") and hasAnyAncestor(isDialog())).performClick()
        at("13")
        tail()
        at("13.5")
        tail()
        at("extra")
    }

    @Test fun filteredEntryUsesOriginalOrderAndVolumeRestart() {
        seed(listOf("10","11","12","13","19"), groups = mapOf("19" to "第二卷"))
        shelf(true)
        node(hasTestTag("open_chapter_finder")).performClick()
        node(hasSetTextAction()).performTextInput("第10话")
        node(hasText("翻到下一话时沿用原目录顺序", substring = true))
        ui.onNodeWithTag("find_chapter_11").assertDoesNotExist()
        node(hasTestTag("find_chapter_10")).performClick()
        at("10")
        for (id in listOf("11","12","13","19")) { tail(); at(id) }
    }

    @Test fun fileOnlyReviewIncludesUndownloadedRecordsWithoutNavigating() {
        seed(listOf("10","11","12","13","restart"), listOf("10","13","restart"),
            groups = mapOf("restart" to "第二卷"), source = "local_cbz")
        val original = history.takeIf { it.exists() }?.readBytes()
        val loader = ImageLoader.Builder(ctx).build()
        try {
            ui.activityRule.scenario.onActivity { activity -> activity.setContent {
                OfflineMangaReaderScreen(book.sourceKey, book.comicIdValue, loader, startChapterId = "10") {}
            } }
            node(hasText("第10话 · 1/3"))
            keyNext()
            node(title)
            node(hasText("查看完整目录")).performClick()
            node(hasText("完整目录 · 本机记录"))
            node(hasText("第11话 · 未下载"))
            node(hasText("第12话 · 未下载"))
            node(hasText("关闭")).performClick()
            node(hasText("第10话 · 1/3"))
            keyNext()
            node(hasText("继续阅读")).performClick()
            node(hasText("第13话 · 2/3"))
            keyNext()
            node(hasText("第1话 · 3/3"))
            assertArrayEquals(original, history.takeIf { it.exists() }?.readBytes())
        } finally { loader.shutdown() }
    }
}
