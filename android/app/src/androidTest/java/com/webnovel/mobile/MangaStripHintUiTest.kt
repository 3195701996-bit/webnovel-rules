package com.webnovel.mobile

import android.content.Context
import android.content.res.Configuration
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import coil.ImageLoader
import java.util.concurrent.CopyOnWriteArrayList
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test

class MangaStripHintUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val ctx get() = ui.activity.applicationContext
    private val store get() = ctx.getSharedPreferences("reader_prefs", Context.MODE_PRIVATE)
    private lateinit var fixture: MangaPrefetchFixture
    private lateinit var restore: () -> Unit
    private lateinit var loader: ImageLoader
    private val visit = mutableIntStateOf(0)
    private var entryPage = 1
    private val positions = CopyOnWriteArrayList<String>()
    private val offer get() = ui.onNodeWithText("本次连续阅读")

    @Before fun setup() {
        assertEquals("1", ProcessBuilder("getprop", "ro.kernel.qemu").start()
            .inputStream.bufferedReader().use { it.readText().trim() })
        val prefs = ReaderPrefs.load(ctx)
        val tall = SelfTestComic.makeJpeg(1, 180, 900)
        fixture = MangaPrefetchFixture { tall }
        val direction = ReaderPrefs.bookDirection(ctx, fixture.source, fixture.book)
        val keys = listOf("manga_strip_auto", "strip_paged:${fixture.source}:${fixture.book}",
            "strip_geometry:${fixture.source}:${fixture.book}")
        val old = store.all
        store.edit().apply { keys.forEach { remove(it) } }.commit()
        restore = {
            store.edit().apply {
                for (key in keys) {
                    when (val value = old[key]) {
                        is Boolean -> putBoolean(key, value)
                        is String -> putString(key, value)
                        else -> remove(key)
                    }
                }
            }.commit()
            ReaderPrefs.save(ctx, prefs)
            ReaderPrefs.setBookDirection(ctx, fixture.source, fixture.book, direction)
        }
        ReaderPrefs.setBookDirection(ctx, fixture.source, fixture.book, "auto")
        ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = true, wideSpreads = false, mangaPrefetchPages = 0))
        loader = ImageLoader.Builder(ctx).diskCache(null).build()
    }

    @After fun teardown() {
        if (::fixture.isInitialized) {
            fixture.close()
            loader.shutdown()
            restore()
        }
    }

    private fun open(tags: List<String> = emptyList(), page: Int = 1, wide: Boolean = false) {
        entryPage = page
        val gateway = object : EngineGateway(ctx) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                val result = super.httpText(port, path, auth)
                if (path.substringBefore('?') != fixture.root) return result
                return HttpText(200, JSONObject(result.body).put("tags", JSONArray(tags)).toString())
            }
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                if (path == "/api/manga/history") positions.add(JSONObject(json!!).getString("pos"))
                return super.httpPost(port, path, json, auth)
            }
        }
        ui.setContent {
            MaterialTheme {
                val config = Configuration(LocalConfiguration.current)
                if (wide) config.screenWidthDp = 800
                CompositionLocalProvider(LocalConfiguration provides config) {
                    key(visit.intValue) {
                        MangaReaderScreen(gateway, fixture.endpoint, fixture.source, fixture.book, 0, entryPage,
                            loader, {}, localCatalog = true)
                    }
                }
            }
        }
    }

    private fun waitPage(slot: Int) = ui.waitUntil(10000) {
        ui.onAllNodesWithContentDescription("第 ${slot} 页", useUnmergedTree = true).fetchSemanticsNodes().isNotEmpty()
    }

    private fun waitOffer() = ui.waitUntil(10000) {
        ui.onAllNodesWithText("本次连续阅读").fetchSemanticsNodes().isNotEmpty()
    }

    @Test fun asksAfterThreeDisplayedBodyPages() {
        open()
        for (page in 1..4) {
            if (page > 1) ui.onNodeWithTag("manga_pager").performScrollToIndex(page - 1)
            ui.waitUntil(10000) { page in fixture.imagePages("a") }
            waitPage(page)
            if (page < 4) offer.assertDoesNotExist()
        }
        waitOffer()
        assertEquals(setOf(1, 2, 3, 4), fixture.imagePages("a").toSet())
        ui.onNodeWithText("保持翻页").performClick()
        offer.assertDoesNotExist()
        ui.onNodeWithTag("manga_pager").assertExists()
        assertEquals(1, fixture.manifests("a").size)
    }

    @Test fun acceptsTaggedSparsePageAfterDecodeAndKeepsOriginal() {
        fixture.holdPage = 7
        fixture.sparse = true
        open(listOf("Long Strip"), page = 7)
        ui.waitUntil(10000) { 7 in fixture.imagePages("a") }
        offer.assertDoesNotExist()
        assertEquals(listOf(7), fixture.imagePages("a"))
        fixture.releasePage.countDown()
        waitOffer()
        offer.performClick()
        ui.onNodeWithTag("manga_pages").assertExists()
        ui.waitUntil(5000) { positions.size >= 2 }
        assertEquals(setOf("A P7"), positions.toSet())
        assertTrue(ReaderPrefs.load(ctx).horizontalPaging)
        assertEquals(1, fixture.manifests("a").size)
        ui.onNodeWithTag("manga_pages").performTouchInput { click(center) }
        ui.waitUntil(5000) { ui.onAllNodesWithText("翻页").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithText("翻页").performClick()
        ui.onNodeWithTag("manga_pager").assertExists()
        offer.assertDoesNotExist()
    }

    @Test fun bookDirectionSuppressesEvenExplicitTag() {
        MangaStripPreferences(ctx, fixture.source, fixture.book).useAutomatic(true)
        ReaderPrefs.setBookDirection(ctx, fixture.source, fixture.book, "ltr")
        open(listOf("条漫"), page = 6)
        ui.waitUntil(10000) { 6 in fixture.imagePages("a") }
        waitPage(6)
        offer.assertDoesNotExist()
        ui.onNodeWithTag("manga_pager").assertExists()
    }
    private fun controls(tag: String) {
        if (ui.onAllNodesWithText("条漫识别").fetchSemanticsNodes().isEmpty()) {
            ui.onNodeWithTag(tag).performTouchInput { click(center) }
            ui.waitUntil(5000) { ui.onAllNodesWithText("条漫识别").fetchSemanticsNodes().isNotEmpty() }
        }
    }

    private fun waitLayout(tag: String) = ui.waitUntil(10000) {
        ui.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty()
    }

    @Test fun automaticTaggedSpreadKeepsP4AndManualBookChoiceSurvivesReopen() {
        ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(wideSpreads = true))
        fixture.holdPage = 4
        open(listOf("Long Strip"), page = 4, wide = true)
        waitPage(3)
        controls("manga_pager")
        ui.onNodeWithText("条漫识别").performClick()
        ui.onNodeWithText("识别条漫后自动连续阅读").assertIsOff().performClick()
        ui.onNodeWithText("完成").performClick()
        ui.onNodeWithTag("manga_pager").assertExists()
        assertEquals(setOf(3, 4), fixture.imagePages("a").toSet())
        fixture.releasePage.countDown()
        waitLayout("manga_pages")
        waitPage(4)
        assertEquals(listOf(3, 4), fixture.imagePages("a").sorted())
        assertTrue(fixture.manifests("b").isEmpty())
        assertEquals(1, fixture.manifests("a").size)
        ui.runOnIdle { visit.intValue++ }
        waitLayout("manga_pages")
        waitPage(4)
        controls("manga_pages")
        ui.onNodeWithText("翻页").performClick()
        waitLayout("manga_pager")
        ui.runOnIdle { visit.intValue++ }
        waitPage(4)
        ui.onNodeWithTag("manga_pager").assertExists()
        offer.assertDoesNotExist()
        controls("manga_pager")
        ui.onNodeWithText("条漫识别").performClick()
        ui.onNodeWithText("识别条漫后自动连续阅读").assertIsOn()
        ui.onNodeWithText("本书已固定翻页 · 恢复跟随").performClick()
        ui.onNodeWithText("完成").performClick()
        waitLayout("manga_pages")
        controls("manga_pages")
        ui.onNodeWithText("条漫识别").performClick()
        ui.onNodeWithText("识别条漫后自动连续阅读").performClick()
        ui.onNodeWithText("完成").performClick()
        ui.runOnIdle { visit.intValue++ }
        waitOffer()
        ui.onNodeWithTag("manga_pager").assertExists()
        assertTrue(positions.isNotEmpty())
        assertEquals(setOf("A P4"), positions.toSet())
        assertTrue(ReaderPrefs.load(ctx).horizontalPaging)
    }

    @Test fun automaticWaitsForTheOtherLeafOfTheResumedSpread() {
        ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(wideSpreads = true))
        MangaStripPreferences(ctx, fixture.source, fixture.book).useAutomatic(true)
        fixture.holdPage = 3
        open(listOf("Webtoon"), page = 4, wide = true)
        waitPage(4)
        ui.onNodeWithTag("manga_pager").assertExists()
        assertEquals(listOf(3, 4), fixture.imagePages("a").sorted())
        fixture.releasePage.countDown()
        waitLayout("manga_pages")
        waitPage(4)
        assertEquals(setOf("A P4"), positions.toSet())
    }

    @Test fun automaticGeometryWaitsForThreeDistinctBodyPages() {
        MangaStripPreferences(ctx, fixture.source, fixture.book).useAutomatic(true)
        open()
        waitPage(1)
        for (page in 2..4) {
            ui.onNodeWithTag("manga_pager").performScrollToIndex(page - 1)
            waitPage(page)
            if (page < 4) {
                ui.onNodeWithTag("manga_pager").assertExists()
                assertEquals((1..page).toSet(), fixture.imagePages("a").toSet())
            }
        }
        waitLayout("manga_pages")
        ui.waitUntil(5000) { positions.lastOrNull() == "A P4" }
        assertEquals(1, fixture.manifests("a").size)
        assertTrue(fixture.manifests("b").isEmpty())
        val since = fixture.requests.size
        ui.runOnIdle { entryPage = 4; visit.intValue++ }
        waitPage(4)
        waitLayout("manga_pages")
        assertFalse(fixture.imagePages("a", since).any { it < 3 })
        assertEquals("A P4", positions.last())

    }

}
