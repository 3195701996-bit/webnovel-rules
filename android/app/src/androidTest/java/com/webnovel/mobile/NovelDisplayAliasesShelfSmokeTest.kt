package com.webnovel.mobile

import android.content.Context
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Rule
import org.junit.Test
import org.junit.rules.ExternalResource
import org.junit.rules.RuleChain
import org.junit.runner.RunWith
import java.io.File
import java.util.UUID

@RunWith(AndroidJUnit4::class)
class NovelDisplayAliasesShelfSmokeTest {
    private val ui = createAndroidComposeRule<MainActivity>()
    private val id = UUID.randomUUID().toString()
    private val key = "alias-shelf-$id"
    private val title = "潮位测量交接簿 ${id.take(8)}"
    private val chapter = "Lin.Q at benchmark B7"
    private val readerChapter = "𠮷航📐 at benchmark B7"
    private val url = "urn:survey:benchmark:B7"
    private val source = "Surveyor Lin.Q rechecked benchmark B7 before the tide turned."
    private val displayed = "Surveyor 𠮷航📐 rechecked benchmark B7 before the tide turned."
    private val raw = "$chapter\n\n$source"
    private val app get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val directory get() = File(app.filesDir, "runtime/books/$key")
    private val cache get() = File(directory, SelfTestBook.cacheKeyOf(url) + ".cache")
    private val manifest get() = File(directory, "_state.json")

    // The real shelf's first scan sees the fixture. Its Activity exits before cleanup runs.
    private val survey = object : ExternalResource() {
        override fun before() {
            check(directory.mkdirs())
            val state = JSONObject().put("book", JSONObject().put("name", title).put("author", "北岸成年测量班"))
                .put("chapters", JSONArray().put(JSONObject().put("name", chapter).put("url", url)))
                .put("completed", JSONArray().put(url))
            cache.writeText(raw)
            manifest.writeText(state.toString())
        }

        override fun after() {
            val preferences = app.getSharedPreferences("novel_display_aliases", Context.MODE_PRIVATE)
            preferences.edit().remove(key).commit()
            val fixture = SelfTestBook(key)
            fixture.cleanupFixtureOnly()
            assertFalse(directory.exists())
            assertFalse(preferences.contains(key))
            assertEquals(0, fixture.progressEntryCount())
        }
    }
    @get:Rule val launch: RuleChain = RuleChain.outerRule(survey).around(ui)

    private fun waitFor(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }

    @Test fun cachedShelfOpensDetailsAndReaderEditorChangesVisibleParagraph() {
        val originalManifest = manifest.readBytes()
        ui.openCachedShelf()
        val shelf = hasTestTag("shelf_cached_list")
        val row = hasText(title) and hasClickAction()
        waitFor(shelf).performScrollToNode(row)
        ui.onNode(row and hasAnyAncestor(shelf)).assertIsDisplayed().performClick()

        val details = hasTestTag("book_detail_list")
        waitFor(details).performScrollToNode(hasText(title))
        ui.onNode(hasText(title) and hasAnyAncestor(details)).assertIsDisplayed()
        val start = hasText("开始阅读") and hasClickAction()
        ui.onNode(details).performScrollToNode(start)
        ui.onNode(start and hasAnyAncestor(details)).performClick()
        val body = hasAnyAncestor(hasTestTag("novel_chapter_body"))
        waitFor(hasText(source) and body).assertIsDisplayed()
        val appBarTitle = hasTestTag("novel_reader_title")
        waitFor(appBarTitle and hasText(chapter)).assertIsDisplayed()

        ui.onNodeWithContentDescription("阅读设置").performClick()
        waitFor(hasTestTag("novel_alias_editor")).performScrollTo().performClick()
        waitFor(hasTestTag("novel_alias_rows")).performScrollToNode(hasTestTag("novel_alias_source"))
        ui.onNodeWithTag("novel_alias_source").performScrollTo().performTextReplacement("Lin.Q")
        ui.onNodeWithTag("novel_alias_display").performScrollTo().performTextReplacement("𠮷航📐")
        ui.onNodeWithTag("novel_alias_save").performClick()
        waitFor(hasText("关闭") and hasClickAction()).performClick()

        waitFor(hasText(displayed) and body).assertIsDisplayed()
        waitFor(appBarTitle and hasText(readerChapter)).assertIsDisplayed()
        waitFor(hasText(readerChapter) and body).assertIsDisplayed()
        ui.onNode(hasText(source) and body).assertDoesNotExist()
        assertArrayEquals(raw.toByteArray(), cache.readBytes())
        ui.onNodeWithContentDescription("返回").performClick()
        val catalogRow = hasText(chapter) and hasClickAction()
        waitFor(details).performScrollToNode(catalogRow)
        ui.onNode(catalogRow and hasAnyAncestor(details)).assertIsDisplayed()
        ui.onNode(hasText(readerChapter) and hasAnyAncestor(details)).assertDoesNotExist()
        assertArrayEquals(originalManifest, manifest.readBytes())
    }
}
