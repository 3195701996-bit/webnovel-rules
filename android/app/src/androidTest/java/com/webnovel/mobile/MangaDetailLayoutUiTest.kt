package com.webnovel.mobile

import android.content.pm.ActivityInfo
import android.content.res.Configuration
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class MangaDetailLayoutUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private lateinit var comic: SelfTestComic
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private val title = hasTestTag("detail_pane_title")

    private fun open(prepare: SelfTestComic.() -> Unit = {}) {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        gateway = EngineGateway(ui.activity.applicationContext)
        ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        comic = SelfTestComic(resumeAtChapter = 2).also { it.create(); it.makeFirstUnitPartialVolume() }
        comic.prepare()
        MangaFavoriteStartupCheck.claim(ep.instanceId)
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        val tag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
        waitFor(hasTestTag(tag))
        ui.onNodeWithTag(tag).performClick()
        waitFor(hasText("本地目录"))
    }

    private fun waitFor(matcher: SemanticsMatcher) {
        ui.waitUntil(30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }

    @After fun close() {
        ui.activityRule.scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED }
        ui.activityRule.scenario.close()
        if (::comic.isInitialized) comic.cleanup()
        if (::gateway.isInitialized) gateway.close()
    }

    @Test fun localAndFullCatalogSelectionAndNestedBack() {
        open()
        val media = comic.mediaDigest()
        ui.onAllNodesWithTag("manga_read_primary").assertCountEquals(1)
        ui.onNodeWithTag("manga_read_primary").assertIsDisplayed()
        ui.onNodeWithTag("manage_downloaded").assertDoesNotExist()
        ui.onNodeWithTag("check_update").assertDoesNotExist()
        ui.onNodeWithTag("detail_chapter:ch-3").assertDoesNotExist()
        ui.onNodeWithTag("detail_chapter:ch-1").assertIsDisplayed()
        val window = ui.activity.resources.configuration
        if (window.screenWidthDp >= 840 && window.screenHeightDp >= 600) {
            val summary = ui.onNodeWithTag("detail_summary").getUnclippedBoundsInRoot()
            val catalog = ui.onNodeWithTag("manga_detail_list").getUnclippedBoundsInRoot()
            assertTrue("宽窗的当前作品和目录应左右并排", summary.right <= catalog.left)
        }
        ui.onNodeWithText("查看完整目录").assertIsDisplayed().performClick()
        waitFor(hasText("完整目录"))
        ui.onNodeWithTag("detail_chapter:ch-3").assertExists()
        ui.onNodeWithText("下载").performClick()
        ui.onNode(title and hasText("选择下载")).assertIsDisplayed()
        ui.onNodeWithTag("detail_chapter:ch-3").performScrollTo().performClick()
        ui.onNodeWithTag("pick_ch-3").assertIsOn()
        ui.onNodeWithTag("download_selected").performScrollTo().assertTextContains("下载选中（1 话）")
        pressDetailBack()
        ui.onNodeWithTag("download_selected").assertDoesNotExist()
        ui.openMangaDetailTools()
        ui.onNodeWithTag("manage_downloaded").performScrollTo().performClick()
        ui.onNodeWithTag("detail_chapter:ch-1").performScrollTo().performClick()
        ui.onNodeWithTag("delete_selected").performScrollTo().performClick()
        ui.onNodeWithTag("delete_confirm").assertIsDisplayed()
        pressDetailBack()
        ui.onNodeWithTag("pick_ch-1").assertIsOn()
        pressDetailBack()
        ui.onNode(title and hasText("更多操作")).assertIsDisplayed()
        pressDetailBack()
        ui.onNodeWithText("完整目录").assertExists()
        pressDetailBack()
        waitFor(hasText("本地目录"))
        assertEquals(media, comic.mediaDigest())
        ui.onNodeWithTag("detail_chapter:ch-1").performScrollTo().performClick()
        waitFor(hasTestTag("manga_pages") or hasTestTag("manga_pager"))
        ui.waitUntil(15_000) {
            val result = runBlocking { gateway.httpText(ep.port, "/api/manga/history?source=${comic.sourceKey}&comic_id=${comic.comicIdValue}") }
            val history = if (result.ok) org.json.JSONObject(result.body).optJSONArray("history") else null
            history != null && (0 until history.length()).any { i ->
                val record = history.getJSONObject(i)
                record.optString("comic_id") == comic.comicIdValue && record.optString("chapter_id") == "ch-1"
            }
        }
        pressDetailBack()
        waitFor(hasText("本地目录"))
    }

    @Test fun missingDownloadManifestStillOpensLocalVolumesAndNewOnlineChapters() {
        open { removeDownloadManifest() }
        val media = comic.mediaDigest()
        ui.onNodeWithTag("detail_chapter:ch-1").assertTextContains("第01卷", substring = true)
        ui.onNodeWithTag("detail_chapter:ch-2").assertExists()
        ui.onNodeWithTag("detail_chapter:ch-3").assertDoesNotExist()
        ui.onNodeWithText("查看完整目录").performClick()
        waitFor(hasText("完整目录"))
        ui.onNodeWithTag("detail_chapter:ch-3").assertExists()
        ui.onNodeWithText("下载").performClick()
        ui.onNodeWithTag("detail_chapter:ch-3").performScrollTo().performClick()
        ui.onNodeWithTag("download_selected").performScrollTo().assertIsEnabled()
        assertEquals(media, comic.mediaDigest())
    }

    @Test fun volumeOmittedFromDownloadManifestOpensFromShelf() {
        open { omitFirstDownloadedUnit() }
        val media = comic.mediaDigest()
        ui.onNodeWithTag("detail_chapter:ch-3").assertDoesNotExist()
        val volume = ui.onNodeWithTag("detail_chapter:ch-1")
        volume.assertTextContains("第01卷", substring = true).performScrollTo().performClick()
        waitFor(hasContentDescription("第 1 页"))
        pressDetailBack()
        waitFor(hasText("本地目录"))
        ui.onNodeWithTag("detail_chapter:ch-2").assertExists()
        assertEquals(media, comic.mediaDigest())
    }

    @Test fun rotationPreservesCatalogAndKeyboardOpensTools() {
        open()
        ui.onNodeWithText("查看完整目录").performClick()
        waitFor(hasText("完整目录"))
        val keyboard = InstrumentationRegistry.getInstrumentation()
        val more = hasTestTag("manga_detail_more")
        for (step in 1..30) {
            if (ui.onAllNodes(more and isFocused()).fetchSemanticsNodes().isNotEmpty()) break
            keyboard.sendKeyDownUpSync(android.view.KeyEvent.KEYCODE_TAB)
        }
        ui.onNode(more).assertIsFocused()
        keyboard.sendKeyDownUpSync(android.view.KeyEvent.KEYCODE_ENTER)
        waitFor(title and hasText("更多操作"))
        pressDetailBack()
        waitFor(more and isFocused())
        keyboard.sendKeyDownUpSync(android.view.KeyEvent.KEYCODE_ENTER)
        waitFor(title and hasText("更多操作"))
        ui.activityRule.scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE }
        ui.waitUntil(10_000) { ui.activity.resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE }
        waitFor(title and hasText("更多操作"))
        pressDetailBack()
        waitFor(hasText("完整目录"))
        ui.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("detail_chapter:ch-3"))
        ui.onNodeWithTag("detail_chapter:ch-3").assertIsDisplayed()
        pressDetailBack()
        waitFor(hasText("本地目录"))
    }
}
