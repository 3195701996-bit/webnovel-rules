package com.webnovel.mobile

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertTextContains
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isDisplayed
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToIndex
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.swipeUp
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.LargeTest
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 原生搜索的界面验收（从应用图标冷启动）：
 *   浏览页 →「搜小说」→ 输入关键词 → 搜索 → **必须给出确定状态**
 *   （结果列表 或 明确的"没有结果"+重试），不能停在转圈或空白；
 *   返回 →「搜漫画」→ 同样。
 *
 * 不断言"必须搜到某本书"（取决于源站），只断言交互与状态机的诚实性。
 */
@RunWith(AndroidJUnit4::class)
@LargeTest
class SearchUiTest {

    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()

    private fun ev(line: String) = println("SEARCH_UI_EVIDENCE $line")

    private fun waitText(text: String, timeoutMs: Long = 150_000, substring: Boolean = false) {
        rule.waitUntil(timeoutMs) {
            rule.onAllNodesWithText(text, substring = substring).fetchSemanticsNodes().isNotEmpty()
        }
    }

    private fun exists(tag: String) = rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty()

    private fun settled(kind: String): String {
        fun state() = listOf("results", "offline", "failure", "errors", "empty")
            .firstOrNull { exists("${kind}_search_$it") }
        rule.waitUntil(180_000) {
            !exists("${kind}_search_progress") && state() != null &&
                (exists("${kind}_search_summary") || exists("${kind}_search_retry"))
        }
        return requireNotNull(state())
    }

    @Test
    fun nativeSearch_mechanicsAndHonestStates() {
        // 1) 冷启动到书架，进浏览页
        waitText("书架", timeoutMs = 150_000)
        waitText("浏览")
        rule.onAllNodesWithText("浏览")[0].performClick()

        // 2) 原生小说搜索
        waitText("搜小说")
        rule.onNodeWithText("搜小说").performClick()
        waitText("小说搜索")
        rule.onNodeWithTag("novel_search_field").performTextInput("剑来")
        ev("已在原生搜索框输入关键词")
        rule.onNodeWithTag("novel_search_btn").performClick()

        val novelState = settled("novel")
        if (novelState == "results") {
            val list = rule.onNodeWithTag("novel_search_results")
            list.performScrollToNode(hasText("加入书架"))
            rule.onAllNodesWithText("加入书架")[0].performScrollTo().assertIsDisplayed().assertIsEnabled()
            list.performScrollToIndex(0)
        } else {
            rule.onNodeWithTag("novel_search_$novelState").assertIsDisplayed()
            rule.onNodeWithTag("novel_search_retry").performScrollTo().assertIsDisplayed().assertIsEnabled()
        }
        // 3) 返回浏览页，进原生漫画搜索
        rule.onNodeWithTag("novel_search_back").performScrollTo().performClick()
        waitText("搜漫画")
        rule.onNodeWithText("搜漫画").performClick()
        waitText("发现漫画")
        rule.onNodeWithTag("manga_search_field").performTextInput("巨人")
        rule.onNodeWithTag("manga_search_btn").performClick()
        val mangaState = settled("manga")
        if (mangaState == "results") {
            val list = rule.onNodeWithTag("manga_search_results")
            rule.onNodeWithTag("manga_search_pager").performScrollTo().assertIsDisplayed()
            val summary = rule.onNodeWithTag("manga_search_summary").fetchSemanticsNode()
                .config[SemanticsProperties.Text].joinToString("") { it.text }
            val count = requireNotNull(Regex("(\\d+) 部").find(summary)).groupValues[1].toInt()
            list.performScrollToIndex(0)
            val field = rule.onNodeWithTag("manga_search_field")
            val back = rule.onNodeWithTag("manga_search_back")
            field.assertIsDisplayed()
            repeat(8) { list.performTouchInput { swipeUp() } }
            if (field.isDisplayed() || back.isDisplayed()) {
                // A short real-network result set may fit in one viewport.
                val cards = rule.onAllNodesWithTag("manga_result_card")
                assertTrue("长结果中的标题及输入框必须完全滚出视口",
                    cards.fetchSemanticsNodes().indices.count { cards[it].isDisplayed() } == count)
            }
            list.performScrollToIndex(0)
            back.assertIsDisplayed()
        } else {
            rule.onNodeWithTag("manga_search_$mangaState").assertIsDisplayed()
            rule.onNodeWithTag("manga_search_retry").performScrollTo().assertIsDisplayed().assertIsEnabled()
        }

        // 4) 返回浏览页不崩溃
        rule.onNodeWithTag("manga_search_back").performScrollTo().performClick()
        waitText("搜小说")
        ev("返回浏览页正常")

        // 5) P0-E：再次进入搜索页时，**查询词与结果必须还在**。
        //    过去状态在页面内 remember 里，离开页面即丢，用户每次返回都要重搜。
        rule.onNodeWithText("搜漫画").performClick()
        waitText("发现漫画")
        rule.onNodeWithTag("manga_search_field").assertTextContains("巨人")
        assertTrue("返回后应保留同一种结果状态", settled("manga") == mangaState)

        // 小说搜索同理
        rule.onNodeWithTag("manga_search_back").performScrollTo().performClick()
        waitText("搜小说")
        rule.onNodeWithText("搜小说").performClick()
        waitText("小说搜索")
        rule.onNodeWithTag("novel_search_field").assertTextContains("剑来")
        assertTrue("返回后应保留小说搜索终态", settled("novel") == novelState)
    }
}
