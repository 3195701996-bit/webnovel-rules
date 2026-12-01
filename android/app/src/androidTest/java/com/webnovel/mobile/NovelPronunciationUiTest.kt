package com.webnovel.mobile

import android.net.Uri
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID

class NovelPronunciationUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val book = SelfTestBook("pronunciation124-" + UUID.randomUUID())
    private val original = "单先生看见山。"
    private val displayed = "小舟看見山。"
    private val spoken = "The sailor found the mountain."
    private val library get() = SpeechLibrary(ctx, book.bookKey)

    private fun wait(m: SemanticsMatcher) {
        try {
            ui.waitUntil(25_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        } catch (e: ComposeTimeoutException) {
            throw AssertionError("Missing ${m.description}\n" + ui.onAllNodes(isRoot()).printToString(), e)
        }
    }

    private fun click(text: String) {
        val matcher = hasText(text) and hasClickAction() and isEnabled()
        wait(matcher)
        ui.onAllNodes(matcher)[0].performClick()
    }

    private fun rule(source: String, spoken: String) {
        click("添加读法")
        ui.onNodeWithTag("pronunciation_source").performTextReplacement(source)
        ui.onNodeWithTag("pronunciation_spoken").performTextReplacement(spoken)
        click("保存读法")
    }

    @Test fun displayedWordsAreSpokenButPreviewSearchExportAndResumeKeepOriginal() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val oldMode = ReaderPrefs.novelHanMode(ctx)
        val aliasPrefs = ctx.getSharedPreferences("novel_display_aliases", 0)
        val store = PronunciationStore(ctx)
        val gateway = EngineGateway(ctx)
        val file = File.createTempFile("pronunciation124-", ".txt", ctx.cacheDir)
        try {
            book.create()
            val dir = File(ctx.filesDir, "runtime/books/${book.bookKey}")
            val url = JSONObject(dir.resolve("_state.json").readText()).getJSONArray("chapters").getJSONObject(0).getString("url")
            val cache = dir.resolve(SelfTestBook.cacheKeyOf(url) + ".cache")
            val source = SelfTestBook.CHAPTER1_NAME + "\n\n" + original
            cache.writeText(source)
            NovelAliasSettings(aliasPrefs, book.bookKey).save(NovelAliases(true, listOf(NovelAlias("单先生", "小舟"))))
            ReaderPrefs.setNovelHanMode(ctx, NovelHanMode.Traditional)
            ui.activityRule.scenario.recreate()
            ui.openCachedShelf()
            click(SelfTestBook.BOOK_NAME)
            click("开始阅读")
            wait(hasText(displayed))
            click("朗读")
            click("本书发音")
            rule("小舟", "short")
            rule(displayed, spoken)
            wait(hasText("将读作：$spoken"))
            click("试听例句")
            wait(hasTestTag("pronunciation_status") and hasText("试听结束"))
            assertNull(library.position())
            click("返回朗读")
            click("开始朗读")
            wait(hasText("本章朗读结束"))
            val position = requireNotNull(library.position())
            val catalog = library.catalog()
            val chapter = requireNotNull(catalog.read(library.row(catalog, url))).chapter
            position.verify(catalog.speechEdition, chapter, listOf(original), emptySet())
            assertEquals(0, position.paragraph)
            click("本书发音")
            click("试听例句")
            wait(hasText("试听结束"))
            assertEquals(position, library.position())
            click("返回朗读")
            click("关闭朗读")
            wait(hasText(displayed))

            val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            fun results(q: String) = runBlocking {
                gateway.httpText(ep.port, bookPath(book.bookKey, "/text-search?q=${Uri.encode(q)}")).parsed().getJSONArray("items")
            }
            val hits = results("单先生")
            assertEquals(1, hits.length())
            assertEquals("单先生", hits.getJSONObject(0).getString("quote"))
            assertEquals(0, results("sailor").length())
            val export = runBlocking { Export.streamToUri(ctx, ep.port, ep.token, bookPath(book.bookKey, "/txt"), Uri.fromFile(file)) }
            assertNull(export.warning)
            assertEquals(SelfTestBook.CHAPTER1_NAME + "\n" + original, file.readText())
            assertEquals(source, cache.readText())

            click("朗读")
            click("本书发音")
            wait(hasText("将读作：$spoken"))
            val toggle = hasContentDescription("启用读法 $displayed")
            val edit = hasContentDescription("编辑读法 $displayed")
            ui.onNodeWithTag("pronunciation_list").performScrollToNode(toggle)
            ui.onNode(toggle).performClick()
            assertFalse(PronunciationStore(ctx).read(book.bookKey).rules.last().enabled)
            ui.onNode(edit).performClick()
            ui.onNodeWithTag("pronunciation_spoken").performTextReplacement("Mountain.")
            click("保存读法")
            ui.onNodeWithTag("pronunciation_list").performScrollToNode(toggle)
            ui.onNode(toggle).performClick()
            assertEquals(Pronunciation(displayed, "Mountain."), PronunciationStore(ctx).read(book.bookKey).rules.last())
            ui.onNode(edit).performClick()
            click("移除这条读法")
            ui.onNodeWithTag("pronunciation_list").performScrollToIndex(0)
            wait(hasText("将读作：short看見山。"))
            click("启用本书发音规则")
            wait(hasText("将读作：$displayed"))
            click("返回朗读")
            click("关闭朗读")
            click("朗读")
            click("本书发音")
            wait(hasText("将读作：$displayed"))
            assertFalse(store.read(book.bookKey).enabled)
            click("启用本书发音规则")
            wait(hasText("将读作：short看見山。"))
            assertEquals(listOf(Pronunciation("小舟", "short")), store.read(book.bookKey).rules)
            assertTrue(store.read(book.bookKey + "-other").rules.isEmpty())
        } finally {
            gateway.close()
            ui.activityRule.scenario.close()
            file.delete()
            if (book.exists()) book.cleanupFixtureOnly()
            store.save(book.bookKey, NovelPronunciations())
            aliasPrefs.edit().remove(book.bookKey).apply()
            ctx.getSharedPreferences("novel_speech", 0).edit().remove("place:${book.bookKey}").apply()
            ReaderPrefs.setNovelHanMode(ctx, oldMode)
        }
    }
}
