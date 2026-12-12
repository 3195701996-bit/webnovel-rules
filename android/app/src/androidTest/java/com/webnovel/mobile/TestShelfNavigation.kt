package com.webnovel.mobile

import androidx.compose.ui.test.junit4.ComposeTestRule
import androidx.compose.ui.test.junit4.AndroidComposeTestRule
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.click
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasAnyDescendant
import androidx.compose.ui.test.isFocused
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.semantics.SemanticsActions
import androidx.test.ext.junit.rules.ActivityScenarioRule

/** 测试夹具写入后回到根书架，并进入下载内容所在的「已缓存」分栏。 */
internal fun ComposeTestRule.openCachedShelf() {
    // Activity.recreate() is used by fixtures so the app reloads files written in @Before.
    // Wait for the root tab's visible label, then select its navigation item. The icon's
    // contentDescription is merged with the label and is not a reliable separate selector.
    waitUntil(60_000) {
        runCatching { onAllNodesWithText("书架").fetchSemanticsNodes().isNotEmpty() }
            .getOrDefault(false)
    }
    val shelfLabels = onAllNodesWithText("书架").fetchSemanticsNodes()
    onAllNodesWithText("书架")[shelfLabels.lastIndex].performClick()
    waitUntil(30_000) { onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty() }
    onNodeWithText("已缓存").performClick()
}

/** Open the visible empty-shelf shortcut or the toolbar entry above the cached books. */
internal fun ComposeTestRule.openShelfImportTools() {
    waitUntil(60_000) { onAllNodesWithTag("nav_shelf").fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
    onNodeWithTag("nav_shelf").performClick()
    val tabs = onAllNodesWithTag("shelf_tab_1")
    waitUntil(30_000) {
        tabs.fetchSemanticsNodes().isNotEmpty() ||
            onAllNodesWithText("书架还是空的").fetchSemanticsNodes().isNotEmpty()
    }
    if (tabs.fetchSemanticsNodes().isNotEmpty()) {
        onNodeWithTag("shelf_tab_1").performClick()
        rootShelfAction("shelf_import_tools").performScrollTo().assertIsDisplayed().performClick()
    } else {
        onNodeWithTag("empty_shelf_import").performScrollTo().assertIsDisplayed().performClick()
    }
}

/** Shelf tools are behind the app bar menu on compact native layouts. */
internal fun ComposeTestRule.rootShelfAction(tag: String): SemanticsNodeInteraction {
    waitUntil(30_000) {
        onAllNodesWithTag(tag).fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty() ||
            onAllNodesWithTag("shelf_tools").fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty()
    }
    if(onAllNodesWithTag(tag).fetchSemanticsNodes().isEmpty()) onNodeWithTag("shelf_tools").performClick()
    waitUntil(5000) { onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty() }
    return onNodeWithTag(tag)
}

/** 阅读会话初始为沉浸态；测试顶部章名/进度/返回前，按真实交互点中心唤出控件。 */
internal fun ComposeTestRule.tapReaderCenterAndShowControls() {
    if (onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isNotEmpty()) return
    mainClock.advanceTimeBy(64)
    val pageTag = listOf("manga_pages", "manga_pager", "offline_manga_pages").first {
        onAllNodesWithTag(it).fetchSemanticsNodes().isNotEmpty()
    }
    onNodeWithTag(pageTag).performTouchInput {
        click(Offset(width / 2f, height / 2f))
    }
    mainClock.advanceTimeBy(450)
    waitUntil(10_000) {
        mainClock.advanceTimeBy(32)
        onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isNotEmpty()
    }
}

/** Advanced actions live behind the visible More entry in both reader paths. */
internal fun ComposeTestRule.openMangaReaderTools() {
    if (onAllNodesWithText("阅读工具").fetchSemanticsNodes().isNotEmpty()) return
    tapReaderCenterAndShowControls()
    if (onAllNodesWithTag("manga_reader_tools").fetchSemanticsNodes().isNotEmpty()) {
        onNodeWithTag("manga_reader_tools").performClick()
    } else {
        onNode((hasText("工具") or hasContentDescription("工具")) and hasClickAction()).performClick()
    }
    mainClock.advanceTimeBy(64)
    waitUntil(5000) {
        mainClock.advanceTimeBy(32)
        onAllNodesWithText("阅读工具").fetchSemanticsNodes().isNotEmpty()
    }
}

/** Hardware navigation is tested on the canvas, separately from focused toolbar controls. */
internal fun ComposeTestRule.focusMangaReaderCanvas(pageTag: String) {
    // Android's first hardware key leaves touch mode and restores a previous
    // toolbar target. Enter keyboard mode before choosing the canvas to test.
    androidx.test.platform.app.InstrumentationRegistry.getInstrumentation()
        .sendKeyDownUpSync(android.view.KeyEvent.KEYCODE_TAB)
    val canvas = SemanticsMatcher.keyIsDefined(SemanticsActions.RequestFocus) and
        hasAnyDescendant(hasTestTag(pageTag))
    onNode(canvas).performSemanticsAction(SemanticsActions.RequestFocus)
    waitUntil(5000) { onAllNodes(canvas and isFocused()).fetchSemanticsNodes().isNotEmpty() }
}

internal fun ComposeTestRule.openCachedNovel(title: String) {
    openCachedShelf()
    val shelf = hasTestTag("shelf_cached_list")
    val book = hasText(title)
    waitUntil("Cached novel $title", 30_000) {
        runCatching { onNode(shelf).performScrollToNode(book) }.isSuccess
    }
    onNode(book and hasAnyAncestor(shelf)).performClick()
}
