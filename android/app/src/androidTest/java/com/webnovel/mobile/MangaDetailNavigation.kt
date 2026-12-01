package com.webnovel.mobile

import androidx.compose.ui.test.junit4.ComposeContentTestRule
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo

/** Navigate the same visible tools page as the reader, including when a child dialog just closed. */
internal fun ComposeContentTestRule.openMangaDetailTools() {
    val heading = hasTestTag("detail_pane_title") and hasText("更多操作")
    if (onAllNodes(heading).fetchSemanticsNodes().isEmpty()) {
        waitUntil(30_000) { onAllNodesWithTag("manga_detail_more").fetchSemanticsNodes().isNotEmpty() }
        onNodeWithTag("manga_detail_more").performScrollTo().performClick()
    }
    onNode(heading).assertExists()
}

internal fun pressDetailBack() {
    androidx.test.platform.app.InstrumentationRegistry.getInstrumentation()
        .sendKeyDownUpSync(android.view.KeyEvent.KEYCODE_BACK)
}
