package com.webnovel.mobile

import android.os.Build
import android.graphics.Bitmap
import androidx.core.view.WindowCompat
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeUp
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.hasText
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.LargeTest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 原生阅读界面的验收（真机/模拟器上从**应用图标冷启动**开始，不 bindService 走捷径）：
 *
 *   书架（含继续阅读） → 详情（目录/已下载/失败状态） → 原生阅读器（正文渲染）
 *   → 未下载章节的诚实分支（不偷偷联网、不假装有正文） → 目录 → 阅读设置
 *   → 返回详情，按钮由"开始阅读"变为"继续阅读 第 1 章"（证明进度真的写进了引擎）
 *
 * 内容来自合成书（SelfTestBook），因此不依赖外部书源与网络，可重复执行。
 */
@RunWith(AndroidJUnit4::class)
@LargeTest
class ReaderUiAcceptanceTest {

    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()

    private lateinit var book: SelfTestBook
    private var savedPrefs: ReaderPrefs? = null

    private fun ev(line: String) = println("READER_UI_EVIDENCE $line")

    private fun assertChromeSystemBars() {
        rule.runOnIdle {
            val window = rule.activity.window
            val controller = WindowCompat.getInsetsController(window, window.decorView)
            assertTrue("浅色顶栏必须使用深色状态栏图标", controller.isAppearanceLightStatusBars)
            if (Build.VERSION.SDK_INT >= 26) {
                assertTrue("浅色底栏必须使用深色导航栏图标", controller.isAppearanceLightNavigationBars)
            }
        }
    }

    private fun waitText(text: String, timeoutMs: Long = 150_000, substring: Boolean = false) {
        rule.waitUntil(timeoutMs) {
            rule.onAllNodesWithText(text, substring = substring).fetchSemanticsNodes().isNotEmpty()
        }
    }

    private fun clickText(text: String) {
        waitText(text)
        rule.onAllNodesWithText(text)[0].performClick()
    }

    @Before
    fun setUp() {
        assertTrue("Synthetic reader UI fixtures are forbidden on physical devices",
            Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        savedPrefs = ReaderPrefs.load(ctx)
        ReaderPrefs.save(ctx, ReaderPrefs())
        book = SelfTestBook()
        book.create()
        rule.activityRule.scenario.recreate()
        ev("已造自检书 key=${book.bookKey}")
    }

    @After
    fun tearDown() {
        savedPrefs?.let {
            ReaderPrefs.save(InstrumentationRegistry.getInstrumentation().targetContext, it)
        }
        if (!::book.isInitialized) return
        book.cleanup()
        assertFalse("自检书目录未清理干净", book.exists())
        assertEquals("阅读进度里有自检残留", 0, book.progressEntryCount())
        ev("清理完成 残留=${book.progressEntryCount()}")
    }

    @Test
    fun customTypographyPersistsAndReflowsBody() {
        rule.openCachedNovel(SelfTestBook.BOOK_NAME)
        clickText("开始阅读")
        waitText(SelfTestBook.CHAPTER1_BODY_1, substring = true)
        rule.onNodeWithContentDescription("阅读设置").performClick()
        rule.onNodeWithText("详细排版").performScrollTo().performClick()
        fun setSlider(tag: String, value: Float) {
            rule.onNodeWithTag(tag).performScrollTo().performSemanticsAction(
                androidx.compose.ui.semantics.SemanticsActions.SetProgress) { it(value) }
        }
        setSlider("novel_type_gap", 6f)
        setSlider("novel_type_margin", 36f)
        setSlider("novel_type_weight", 700f)
        rule.onNodeWithText("两端对齐").performScrollTo().performClick()
        clickText("关闭")
        val prefs = ReaderPrefs.load(rule.activity)
        assertEquals(6, prefs.paragraphGapQuarters)
        assertEquals(36, prefs.marginDp)
        assertEquals(700, prefs.bodyWeight)
        assertTrue(prefs.justified)
        fun checkBody() {
            waitText(SelfTestBook.CHAPTER1_BODY_1, substring = true)
            val layouts = mutableListOf<androidx.compose.ui.text.TextLayoutResult>()
            rule.onNodeWithText(SelfTestBook.CHAPTER1_BODY_1, substring = true)
                .performSemanticsAction(androidx.compose.ui.semantics.SemanticsActions.GetTextLayoutResult) { it(layouts) }
            val style = layouts.single().layoutInput.style
            assertEquals(700, style.fontWeight?.weight)
            assertEquals(androidx.compose.ui.text.style.TextAlign.Justify, style.textAlign)
        }
        checkBody()
        rule.activityRule.scenario.recreate()
        checkBody()
    }

    @Test
    fun longSingleParagraphResumesInsideTheParagraph() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val directory = File(ctx.filesDir, "runtime/books/" + book.bookKey)
        directory.listFiles().orEmpty().single { it.extension == "cache" }
            .writeText("长段落里的实际阅读位置。".repeat(350))
        rule.openCachedNovel(SelfTestBook.BOOK_NAME)
        clickText("开始阅读")
        waitText("1 / 3")
        fun position(): Int? {
            val node = rule.onAllNodesWithText("1 / 3 · ", substring = true)
                .fetchSemanticsNodes().firstOrNull() ?: return null
            return node.config[SemanticsProperties.Text].first().text.substringAfter(" · ")
                .removeSuffix("%").toIntOrNull()?.takeIf { it in 1..99 }
        }
        rule.onNodeWithTag("novel_chapter_body").performTouchInput { swipeUp() }
        rule.waitUntil(10_000) { position() != null }
        rule.waitForIdle()
        val before = requireNotNull(position())
        rule.onNodeWithContentDescription("返回").performClick()
        clickText("继续阅读 第 1 章")
        rule.waitUntil(10_000) { position()?.let { kotlin.math.abs(it - before) <= 2 } == true }
    }

