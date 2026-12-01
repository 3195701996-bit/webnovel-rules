package com.webnovel.mobile

import android.content.pm.ActivityInfo
import android.content.res.Configuration
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID

class NovelCatalogScopeUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    private fun find(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(30_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(matcher).onFirst()
    }
    private fun click(text: String) = find(hasText(text) and hasClickAction()).performClick()
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun detailRow(name: String) =
        find(hasTestTag("book_detail_list")).performScrollToNode(hasText(name))

    @Test fun sparseShelfFullHistoryAndRotationKeepTheirChapterIdentities() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val ctx = ui.activity.applicationContext
        val key = "scope_" + UUID.randomUUID()
        val root = OfflineStore.runtimeDir(ctx)
        val dir = File(root, "books/$key")
        val title = "水文记录 " + key.takeLast(6)
        fun url(n: Int) = "local://$key/$n"
        fun name(n: Int) = "观测单元 $n"
        fun body(n: Int) = "本地实测正文 $n"
        val engine = EngineGateway(ctx)
        try {
            val ep = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
            check(dir.mkdirs())
            val rows = JSONArray()
            for (n in 1..5) {
                rows.put(JSONObject().put("url", url(n)).put("name", name(n)))
                if (n in listOf(2, 5)) File(dir, OfflineStore.cacheKeyOf(url(n)) + ".cache").writeText(body(n))
            }
            File(dir, "_state.json").writeText(JSONObject().put("book", JSONObject().put("name", title))
                .put("chapters", rows).toString())
            val path = bookPath(key, "/progress")
            val missing = JSONObject().put("idx", 4).put("pct", 71).put("name", name(4)).put("chapter_url", url(4))
            assertTrue(runBlocking { engine.httpPost(ep.port, path, missing.toString()) }.ok)
            fun saved() = JSONObject(runBlocking { engine.httpText(ep.port, path) }.body)
            ui.activityRule.scenario.recreate()
            ui.openCachedShelf()
            find(hasTestTag("shelf_cached_list")).performScrollToNode(hasText(title))
            click(title)
            find(hasText("本地目录 · 2 章"))
            find(hasText("请从本地目录选章")).assertIsNotEnabled()
            click("查看完整目录")
            detailRow(name(4))
            assertEquals(url(4), saved().getString("chapter_url"))
            assertEquals(71, saved().getInt("pct"))
            back()
            detailRow(name(2))
            click(name(2))
            find(hasText(body(2)))
            find(hasText("上一章") and hasClickAction()).assertIsNotEnabled()
            click("下一章")
            find(hasText(body(5)))
            ui.activityRule.scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE }
            ui.waitUntil(20_000) { ctx.resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE }
            find(hasText(body(5)))
            click("目录")
            find(hasText("目录（2 章）"))
            find(hasText(name(2)) and hasAnyAncestor(hasTestTag("toc_list")))
            ui.onNode(hasText(name(4)) and hasAnyAncestor(hasTestTag("toc_list"))).assertDoesNotExist()
            click("关闭")
            click("上一章")
            find(hasText(body(2)))
            back()
            find(hasTestTag("book_detail_list"))
            assertEquals(url(2), saved().getString("chapter_url"))
            back()
            find(hasTestTag("shelf_tab_0")).performClick()
            click(title)
            detailRow(name(4))
            click(name(4))
            find(hasText("在线获取本章", substring = true))
        } finally {
            ui.activityRule.scenario.close()
            engine.close()
            SelfTestBook(key).cleanupFixtureOnly()
        }
    }
}
