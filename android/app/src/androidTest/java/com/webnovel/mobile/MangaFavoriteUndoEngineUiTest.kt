package com.webnovel.mobile

import android.view.KeyEvent
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID

/** Native shelf and detail against the embedded shared service on an isolated emulator. */
class MangaFavoriteUndoEngineUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private lateinit var engine: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var comic: SelfTestComic
    private lateinit var first: FavoriteEdition
    private val second = FavoriteEdition("fixture-undo", UUID.randomUUID().toString())
    private val name = "河岸手记"
    private val secondName = "山脊手记"
    private val context get() = InstrumentationRegistry.getInstrumentation().targetContext

    private fun add(edition: FavoriteEdition, title: String) {
        val r = runBlocking { engine.httpPost(ep.port, "/api/manga/favorites", JSONObject()
            .put("source", edition.source).put("comic_id", edition.comicId).put("title", title).toString()) }
        assertTrue(r.body, r.ok && JSONObject(r.body).getBoolean("ok"))
    }

    private fun member(edition: FavoriteEdition): Boolean {
        val r = runBlocking { engine.httpText(ep.port, edition.path) }
        assertTrue(r.body, r.ok)
        return JSONObject(r.body).getBoolean("favorite")
    }

    private fun button(prefix: String, edition: FavoriteEdition): SemanticsNodeInteraction {
        val tag = "favorite_${prefix}:${edition.source}:${edition.comicId}"
        ui.waitUntil(10_000) { ui.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNodeWithTag(tag).performScrollTo().assertIsDisplayed()
    }

    private fun remove(edition: FavoriteEdition) {
        button("remove", edition).performClick()
        button("undo", edition)
        assertFalse(member(edition))
    }

    private fun text(label: String) {
        ui.waitUntil(10_000) { ui.onAllNodesWithText(label, substring = true).fetchSemanticsNodes().isNotEmpty() }
    }

    @Before fun seed() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        engine = EngineGateway(context)
        ep = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
        MangaFavoriteStartupCheck.claim(ep.instanceId)
        comic = SelfTestComic(resumeAtChapter = 2).also { it.create() }
        first = FavoriteEdition(comic.sourceKey, comic.comicIdValue)
        add(first, name)
        add(second, secondName)
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        ui.onNodeWithText("收藏").performClick()
        button("remove", first)
    }

    @After fun cleanup() {
        ui.activityRule.scenario.close()
        if (::first.isInitialized) for (edition in listOf(first, second))
            runBlocking { engine.httpDelete(ep.port, edition.path) }
        if (::comic.isInitialized) comic.cleanup()
        if (::engine.isInitialized) engine.close()
    }

    @Test fun independentReceiptsSurviveLeavingAndRecreation() {
        val media = File(context.filesDir, "runtime/manga/downloads/${first.source}/${first.comicId}/ch-2/0000.jpg")
        val bytes = media.readBytes()
        val history = File(context.filesDir, "runtime/manga/_history.json")
        val before = JSONObject(history.readText()).getJSONObject("${first.source}:${first.comicId}").toString()
        val policy = first.path + "/auto-download"
        val optIn = runBlocking { engine.httpPost(ep.port, policy, """{"enabled":true}""") }
        assertTrue(optIn.body, optIn.ok && JSONObject(optIn.body).getBoolean("enabled"))
        remove(first)
        remove(second)
        ui.onNodeWithText("最近阅读").performClick()
        ui.onNodeWithText("收藏").performClick()
        button("undo", first)
        ui.activityRule.scenario.recreate()
        val restore = button("undo", first)
        restore.assert(hasContentDescription("撤销移出《$name》（${first.source}）"))
        ui.onNode(hasText("《$name》", substring = true) and
            SemanticsMatcher.expectValue(SemanticsProperties.LiveRegion, LiveRegionMode.Polite)).assertExists()
        val keyboard = InstrumentationRegistry.getInstrumentation()
        val target = hasTestTag("favorite_undo:${first.source}:${first.comicId}") and isFocused()
        for (step in 1..32) {
            if (ui.onAllNodes(target).fetchSemanticsNodes().isNotEmpty()) break
            keyboard.sendKeyDownUpSync(KeyEvent.KEYCODE_TAB)
        }
        restore.assertIsFocused()
        keyboard.sendKeyDownUpSync(KeyEvent.KEYCODE_ENTER)
        button("remove", first)
        assertTrue(member(first))
        val restoredPolicy = runBlocking { engine.httpText(ep.port, policy) }
        assertTrue(restoredPolicy.body, restoredPolicy.ok && JSONObject(restoredPolicy.body).getBoolean("enabled"))
        assertFalse(member(second))
        // Another client re-follows. The older ticket must not overwrite that subscription.
        add(second, "另一客户端重新收藏")
        button("undo", second).performClick()
        text("收藏已变更")
        button("remove", second)
        assertTrue(member(second))
        val list = runBlocking { engine.httpText(ep.port, "/api/manga/favorites") }
        assertEquals("另一客户端重新收藏", EngineData.mangaFavorites(list.body).single { it.comicId == second.comicId }.title)
        assertArrayEquals(bytes, media.readBytes())
        assertEquals(before, JSONObject(history.readText()).getJSONObject("${first.source}:${first.comicId}").toString())
    }

    @Test fun failedRestoreCanRetryAndExpiryLeavesMembershipRemoved() {
        remove(first)
        val module = Python.getInstance().getModule("server.manga_favorite_undo")
        val original = module.get("restore")
        // Inject one store outage at the service boundary. The retry uses the real saved receipt.
        val globals = Python.getInstance().getModule("types").callAttr("ModuleType", "undo_storage_fixture")
        Python.getInstance().getModule("builtins").callAttr("exec",
            "def unavailable(*args): raise OSError('fixture unavailable')", globals.get("__dict__"))
        try {
            module.put("restore", globals.get("unavailable"))
            button("undo", first).performClick()
            text("无法恢复收藏")
            assertFalse(member(first))
        } finally { module.put("restore", original) }
        button("undo", first).performClick()
        button("remove", first)
        assertTrue(member(first))
        remove(second)
        ui.waitUntil(22_000) { ui.onAllNodesWithText("撤销期限已过", substring = true).fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag("favorite_undo:${second.source}:${second.comicId}").assertDoesNotExist()
        assertFalse(member(second))
    }

    @Test fun detailUsesTheSameReceiptOnReturningToShelf() {
        ui.onNodeWithText("已缓存").performClick()
        ui.onNodeWithTag("manga_cached:${first.source}:${first.comicId}").performClick()
        text("取消收藏")
        ui.onNodeWithText("取消收藏").performClick()
        button("undo", first)
        ui.onNodeWithContentDescription("返回").performClick()
        text("最近阅读")
        ui.waitUntil(10_000) { ui.onAllNodesWithText("收藏").fetchSemanticsNodes().size == 1 }
        ui.onNodeWithText("收藏").performClick()
        button("undo", first).performClick()
        button("remove", first)
        assertTrue(member(first))
    }

    @Test fun failedDeleteDoesNotOfferUndoAndServerCanInvalidateAReceipt() {
        val python = Python.getInstance()
        val module = python.getModule("server.manga_favorite_undo")
        val fixture = python.getModule("types").callAttr("ModuleType", "undo_failure_fixture")
        val original = module.get("remove")
        fixture.put("book", first.comicId)
        python.getModule("builtins").callAttr("exec", """
            from server import manga_favorite_undo as undo
            def unavailable(*args, **kwargs):
                raise OSError("fixture unavailable")
            def expire_book():
                with undo.manga_auto_download.lock:
                    receipt, = (r for r in undo._receipts.values() if r.identity[-1] == book)
                    receipt.deadline = 0
        """.trimIndent(), fixture.get("__dict__"))
        try {
            module.put("remove", fixture.get("unavailable"))
            button("remove", first).performClick()
            text("收藏保存失败")
            assertTrue(member(first))
            ui.onAllNodesWithText("撤销").assertCountEquals(0)
        } finally { module.put("remove", original) }
        remove(first)
        fixture.callAttr("expire_book")
        button("undo", first).performClick()
        text("凭据已失效")
        ui.onAllNodesWithText("撤销").assertCountEquals(0)
        assertFalse(member(first))
        assertTrue(member(second))
    }

    @Test fun rotationWhileDeleteReplyIsInFlightKeepsItsReceipt() {
        val python = Python.getInstance()
        val module = python.getModule("server.manga_favorite_undo")
        val globals = python.getModule("types").callAttr("ModuleType", "undo_rotation_fixture")
        val original = module.get("remove")
        globals.put("original", original)
        globals.put("book", first.comicId)
        python.getModule("builtins").callAttr("exec", """
            from threading import Event
            committed, release = Event(), Event()
            def delayed(path, source, cid, *args, **kwargs):
                result = original(path, source, cid, *args, **kwargs)
                if cid == book and kwargs.get("undo"):
                    committed.set()
                    release.wait(12)
                return result
        """.trimIndent(), globals.get("__dict__"))
        try {
            module.put("remove", globals.get("delayed"))
            button("remove", first).performClick()
            assertTrue(globals.get("committed")!!.callAttr("wait", 4).toBoolean())
            ui.activityRule.scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE }
            ui.waitUntil(6_000) { context.resources.configuration.orientation == Configuration.ORIENTATION_LANDSCAPE }
            text("最近阅读")
            globals.get("release")!!.callAttr("set")
            button("undo", first).performClick()
            ui.waitUntil(5_000) { member(first) }
        } finally {
            globals.get("release")!!.callAttr("set")
            module.put("remove", original)
            ui.activityRule.scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED }
        }
    }
}