    @Test
    fun shelfResolvesStableChapterAfterCatalogReorder() {
        val root = File(rule.activity.filesDir, "runtime")
        val dir = File(root, "books/${book.bookKey}")
        val file = File(dir, "_state.json")
        val state = JSONObject(file.readText())
        val old = state.getJSONArray("chapters")
        val url = old.getJSONObject(0).getString("url")
        val progress = File(root, "book_progress.json")
        val records = if (progress.isFile) JSONObject(progress.readText()) else JSONObject()
        records.put(book.bookKey, JSONObject().put("chapter_url", url).put("idx", 1).put("pct", 60))
        progress.writeText(records.toString())
        state.put("chapters", JSONArray().put(old.getJSONObject(1)).put(old.getJSONObject(0)).put(old.getJSONObject(2)))
        file.writeText(state.toString())
        dir.listFiles().orEmpty().single { it.extension == "cache" }.writeText("用于复验章内位置。".repeat(900))
        rule.openCachedNovel(SelfTestBook.BOOK_NAME)
        clickText("继续阅读 第 2 章")
        rule.waitUntil(15_000) {
            val text = rule.onAllNodesWithText("2 / 3 · ", substring = true).fetchSemanticsNodes()
                .firstOrNull()?.config?.get(SemanticsProperties.Text)?.firstOrNull()?.text.orEmpty()
            text.substringAfter(" · ").removeSuffix("%").toIntOrNull() in 57..63
        }
    }

    @Test
    fun leavingMissingChapterKeepsLastReadableChapter() {
        rule.openCachedNovel(SelfTestBook.BOOK_NAME)
        clickText("查看完整目录")
        clickText("开始阅读")
        waitText(SelfTestBook.CHAPTER1_BODY_1, substring = true)
        clickText("下一章")
        waitText("第 2 章尚未下载")
        rule.onNodeWithContentDescription("返回").performClick()
        waitText("继续阅读 第 1 章", timeoutMs = 15_000)
    }

