package com.webnovel.mobile

import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertTextContains
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.test.printToString
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextReplacement
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeRight
import androidx.compose.ui.test.swipeLeft
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test

/** Emulator-only UI fixture: temporary GET view override, no real favorites file changes. */
class FavoriteFiltersUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()
    private lateinit var comic: SelfTestComic
    private var patched = false
    private lateinit var endpoint: EngineEndpoint
    private lateinit var gateway: EngineGateway
    private val namespace by lazy { Python.getInstance().getModule("builtins").callAttr("dict") }
    private fun exec(code: String) {
        Python.getInstance().getModule("builtins").callAttr("exec", code, namespace)
    }
    private fun nodes(text: String) = rule.onAllNodesWithText(text).fetchSemanticsNodes().size

    @Before fun setup() = runBlocking {
        val qemu = ProcessBuilder("getprop", "ro.kernel.qemu").start().inputStream.bufferedReader().readText().trim()
        assertTrue("Use an emulator or the isolated QA application ID",
            qemu == "1" || rule.activity.packageName == "com.webnovel.mobile.inboxqa")
        rule.activityRule.scenario.onActivity { activity ->
            activity.window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
        gateway = EngineGateway(rule.activity)
        endpoint = (gateway.connect() as EngineState.Ready).endpoint
        MangaFavoriteStartupCheck.claim(endpoint.instanceId)
        comic = SelfTestComic()
        comic.create()
        exec("""
            import app as _app
            from flask import jsonify
            _key = next(k for k in _app.app.view_functions if k.endswith('.api_manga_favorites'))
            _original = _app.app.view_functions[_key]
            _rows = [
                {'source':'mangadex','comic_id':'${comic.comicIdValue}', 'title':'自检漫画 未读', 'cover':'', 'unread_count':6,
                 'first_unread_id':'ch-2', 'first_unread_label':'第 2 话 承'},
                {'source':'mangadex','comic_id':'filter-read', 'title':'已读作品', 'cover':'', 'unread_count':0},
                {'source':'copymanga','comic_id':'filter-other', 'title':'其他作品', 'cover':'', 'unread_count':1,
                 'last_check_error':'自检目录超时'}]
            _app.app.view_functions[_key] = lambda: jsonify({'favorites':_rows})
        """.trimIndent())
        patched = true
        rule.activityRule.scenario.recreate()
        Unit
    }

    @After fun cleanup() {
        if (patched) exec("_app.app.view_functions[_key] = _original")
        if (::comic.isInitialized) {
            comic.cleanup()
            assertTrue(!comic.exists())
            assertTrue(comic.libraryEntryCount() == 0)
            assertTrue(comic.historyEntryCount() == 0)
        }
        if (::endpoint.isInitialized) MangaFavoriteStartupCheck.release(endpoint.instanceId)
    }

    @Test fun retryFailureFromFilteredShelf() {
        exec("""
            _retry_key = next(k for k in _app.app.view_functions if k.endswith('.api_manga_favorites_check_updates'))
            _original_retry = _app.app.view_functions[_retry_key]
            _retry_calls = []
            def _test_retry(source=None, comic_id=None):
                _retry_calls.append((source, comic_id))
                if (source, comic_id) != ('copymanga', 'filter-other'):
                    return jsonify({'ok':False}), 400
                _rows[2].pop('last_check_error', None)
                return jsonify({'ok':True, 'started':1})
            _app.app.view_functions[_retry_key] = _test_retry
        """.trimIndent())
        try {
            rule.openCachedShelf()
            rule.onNodeWithText("收藏").performClick()
            rule.waitUntil(30_000) { nodes("检查失败") > 0 }
            rule.onNodeWithText("检查失败").performClick()
            rule.waitUntil(5_000) { nodes("其他作品") > 0 && nodes("已读作品") == 0 }
            rule.onNodeWithText("重试这部").performClick()
            rule.waitUntil(20_000) { nodes("没有符合当前筛选的收藏") > 0 }
            exec("assert _retry_calls == [('copymanga', 'filter-other')], _retry_calls")
        } finally {
            exec("_app.app.view_functions[_retry_key] = _original_retry")
        }
    }

    @Test fun inboxChecksChangesOpensExactChapterAndClearsNoticeAfterReading() {
        exec("""
            import tempfile, time, json
            from pathlib import Path
            from server import manga_api as _api
            _old_file, _old_check = _api.MANGA_FAV_FILE, _api._manga_check_one
            _tmp = tempfile.TemporaryDirectory()
            _api.MANGA_FAV_FILE = str(Path(_tmp.name) / 'favorites.json')
            _cid = '${comic.comicIdValue}'
            Path(_api.MANGA_FAV_FILE).write_text(json.dumps({'mangadex:'+_cid: {'title':'自检漫画', 'ts':1}}))
            _catalog = [{'id':'ch-1','name':'第 1 话 起'}]
            _api._manga_check_one = lambda *a, **kw: {'ok':True, '_catalog_chapters':list(_catalog)}
            _c = _app.app.test_client()
            def _check_fixture():
                assert _c.post('/api/manga/favorites/check-updates/mangadex/'+_cid).status_code == 200
                for i in range(500):
                    if not _c.get('/api/manga/favorites/check-updates/status').json['running']: break
                    time.sleep(.01)
                assert _c.get('/api/manga/favorites/check-updates/status').json['succeeded'] == 1
        """.trimIndent())
        try {
            exec("_check_fixture(); _catalog.append({'id':'ch-2','name':'第 2 话 承'})")
            rule.openCachedShelf()
            rule.onNodeWithText("收藏").performClick()
            rule.waitUntil(30_000) { nodes("追更收件箱") > 0 }
            rule.onNodeWithTag("open_manga_inbox").performClick()
            rule.waitUntil(20_000) { nodes("暂无新增正篇") > 0 }
            rule.onNodeWithText("检查收藏").performClick()
            rule.waitUntil(20_000) { nodes("第 2 话 承") > 0 }
            rule.onNodeWithTag("inbox_kind_extra").performClick()
            rule.waitUntil(15_000) { nodes("暂无新增番外") > 0 }
            rule.onNodeWithTag("inbox_kind_main").performClick()
            rule.waitUntil(15_000) { nodes("阅读这话") > 0 }
            rule.onNodeWithText("已缓存", useUnmergedTree = true).assertExists()
            rule.onNodeWithText("下载这话").assertDoesNotExist()
            rule.onNodeWithText("阅读这话").performClick()
            try {
                rule.waitUntil(30_000) {
                    listOf("manga_pages", "manga_pager").any { tag ->
                        rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty()
                    }
                }
            } catch (e: androidx.compose.ui.test.ComposeTimeoutException) {
                throw AssertionError(rule.onRoot().printToString(maxDepth = 12), e)
            }
            Shell.run("input keyevent KEYCODE_BACK")
            rule.waitUntil(20_000) { nodes("暂无新增正篇") > 0 }
            val history = runBlocking { gateway.httpText(endpoint.port, "/api/manga/history") }
            val entry = EngineData.mangaHistory(history.body).single { it.comicId == comic.comicIdValue }
            org.junit.Assert.assertEquals(setOf(SelfTestComic.CH2_ID), entry.readChapterIds)
            rule.onNodeWithTag("inbox_kind_gap").performClick()
            rule.waitUntil(10_000) { nodes("第 1 话 起") > 0 }
        } finally {
            exec("_api._manga_check_one = _old_check; _api.MANGA_FAV_FILE = _old_file; _tmp.cleanup()")
        }
    }

    @Test fun firstUnreadOpensSelectedChapterAndSavesItsIdentity() {
        rule.openCachedShelf()
        rule.onNodeWithText("收藏").performClick()
        val action = "读首个未读 · 第 2 话 承"
        rule.waitUntil(30_000) { nodes(action) > 0 }
        rule.onNodeWithText(action).performClick()
        rule.waitUntil(30_000) {
            listOf("manga_pages", "manga_pager").any { tag ->
                rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty()
            }
        }
        Shell.run("input keyevent KEYCODE_BACK")
        rule.waitUntil(20_000) { nodes(action) > 0 }
        val history = runBlocking { gateway.httpText(endpoint.port, "/api/manga/history") }
        assertTrue("读取已保存的章节失败：HTTP ${history.code}", history.ok)
        val entry = EngineData.mangaHistory(history.body).single { it.comicId == comic.comicIdValue }
        org.junit.Assert.assertEquals(1, entry.idx)
        org.junit.Assert.assertEquals(setOf(SelfTestComic.CH2_ID), entry.readChapterIds)
    }

    @Test fun unreadSearchEmptyClearAndReturnKeepStableSelection() {
        rule.openCachedShelf()
        rule.onNodeWithText("收藏").performClick()
        rule.onNodeWithTag("shelf_tab_2").assertIsSelected()
        rule.waitUntil(30_000) {
            rule.onAllNodesWithTag("favorite_filter_query").fetchSemanticsNodes().isNotEmpty()
        }
        rule.onNodeWithText("全部 3").assertExists()
        if (androidx.test.platform.app.InstrumentationRegistry.getArguments()
                .getString("captureUi") == "true") {
            rule.mainClock.advanceTimeBy(600)
            rule.waitForIdle()
            val automation = androidx.test.platform.app.InstrumentationRegistry
                .getInstrumentation().uiAutomation
            android.os.ParcelFileDescriptor.AutoCloseInputStream(automation.executeShellCommand(
                "screencap -p /sdcard/Download/webnovel-shelf-tabs-qa.png"
            )).use { it.readBytes() }
        }
        rule.onNodeWithTag("favorite_filter_unread").performClick()
        rule.onNodeWithTag("favorite_filter_unread").assertIsSelected()
        assertTrue(nodes("已读作品") == 0)
        rule.onNodeWithTag("favorite_filter_query").performTextReplacement("自检 MangaDex")
        assertTrue(nodes("其他作品") == 0)
        rule.onNodeWithText("自检漫画 未读").performClick()
        rule.waitUntil(30_000) { nodes("查找章节") > 0 }
        rule.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("manga_detail_more"))
        rule.onNodeWithTag("manga_detail_more").performClick()
        rule.onNodeWithText("从书库移除").assertExists()
        rule.onNodeWithTag("copy_catalog_report").performScrollTo().performClick()
        rule.waitUntil(10_000) { nodes("章节核对信息已复制（含作品名与章节 ID，无图片）；请确认后分享。") > 0 }
        rule.waitUntil(5_000) { nodes("从书库移除") == 0 }
        rule.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("manga_detail_more"))
        rule.onNodeWithTag("manga_detail_more").performClick()
        rule.onNodeWithText("从书库移除").performScrollTo().assertIsDisplayed().performClick()
        try {
            rule.waitUntil(5_000) { nodes("从书库移除？") == 1 }
        } catch (failure: androidx.compose.ui.test.ComposeTimeoutException) {
            throw AssertionError(rule.onRoot().printToString(), failure)
        }
        rule.onNodeWithText("从书库移除？").assertIsDisplayed()
        rule.onNodeWithTag("remove_keep_files").assertExists()
        rule.onNodeWithText("取消").performClick()
        assertTrue("取消管理操作不能移除本地漫画", comic.libraryEntryCount() == 1)
        rule.waitUntil(5_000) { nodes("从书库移除？") == 0 }
        rule.onNodeWithContentDescription("返回").performClick()
        rule.onNodeWithTag("detail_pane_title").assertTextContains("漫画详情")
        rule.runOnUiThread { rule.activity.onBackPressedDispatcher.onBackPressed() }
        rule.waitUntil(30_000) {
            rule.onAllNodesWithTag("favorite_filter_query").fetchSemanticsNodes().isNotEmpty()
        }
        rule.onNodeWithTag("favorite_filter_query").assertTextContains("自检 MangaDex")
        rule.onNodeWithTag("shelf_tab_2").assertIsSelected()
        rule.onNodeWithTag("favorite_filter_unread").assertIsSelected()
        rule.onNodeWithTag("favorite_filter_query").performTextReplacement("不存在")
        rule.onNodeWithText("没有符合当前筛选的收藏").assertExists()
        rule.onNodeWithText("清除筛选").performClick()
        rule.onNodeWithText("自检漫画 未读").assertExists()
        rule.onNodeWithText("已读作品").assertExists()
        rule.onNodeWithText("其他作品").assertExists()
        rule.onNodeWithTag("shelf_pager").performTouchInput { swipeRight() }
        rule.waitUntil(10_000) {
            runCatching { rule.onNodeWithTag("shelf_tab_1").assertIsSelected(); true }.getOrDefault(false)
        }
        rule.onNodeWithTag("shelf_pager").performTouchInput { swipeLeft() }
        rule.waitUntil(10_000) {
            runCatching { rule.onNodeWithTag("shelf_tab_2").assertIsSelected(); true }.getOrDefault(false)
        }
    }
}
