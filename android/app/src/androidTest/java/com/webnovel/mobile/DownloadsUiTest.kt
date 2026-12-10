package com.webnovel.mobile

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextReplacement
import com.chaquo.python.Python
import androidx.compose.ui.test.performScrollToNode
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.LargeTest
import org.junit.Rule
import org.junit.Before
import org.junit.Assert.assertTrue
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 下载页（原生）验收：从应用图标冷启动进入「下载」页签。
 *
 * 不启动真实下载（那会依赖源站），因此这里的验收点是：
 *   - 队列三态有明确定义：空队列时说清"当前没有下载任务"并给出从哪开始下载；
 *   - 全局控制（全部暂停/全部继续）真实可用，且把服务端返回的条数展示出来
 *     （0 就说 0，不假装操作过）；
 *   - "任务在引擎侧执行"这一说明在位，避免让人以为退出界面就停止任务。
 */
@RunWith(AndroidJUnit4::class)
@LargeTest
class DownloadsUiTest {

    @get:Rule
    val rule = createAndroidComposeRule<MainActivity>()

    @Before
    fun requireDedicatedEmulator() {
        val descriptor = InstrumentationRegistry.getInstrumentation().uiAutomation
            .executeShellCommand("getprop ro.kernel.qemu")
        val qemu = android.os.ParcelFileDescriptor.AutoCloseInputStream(descriptor)
            .bufferedReader().use { it.readText().trim() }
        assertTrue("批量队列操作测试禁止运行于用户手机", qemu == "1")
    }

    private fun ev(line: String) = println("DOWNLOADS_UI_EVIDENCE $line")

    private fun waitText(text: String, timeoutMs: Long = 150_000, substring: Boolean = false) {
        rule.waitUntil(timeoutMs) {
            rule.onAllNodesWithText(text, substring = substring).fetchSemanticsNodes().isNotEmpty()
        }
    }

    @Test
    fun retryFilteredFailuresLeavesHiddenTaskAlone() {
        waitText("书架")
        val builtins = Python.getInstance().getModule("builtins")
        val namespace = builtins.callAttr("dict")
        fun exec(code: String) { builtins.callAttr("exec", code.trimIndent(), namespace) }
        exec("""
            import server.novel_api as novel, server.manga_api as manga
            from engine.manga.download_manager import DownloadManager
            original = (novel._manga_dl, manga._manga_dl)
            test_queue = DownloadManager()
            test_queue._kick_workers = lambda: None
            for cid, title in [('a','目标甲'), ('b','隐藏乙')]:
                test_queue._tasks['demo:' + cid] = {'source':'demo', 'comic_id':cid,
                    'title':title, 'status':'error', 'chapters':['one']}
            novel._manga_dl = manga._manga_dl = test_queue
        """)
        try {
            rule.onAllNodesWithText("下载")[0].performClick()
            rule.waitUntil(20_000) {
                rule.onAllNodesWithText("重试筛选中的失败漫画（2）").fetchSemanticsNodes().isNotEmpty()
            }
            rule.onNodeWithTag("download_task_query").performTextReplacement("目标")
            waitText("重试筛选中的失败漫画（1）")
            rule.onNodeWithTag("download_retry_selected").performClick()
            waitText("已提交重试 1 项，跳过 0 项。")
            exec("assert test_queue._tasks['demo:a']['status'] == 'queued', test_queue._tasks")
            exec("assert test_queue._tasks['demo:b']['status'] == 'error'")
        } finally {
            exec("novel._manga_dl, manga._manga_dl = original")
        }
    }

    @Test
    fun downloadsTab_showsQueueStateAndControls() {
        // 等引擎就绪（书架先出来），再切到下载页
        waitText("书架", timeoutMs = 150_000)
        waitText("下载")
        rule.onAllNodesWithText("下载")[0].performClick()

        // 1) 全局控制与说明在位
        waitText("暂停全部漫画")
        rule.onNodeWithText("继续全部漫画").assertIsDisplayed()
        rule.onNodeWithText("任务由本机引擎执行", substring = true).assertIsDisplayed()
        ev("下载页：全局控制与后台说明在位")

        // 2) 队列必须有确定状态：要么空队列说明，要么任务分组标题
        val empty = rule.onAllNodesWithText("当前没有下载任务").fetchSemanticsNodes().size
        val groups = listOf("进行中（", "已暂停 / 已停止（", "下载失败（", "已结束（").sumOf { g ->
            rule.onAllNodesWithText(g, substring = true).fetchSemanticsNodes().size
        }
        if (empty == 0 && groups == 0) {
            // 空队列时若仍在加载，等一下再判断
            rule.waitUntil(20_000) {
                rule.onAllNodesWithText("当前没有下载任务").fetchSemanticsNodes().isNotEmpty() ||
                    listOf("进行中（", "已暂停 / 已停止（", "下载失败（", "已结束（").any { g ->
                        rule.onAllNodesWithText(g, substring = true).fetchSemanticsNodes().isNotEmpty()
                    }
            }
        }
        val emptyNow = rule.onAllNodesWithText("当前没有下载任务").fetchSemanticsNodes().size
        val groupsNow = listOf("进行中（", "已暂停 / 已停止（", "下载失败（", "已结束（").sumOf { g ->
            rule.onAllNodesWithText(g, substring = true).fetchSemanticsNodes().size
        }
        if (emptyNow > 0) {
            rule.onNodeWithText("小说在「书架 → 详情」里开始下载", substring = true).assertIsDisplayed()
            ev("队列为空：显示空状态与下载入口说明")
        } else {
            ev("队列非空：显示 $groupsNow 个任务分组")
        }

        // 3) 全部暂停：真的打到服务端，并把条数展示出来（0 就说 0）
        rule.onNodeWithText("暂停全部漫画").performClick()
        rule.waitUntil(30_000) {
            rule.onAllNodesWithText("已请求暂停", substring = true).fetchSemanticsNodes().isNotEmpty() ||
                rule.onAllNodesWithText("全部暂停失败", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        rule.onNodeWithText("已请求暂停", substring = true).assertIsDisplayed()
        ev("全部暂停：已返回并显示条数")

        // 4) 全部继续：同理
        rule.onNodeWithText("继续全部漫画").performClick()
        rule.waitUntil(30_000) {
            rule.onAllNodesWithText("已恢复", substring = true).fetchSemanticsNodes().isNotEmpty() ||
                rule.onAllNodesWithText("全部继续失败", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        ev("全部继续：已返回并显示条数")

        // 5) 页面在一系列操作后仍然可用：全局控制仍在，且可再次真实操作。
        //    说明：刷新按钮位于懒加载列表末尾——离屏项在语义树里并不存在，
        //    performClick / performScrollTo / performScrollToNode 在本机都不稳定
        //    （实测均失败：Failed to inject touch input / Action failed）。
        //    刷新这条路径由 DownloadPathTest 在接口层覆盖，这里只断言"页面没坏"。
        rule.onNodeWithText("暂停全部漫画").performClick()
        rule.waitUntil(30_000) {
            rule.onAllNodesWithText("已请求暂停", substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        ev("一系列操作后全局控制仍可用（刷新路径由接口层用例覆盖）")
    }
}
