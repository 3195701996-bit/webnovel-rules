package com.webnovel.mobile

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test

class OpdsCatalogUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    private fun find(text: String, substring: Boolean = false): SemanticsNodeInteraction {
        rule.waitUntil(60_000) {
            rule.onAllNodesWithText(text, substring = substring).fetchSemanticsNodes().isNotEmpty()
        }
        return rule.onAllNodesWithText(text, substring = substring).onFirst()
    }

    @Test fun searchChineseCatalogFromShelf() {
        val ctx = rule.activity.applicationContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        assumeTrue(InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        rule.openCachedShelf()
        find("在线书目").performClick()
        find("古登堡计划").performClick()
        find("搜索书目")
        rule.onNode(hasSetTextAction() and hasText("检索此书目")).performTextInput("紅樓夢")
        find("搜索书目").performClick()
        find("紅樓夢").assertExists()
        find("Cao, Xueqin").assertExists()
        val results = rule.onAllNodesWithText("加入书架", substring = true)
        assertTrue(results.fetchSemanticsNodes().isNotEmpty())
        find("筛选与排序").performClick()
        find("Sort By").assertExists()
        find("收起筛选与排序").performClick()
        find("← 返回").performClick()
        find("搜索书目").assertExists()
    }
}
