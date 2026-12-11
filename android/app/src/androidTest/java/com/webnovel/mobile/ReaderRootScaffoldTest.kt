package com.webnovel.mobile

import android.view.KeyEvent
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.*
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

class ReaderRootScaffoldTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    private val tabs = listOf("nav_shelf", "nav_browse", "nav_download", "nav_settings")
    private val bottomBar = "root_bottom_bar"
    private val rail = "root_navigation_rail"
    private val sidebar = "root_expanded_sidebar"
    private val placements = listOf(bottomBar, rail, sidebar)

    private fun assertNavigation(placement: String, selected: String) {
        for (tag in placements) {
            if (tag == placement) ui.onNodeWithTag(tag).assertIsDisplayed()
            else ui.onNodeWithTag(tag).assertDoesNotExist()
        }
        for (tag in tabs) {
            val tab = ui.onNode(hasTestTag(tag) and hasAnyAncestor(hasTestTag(placement)))
            if (tag == selected) tab.assertIsSelected() else tab.assertIsNotSelected()
        }
    }

    @Test
    fun resizingKeepsTheActiveRootAndChildBackStack() {
        var width by mutableStateOf(599.dp)
        ui.activityRule.scenario.onActivity { activity ->
            val gateway = EngineGateway(activity.applicationContext)
            activity.setContent {
                // Exact logical widths even when the test runs on a phone-sized emulator.
                CompositionLocalProvider(LocalDensity provides Density(1f)) {
                    Box(Modifier.wrapContentWidth(Alignment.Start, unbounded = true).width(width)
                        .consumeWindowInsets(WindowInsets.safeDrawing)) {
                        MaterialTheme {
                            AppShell(gateway, EngineState.Failed("连接失败", "外壳回归"), "", onRetry = {})
                        }
                    }
                }
            }
        }

        assertNavigation(bottomBar, "nav_shelf")
        ui.onNodeWithTag("nav_browse").performClick()
        ui.onNodeWithText("浏览与搜索需要本机引擎").assertExists()
        InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(KeyEvent.KEYCODE_TAB)
        ui.onNodeWithTag("nav_browse").performSemanticsAction(SemanticsActions.RequestFocus)
        ui.onNodeWithTag("nav_browse").assertIsFocused()
        ui.runOnIdle { width = 600.dp }
        assertNavigation(rail, "nav_browse")
        ui.onNodeWithTag("nav_browse").assertIsFocused()
        ui.onNodeWithTag("nav_download").performClick()
        ui.onNodeWithText("下载队列需要本机引擎").assertExists()
        ui.runOnIdle { width = 1199.dp }
        assertNavigation(rail, "nav_download")
        val railWidth = ui.onNodeWithTag(rail).fetchSemanticsNode().boundsInRoot.width

        ui.runOnIdle { width = 1200.dp }
        assertNavigation(sidebar, "nav_download")
        val drawerWidth = ui.onNodeWithTag(sidebar).fetchSemanticsNode().boundsInRoot.width
        assertTrue("宽侧栏应展开", drawerWidth > railWidth)
        ui.onNodeWithTag("nav_settings").performClick()
        ui.onNodeWithTag("nav_settings").performSemanticsAction(SemanticsActions.RequestFocus)
        ui.runOnIdle { width = 599.dp }
        assertNavigation(bottomBar, "nav_settings")
        ui.onNodeWithTag("nav_settings").assertIsFocused()
        ui.runOnIdle { width = 1200.dp }
        assertNavigation(sidebar, "nav_settings")
        ui.onNodeWithTag("offline_reader_prefs").performClick()
        ui.onNodeWithTag("prefs_font").assertExists()
        for (tag in placements) ui.onNodeWithTag(tag).assertDoesNotExist()
        ui.runOnIdle { width = 599.dp }
        ui.onNodeWithTag("prefs_font").assertExists()
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        assertNavigation(bottomBar, "nav_settings")
        ui.onNodeWithTag("offline_reader_prefs").assertExists()

        ui.onNodeWithTag("engine_banner_diag").performClick()
        ui.onNodeWithTag("engine_error_close").assertExists()
        ui.onNodeWithTag(bottomBar).assertDoesNotExist()
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        assertNavigation(bottomBar, "nav_shelf")
    }

    @Test
    fun readyDownloadQuerySurvivesSwitchingRootTabs() {
        ui.waitUntil(120_000) { ui.onAllNodesWithTag("nav_download").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag("nav_download").performClick()
        ui.onNodeWithTag("download_task_query").performTextInput("外壳回归")
        ui.onNodeWithTag("nav_browse").performClick()
        ui.waitUntil(10_000) { ui.onAllNodesWithTag("browse_list").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag("browse_list").performScrollToNode(hasText("搜小说"))
        ui.onNodeWithText("搜小说").performClick()
        ui.onNodeWithTag("novel_search_field").assertExists()
        for (tag in placements) ui.onNodeWithTag(tag).assertDoesNotExist()
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        ui.onNodeWithTag("nav_browse").assertIsSelected()
        ui.onNodeWithTag("nav_download").performClick()
        ui.onNodeWithTag("download_task_query").assertTextContains("外壳回归")
    }
}
