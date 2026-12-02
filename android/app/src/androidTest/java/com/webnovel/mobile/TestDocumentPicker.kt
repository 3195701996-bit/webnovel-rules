package com.webnovel.mobile

import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.platform.app.InstrumentationRegistry

// Use DocumentsUI's visible accessibility tree. The destination document and its
// grants come from the system picker, including on the import leg of the test.
internal fun androidx.compose.ui.test.junit4.ComposeTestRule.pickDocumentNode(match: (AccessibilityNodeInfo) -> Boolean) {
    val ui = InstrumentationRegistry.getInstrumentation().uiAutomation
    fun find(node: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        if (match(node)) return node
        for (i in 0 until node.childCount) node.getChild(i)?.let { child ->
            find(child)?.let { return it }
        }
        return null
    }
    waitUntil(30_000) {
        val root = ui.rootInActiveWindow ?: return@waitUntil false
        if (root.packageName?.toString()?.endsWith("documentsui") != true) return@waitUntil false
        var node = find(root)
        while (node != null && !node.isClickable) node = node.parent
        node?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true
    }
}


// Downloads can also be the current toolbar title. Select the row in the roots drawer.
internal fun androidx.compose.ui.test.junit4.ComposeTestRule.pickDownloadsRoot() {
    pickDocumentNode { node ->
        node.text?.toString() in setOf("Downloads", "下载", "下载内容") &&
            generateSequence(node) { it.parent }.any { it.viewIdResourceName?.substringAfterLast('/') == "roots_list" }
    }
}
