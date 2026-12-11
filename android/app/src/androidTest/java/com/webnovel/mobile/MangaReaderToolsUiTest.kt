package com.webnovel.mobile

import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.graphics.Bitmap
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import java.io.File
import org.junit.*
import org.junit.Assert.*

@OptIn(ExperimentalTestApi::class)
class MangaReaderToolsUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private lateinit var comic: SelfTestComic
    private lateinit var previous: ReaderPrefs
    private lateinit var previousHand: MangaToolbarHand
    private var previousCompact = false
    private var loader: ImageLoader? = null

    @Before fun setup() {
        val approvedAvd = InstrumentationRegistry.getArguments().getString("qaAvdName") ?: "ReaderPdf151"
        check(approvedAvd.isNotBlank() && Shell.run("getprop ro.kernel.qemu").trim() == "1" &&
            Shell.run("getprop ro.boot.qemu.avd_name").trim() == approvedAvd)
        previous = ReaderPrefs.load(ui.activity)
        previousHand = MangaHandPreferences(ui.activity).hand
        previousCompact = MangaHandPreferences(ui.activity).compact
        MangaHandPreferences(ui.activity).choose(MangaToolbarHand.Default)
        ReaderPrefs.save(ui.activity, previous.copy(horizontalPaging = true, wideSpreads = false))
        comic = SelfTestComic().also { it.create() }
        ui.activityRule.scenario.recreate()
    }

    @After fun restore() {
        if (!::comic.isInitialized) return
        ui.activityRule.scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED }
        ReaderPrefs.save(ui.activity, previous)
        MangaHandPreferences(ui.activity).apply { choose(previousHand); resize(previousCompact) }
        loader?.shutdown(); comic.cleanup()
    }

    private fun wait(matcher: SemanticsMatcher) = ui.waitUntil(30_000) {
        ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty()
    }

    private fun screenshot(name: String) {
        val inst = InstrumentationRegistry.getInstrumentation()
        inst.uiAutomation.waitForIdle(250, 5000)
        val shot = inst.uiAutomation.takeScreenshot()
        try {
            File(ui.activity.getExternalFilesDir(null), "reader-tools-$name.png").outputStream().use {
                assertTrue(shot.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { shot.recycle() }
    }

    private fun enter() {
        ui.openCachedShelf()
        val tag = "manga_cached:${comic.sourceKey}:${comic.comicIdValue}"
        wait(hasTestTag(tag)); ui.onNodeWithTag(tag).performClick()
        wait(hasTestTag("manga_read_primary")); ui.onNodeWithTag("manga_read_primary").performClick()
        wait(hasTestTag("manga_pager"))
        wait(hasContentDescription("第 1 页"))
    }

    @Test fun normalReaderKeepsProgressAndMovesAdvancedActionsBehindMore() {
        enter()
        ui.onNodeWithTag("manga_reader_tools").assertDoesNotExist()
        ui.tapReaderCenterAndShowControls()
        ui.onNodeWithTag("manga_image_settings").assertDoesNotExist()
        ui.onNodeWithText("翻页与快捷键").assertDoesNotExist()
        val toolbar = ui.onNodeWithTag("manga_primary_toolbar").fetchSemanticsNode().boundsInRoot
        assertTrue(toolbar.height <= with(ui.density) { 152.dp.toPx() })
        ui.onNodeWithTag("reader_progress_slider").performSemanticsAction(SemanticsActions.SetProgress) { assertTrue(it(1f)) }
        wait(hasContentDescription("第 2 页"))
        val slider = ui.onNodeWithTag("reader_progress_slider")
        slider.performSemanticsAction(SemanticsActions.RequestFocus)
        slider.performKeyInput { pressKey(androidx.compose.ui.input.key.Key.DirectionLeft) }
        ui.onNodeWithTag("reader_progress_label").assertTextContains("1/2页", substring = true)
        slider.performKeyInput { pressKey(androidx.compose.ui.input.key.Key.DirectionRight) }
        ui.onNodeWithTag("reader_progress_label").assertTextContains("2/2页", substring = true)
        screenshot("compact")
        ui.openMangaReaderTools()
        ui.onNodeWithTag("manga_image_settings").performScrollTo().assertIsDisplayed()
        ui.onNodeWithText("左手").performScrollTo().performClick()
        ui.onNodeWithText("完成").performClick()
        ui.onNodeWithTag("manga_hand_toolbar").assertIsDisplayed()
        ui.onNodeWithTag("reader_progress_label").assertTextContains("2/2页")
        screenshot("left-hand")
    }

    @Test fun pureLocalReaderHidesBarsRejectsEdgeMenuAndCanSeek() {
        var exited = false
        ui.activityRule.scenario.onActivity { activity ->
            loader = ImageLoader.Builder(activity).build()
            activity.setContent { MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                OfflineMangaReaderScreen(comic.sourceKey, comic.comicIdValue, loader!!) { exited = true }
            } }
        }
        wait(hasTestTag("offline_manga_pages"))
        ui.onNodeWithTag("manga_primary_toolbar").assertDoesNotExist()
        ui.onNodeWithContentDescription("返回").assertDoesNotExist()
        ui.onNodeWithTag("offline_manga_pages").performTouchInput { click(center.copy(x = width * .30f)) }
        ui.onNodeWithTag("manga_primary_toolbar").assertDoesNotExist()
        ui.tapReaderCenterAndShowControls()
        ui.onNodeWithText("目录").assertIsDisplayed()
        ui.onNodeWithTag("manga_image_settings").assertDoesNotExist()
        ui.waitUntil(10_000) { ui.onAllNodesWithTag("manga_primary_toolbar").fetchSemanticsNodes().isEmpty() }
        ui.tapReaderCenterAndShowControls()
        ui.onNodeWithTag("reader_progress_slider").performSemanticsAction(SemanticsActions.SetProgress) { assertTrue(it(1f)) }
        ui.onNodeWithTag("reader_progress_label").assertTextContains("2/2页")
        ui.openMangaReaderTools()
        ui.onNodeWithTag("offline_manga_next_unread").performScrollTo().assertIsDisplayed()
        ui.onNodeWithTag("manga_image_settings").performScrollTo().assertIsDisplayed()
        screenshot("local-tools")
        ui.onNodeWithText("完成").performClick()
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        ui.onNodeWithTag("manga_primary_toolbar").assertDoesNotExist()
        assertFalse(exited)
        screenshot("local-hidden")
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        assertTrue(exited)
    }

    @Test fun localLandscapeLargeTextKeepsArtworkAndEveryToolReachable() {
        ui.activityRule.scenario.onActivity { activity ->
            activity.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
        }
        ui.waitUntil(20_000) { ui.activity.resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE }
        ui.activityRule.scenario.onActivity { activity ->
            loader = ImageLoader.Builder(activity).build()
            activity.setContent {
                val density = LocalDensity.current
                CompositionLocalProvider(LocalDensity provides Density(density.density, 2f)) {
                    MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                        OfflineMangaReaderScreen(comic.sourceKey, comic.comicIdValue, loader!!) {}
                    }
                }
            }
        }
        wait(hasTestTag("offline_manga_pages"))
        ui.tapReaderCenterAndShowControls()
        val artwork = ui.onNodeWithTag("offline_manga_pages").fetchSemanticsNode().boundsInRoot
        assertTrue(artwork.height >= with(ui.density) { 96.dp.toPx() })
        ui.onNodeWithTag("reader_progress_slider").assertIsDisplayed()
        screenshot("landscape-200")
        ui.openMangaReaderTools()
        ui.onNodeWithTag("manga_image_settings").performScrollTo().assertIsDisplayed()
        ui.onNodeWithText("右手").performScrollTo().performClick()
        ui.onNodeWithText("紧凑").performScrollTo().performClick()
        ui.onNodeWithText("完成").performClick()
        ui.onNodeWithTag("manga_hand_toolbar").assertIsDisplayed()
        assertTrue(ui.onNodeWithTag("offline_manga_pages").fetchSemanticsNode().boundsInRoot.height >=
            with(ui.density) { 96.dp.toPx() })
        screenshot("landscape-hand-200")
    }
}