    @Test
    fun shelfToDetailToNativeReader() {
        assertChromeSystemBars()
        // 1) 冷启动落到书架，并列出合成书
        rule.openCachedShelf()
        rule.onNodeWithTag("shelf_cached_list").performScrollToNode(hasText(SelfTestBook.BOOK_NAME))
        waitText(SelfTestBook.BOOK_NAME)
        ev("书架已列出 ${SelfTestBook.BOOK_NAME}")
        rule.onAllNodesWithText(SelfTestBook.BOOK_NAME)[0].assertIsDisplayed()

        // 2) 进入详情：目录统计与失败章节照实标注
        clickText(SelfTestBook.BOOK_NAME)
        clickText("查看完整目录")
        waitText("开始阅读")
        rule.novelInfoNode(hasText("自检 · 共 3 章")).assertIsDisplayed()
        val catalog = rule.onNodeWithTag("book_detail_list")
        for (label in listOf("完整目录 3 章", "已下载 1 章 · 失败 1 章")) {
            catalog.performScrollToNode(hasText(label))
            rule.onNodeWithText(label).assertIsDisplayed()
        }
        ev("详情页：目录统计、失败标注与作者行均可见")

        // 2b) 详情页应提供"从书架删除"入口（点了会弹确认框，本用例不点确认）
        rule.novelTool(hasText("从书架删除")).assertIsDisplayed()
        rule.closeNovelTools()
        ev("详情页含『从书架删除』入口")

        // 3) 进入原生阅读器：渲染第一段正文
        rule.novelInfoNode(hasText("开始阅读")).performClick()
        waitText(SelfTestBook.CHAPTER1_BODY_1, substring = true)

        assertChromeSystemBars()
        rule.onNodeWithText(SelfTestBook.CHAPTER1_BODY_2, substring = true).assertIsDisplayed()
        // 章节名出现在标题栏与正文标题两处（正文里的重复首行已去重），故取第一个节点
        rule.onAllNodesWithText(SelfTestBook.CHAPTER1_NAME, substring = true)[0].assertIsDisplayed()
        ev("阅读器：第 1 章正文两段均渲染")

        // 4) 阅读器骨架在位（原生控件，不是网页）
        rule.onNodeWithText("上一章").assertIsDisplayed()
        // "下一章"在底部栏与正文末尾各有一个，取第一个即可
        rule.onAllNodesWithText("下一章")[0].assertIsDisplayed()
        rule.onNodeWithText("目录").assertIsDisplayed()
        rule.onNodeWithContentDescription("阅读设置").assertIsDisplayed()
        rule.onNodeWithText("1 / 3", substring = true).assertIsDisplayed()

        // 5) 未下载章节：明确提示 + 手动获取入口，不自动联网、不显示空正文
        clickText("下一章")
        waitText("第 2 章尚未下载")
        rule.onNodeWithText("在线获取本章").assertIsDisplayed()
        rule.onNodeWithText(SelfTestBook.CHAPTER1_BODY_1, substring = true).assertDoesNotExist()
        ev("第 2 章：显示未下载分支与在线获取入口")
        clickText("目录")
        clickText("临时翻阅已下载章节")
        clickText(SelfTestBook.CHAPTER1_NAME)
        waitText("回到原处")
        rule.onNodeWithText(SelfTestBook.CHAPTER1_BODY_1, substring = true).assertIsDisplayed()
        clickText("回到原处")
        waitText("第 2 章尚未下载")
        rule.onNodeWithText("上一章", substring = false).performClick()   // 回到第 1 章
        waitText(SelfTestBook.CHAPTER1_BODY_1, substring = true)

        // 6) 目录覆盖层：列出全部章节并标注状态
        clickText("目录")
        waitText("目录（3 章）")
        // 阅读器正文列表仍在覆盖层之下，故按 testTag 指定目录列表
        rule.onNodeWithTag("toc_list")
            .performScrollToNode(hasText(SelfTestBook.CHAPTER3_NAME, substring = true))
        rule.onNodeWithText(SelfTestBook.CHAPTER3_NAME, substring = true).assertIsDisplayed()
        ev("目录覆盖层：含第 3 章")
        clickText("关闭")

        // 7) 阅读设置：字号/行距/主题，且立即生效不崩溃
        rule.onNodeWithContentDescription("阅读设置").performClick()
        waitText("阅读设置")
        rule.onNodeWithText("字号", substring = true).assertIsDisplayed()
        rule.onNodeWithText("行距", substring = true).assertIsDisplayed()
        clickText("夜间")
        rule.onNodeWithText("阅读设置").assertIsDisplayed()   // 切主题后仍在设置页
        ev("阅读设置：字号/行距/主题可见，切换到夜间正常")
        clickText("关闭")
        waitText(SelfTestBook.CHAPTER1_BODY_1, substring = true)
        rule.waitUntil(5_000) {
            rule.onAllNodesWithText("阅读设置").fetchSemanticsNodes().isEmpty()
        }
        // 夜间只改变正文，外壳仍为浅色：系统图标不可错误切回白色。
        assertChromeSystemBars()
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        instrumentation.uiAutomation.waitForIdle(250, 5_000)
        val screenshot = instrumentation.uiAutomation.takeScreenshot()
        checkNotNull(screenshot)
        File(rule.activity.cacheDir, "reader-system-bars-night.png").outputStream().use {
            screenshot.compress(Bitmap.CompressFormat.PNG, 100, it)
        }
        screenshot.recycle()

        // 8) 返回详情：进度已写入引擎 → 按钮变为"继续阅读 第 1 章"
        rule.onNodeWithContentDescription("返回").performClick()
        waitText("继续阅读 第 1 章", timeoutMs = 20_000)
        ev("返回详情：按钮已变为『继续阅读 第 1 章』（进度已落库）")

        // 完整目录返回原本地目录，再返回书架核对实际落点。
        clickText("← 返回")
        waitText("本地目录 · 1 章")
        clickText("← 返回")
        waitText(SelfTestBook.BOOK_NAME)
        // 该书同时出现在"继续阅读"与"小说"分区，故取第一个匹配
        rule.onAllNodesWithText("读到 ${SelfTestBook.CHAPTER1_NAME}", substring = true)[0]
            .assertIsDisplayed()
        ev("书架：显示读到 ${SelfTestBook.CHAPTER1_NAME}")
    }
}
