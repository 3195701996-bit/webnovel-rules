package com.webnovel.mobile

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.ComposeContentTestRule
import androidx.compose.ui.test.junit4.ComposeTestRule

/** On a tablet the information is in a separate scrolling pane from the chapter list. */
internal fun ComposeTestRule.novelInfoNode(target: SemanticsMatcher): SemanticsNodeInteraction {
    val catalog = hasTestTag("book_detail_list")
    waitUntil(30_000) { onAllNodes(catalog).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
    val info = hasTestTag("novel_detail_info")
    val pane = if (onAllNodes(info).fetchSemanticsNodes().isEmpty()) catalog else info
    onNode(pane).performScrollToIndex(0)
    waitUntil(target.description, 30_000) { onAllNodes(target and hasAnyAncestor(pane)).fetchSemanticsNodes().isNotEmpty() }
    onNode(pane).performScrollToNode(target)
    return onNode(target and hasAnyAncestor(pane))
}

internal fun ComposeContentTestRule.novelTool(target: SemanticsMatcher): SemanticsNodeInteraction {
    val panel = hasTestTag("novel_detail_tools")
    val overview = hasTestTag("book_detail_list")
    waitUntil(30_000) { onAllNodes(panel or overview).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
    if (onAllNodes(panel).fetchSemanticsNodes().isEmpty()) {
        novelInfoNode(hasText("更多工具") and hasClickAction()).assertIsDisplayed().performClick()
    }
    waitUntil(30_000) { onAllNodes(panel).fetchSemanticsNodes().isNotEmpty() }
    onNode(panel).performScrollToNode(target)
    return onNode(target and hasAnyAncestor(panel))
}

internal fun ComposeContentTestRule.closeNovelTools() {
    val panel = onNodeWithTag("novel_detail_tools")
    panel.performScrollToNode(hasTestTag("novel_tools_toggle"))
    onNode(hasText("← 返回") and hasAnyAncestor(hasTestTag("novel_detail_tools"))).performClick()
    waitUntil(30_000) { onAllNodesWithTag("book_detail_list").fetchSemanticsNodes().isNotEmpty() }
}
