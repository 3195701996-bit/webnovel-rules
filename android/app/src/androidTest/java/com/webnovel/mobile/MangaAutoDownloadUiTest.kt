package com.webnovel.mobile

import android.content.Context
import android.graphics.drawable.ColorDrawable
import android.net.Uri
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.lifecycle.Lifecycle
import coil.ImageLoader
import coil.decode.DataSource
import coil.intercept.Interceptor
import coil.request.SuccessResult
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** #019. Exercise the actual detail and favorite buttons with in-memory survey editions and cover. */
@RunWith(AndroidJUnit4::class)
class MangaAutoDownloadUiTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    private data class Edition(val source: String, val id: String) {
        val favoritePath get() = "/api/manga/favorites/${Uri.encode(source)}/${Uri.encode(id)}"
        val settingPath get() = "$favoritePath/auto-download"
        fun row() = JSONObject().put("source", source).put("comic_id", id).put("title", "三角网复测图志")
    }

    private val east = Edition("survey-east", "测幅 07+校正")
    private val west = east.copy(source = "survey-west")
    private val retired = east.copy(id = "撤回测幅")
    private val imported = east.copy(source = "local_cbz")
    private val editions = listOf(east, west, retired, imported)
    private val current = mutableStateOf(east)
    private val autoDownloadSwitch = hasText("自动下载新章") and
        SemanticsMatcher.expectValue(SemanticsProperties.Role, Role.Switch)
    private lateinit var gateway: SurveyGateway
    private lateinit var images: ImageLoader

    private fun setting(enabled: Boolean = false, baseline: Boolean = false, pending: Int = 0,
                        error: String = "", available: Boolean = true) =
        HttpText(200, JSONObject().put("available", available).put("enabled", enabled)
            .put("baseline_pending", baseline).put("pending_count", pending).put("last_error", error).toString())

    private inner class SurveyGateway(context: Context) : EngineGateway(context) {
        override fun favoriteUndoWriter(ep: EngineEndpoint): MangaSearchGateway = this
        val favorites = mutableSetOf<Edition>()
        val settings = mutableMapOf<Edition, HttpText>()
        val reads = mutableListOf<Edition>()
        val writes = mutableListOf<Pair<Edition, Boolean>>()
        var membershipResponse: HttpText? = null
        val membershipReads = mutableListOf<Edition>()
        var fullListReads = 0
        var detailsRead = 0
        var nextRead: (suspend () -> HttpText)? = null
        var nextWrite: ((Edition, Boolean) -> HttpText)? = null

        override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
            val membership = editions.find { it.favoritePath == path }
            if (membership != null) {
                membershipReads.add(membership)
                return membershipResponse ?: HttpText(200, JSONObject().put("favorite", membership in favorites).toString())
            }
            if (path == "/api/manga/favorites") {
                fullListReads++
                return HttpText(200, JSONObject().put("favorites", JSONArray(favorites.map { it.row() })).toString())
            }
            if (path.startsWith("/api/manga/history?")) return HttpText(200, """{"history":[]}""")
            if (path.startsWith("/api/manga/download/status?")) return HttpText(200, """{"status":"idle"}""")
            if (path.contains("/chapter/")) return HttpText(200, """{"pages":[]}""")
            val edition = editions.firstOrNull { it.settingPath == path }
            if (edition != null) {
                check(edition in favorites && edition != imported)
                reads.add(edition)
                val once = nextRead
                nextRead = null
                return once?.invoke() ?: settings[edition] ?: setting()
            }
            val book = editions.single { mangaPath(it.source, it.id) == path.substringBefore('?') }
            detailsRead++
            val chapters = JSONArray().put(JSONObject().put("id", "traverse").put("name", "导线闭合复测"))
            return HttpText(200, book.row().put("chapters", chapters).put("downloaded", JSONArray().put("traverse"))
                .put("local_only", path.contains("catalog=local")).toString())
        }

        override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
            val body = JSONObject(requireNotNull(json))
            if (path == "/api/manga/favorites") {
                val book = editions.single { it.source == body.getString("source") && it.id == body.getString("comic_id") }
                favorites.add(book)
                return HttpText(200, """{"ok":true,"favorited":true}""")
            }
            val book = editions.single { it.settingPath == path }
            check(book in favorites && book != imported && body.length() == 1)
            val enabled = body.get("enabled") as Boolean
            writes.add(book to enabled)
            val once = nextWrite
            nextWrite = null
            return once?.invoke(book, enabled) ?: setting(enabled, baseline = enabled).also { settings[book] = it }
        }

        override suspend fun httpDelete(port: Int, path: String, auth: Boolean): HttpText {
            val book = editions.single { it.favoritePath + "?undo=1" == path }
            check(favorites.remove(book))
            settings.remove(book)
            return HttpText(200, """{"ok":true,"removed":true,"undo_token":"test-receipt","undo_seconds":15}""")
        }
    }

    private fun open(local: Boolean = false, setup: SurveyGateway.() -> Unit = {}) {
        gateway = SurveyGateway(ui.activity).apply(setup)
        images = ImageLoader.Builder(ui.activity).diskCache(null).components {
            add(Interceptor { chain ->
                SuccessResult(ColorDrawable(android.graphics.Color.BLUE), chain.request, DataSource.MEMORY)
            })
        }.build()
        ui.setContent {
            MaterialTheme {
                val density = LocalDensity.current.density
                CompositionLocalProvider(LocalDensity provides Density(density, fontScale = 1.5f)) {
                    Box(Modifier.fillMaxSize()) {
                        Box(Modifier.width(300.dp)) {
                            val book = current.value
                            MangaDetailScreen(gateway, EngineEndpoint("survey", 1, ""), book.source, book.id,
                                images, {}, { _, _, _, _, _, _ -> }, {}, localCatalog = local)
                        }
                    }
                }
            }
        }
    }

    @After fun close() {
        ui.activityRule.scenario.close()
        if (::images.isInitialized) images.shutdown()
        if (::gateway.isInitialized) gateway.close()
        editions.forEach { MangaReadCache.invalidate(it.source, it.id) }
    }

    private fun find(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        try {
            ui.waitUntil(10_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        } catch (timeout: ComposeTimeoutException) {
            val requests = ui.runOnIdle { "GET ${gateway.reads}, POST ${gateway.writes}" }
            throw AssertionError("Missing ${matcher.description} for ${current.value}. $requests\n" +
                ui.onRoot().printToString(maxDepth = 12), timeout)
        }
        return ui.onNode(matcher)
    }
    private fun click(label: String) {
        if (label == "取消收藏" || label == "收藏") {
            if (ui.onAllNodes(hasTestTag("detail_pane_title") and hasText("更多操作")).fetchSemanticsNodes().isNotEmpty()) {
                pressDetailBack()
            }
        }
        find(hasText(label) and hasClickAction() and isEnabled()).performScrollTo().performClick()
    }
    private fun toggle(): SemanticsNodeInteraction {
        ui.openMangaDetailTools()
        return find(autoDownloadSwitch and isEnabled()).performScrollTo().assertIsDisplayed()
    }
    private fun select(book: Edition) = ui.runOnIdle { current.value = book }

    private fun assertOffSummary() {
        toggle().assertIsOff()
        find(hasText("开启后，下次检查成功时会记住当前目录，以后只下载新章。")).performScrollTo().assertIsDisplayed()
        ui.onNodeWithText("同名待核", substring = true).assertDoesNotExist()
        ui.onNodeWithText("已有任务可在下载页管理", substring = true).assertDoesNotExist()
    }

    @Test fun retryOnlyReadsTheSelectedEditionAndKeepsTheCatalogOpen() {
        open(local = true) {
            favorites.add(east)
            membershipResponse = HttpText(200, """{"favorite":"false"}""")
        }
        find(hasText("重试读取收藏") and isEnabled())
        ui.onNodeWithTag("manga_read_primary").assertIsEnabled()
        ui.runOnIdle {
            assertEquals(listOf(east), gateway.membershipReads)
            assertEquals(0, gateway.fullListReads)
            gateway.membershipResponse = null
        }
        find(hasText("重试读取收藏") and isEnabled()).performScrollTo().performClick()
        find(hasText("取消收藏") and isEnabled())
        ui.runOnIdle {
            assertEquals(listOf(east, east), gateway.membershipReads)
            assertEquals(1, gateway.detailsRead)
            assertEquals(0, gateway.fullListReads)
            assertTrue(east in gateway.favorites)
        }
    }

    @Test fun olderEngineReadsFullListIfMembershipEndpointIsMissing() {
        open {
            favorites.add(west)
            membershipResponse = HttpText(405, "{}")
        }
        find(hasText("收藏") and isEnabled())
        select(west)
        find(hasText("取消收藏") and isEnabled())
        ui.runOnIdle {
            assertEquals(listOf(east, west), gateway.membershipReads)
            assertEquals(2, gateway.fullListReads)
        }
    }

    @Test fun optInIsPerEditionAndRefavoritingStartsOff() {
        open { favorites.add(west) }
        find(hasText("收藏") and isEnabled())
        ui.onNode(autoDownloadSwitch).assertDoesNotExist()
        ui.runOnIdle { assertTrue(gateway.reads.isEmpty()) }

        click("收藏")
        assertOffSummary()
        toggle().assertHeightIsAtLeast(48.dp).performClick()
        toggle().assertIsOn()
        find(hasText("等待建立基线", substring = true)).performScrollTo().assertIsDisplayed()
        find(hasText("同名待核", substring = true)).performScrollTo().assertIsDisplayed()
        find(hasText("已有任务可在下载页管理", substring = true)).performScrollTo().assertIsDisplayed()

        select(west)
        toggle().assertIsOff()
        select(east)
        toggle().assertIsOn().performClick()
        assertOffSummary()
        toggle().performClick()
        click("取消收藏")
        find(hasText("收藏") and isEnabled())
        ui.onNode(autoDownloadSwitch).assertDoesNotExist()
        click("收藏")
        toggle().assertIsOff()
        ui.runOnIdle { assertEquals(listOf(east to true, east to false, east to true), gateway.writes) }
    }

    @Test fun favoriteChangeKeepsTheRemoveConfirmationConnectedToTheMenu() {
        open { favorites.add(west) }
        click("收藏")

        for (edition in listOf(east, west)) {
            select(edition)
            toggle().assertIsOff()
            ui.openMangaDetailTools()
            find(hasText("从书库移除") and hasClickAction() and isEnabled())
                .performScrollTo().assertIsDisplayed().performClick()
            find(hasText("从书库移除？") and hasAnyAncestor(isDialog())).assertIsDisplayed()
            ui.onNodeWithTag("remove_keep_files").assertHasClickAction()
            find(hasText("取消") and hasClickAction() and hasAnyAncestor(isDialog()))
                .assertIsDisplayed().performClick()
            ui.onNodeWithTag("remove_keep_files").assertDoesNotExist()
            ui.runOnIdle { assertTrue(edition in gateway.favorites) }
        }
    }

    @Test fun malformedReadAndUnconfirmedSavesCanBeRetriedWithoutDuplicateWrites() {
        open {
            favorites.add(east)
            nextRead = { HttpText(200, """{"enabled":"false","available":true}""") }
            nextWrite = { _, _ -> HttpText(503, """{"error":"测区目录暂时锁定"}""") }
        }
        ui.openMangaDetailTools()
        find(hasText("响应格式异常", substring = true))
        ui.onNode(autoDownloadSwitch).assertDoesNotExist()
        click("重试读取自动下载状态")
        toggle().assertIsOff().performClick()
        find(hasText("开启结果未确认 · 测区目录暂时锁定"))
        ui.onNode(autoDownloadSwitch).assertIsOff().assertIsNotEnabled()
        click("重试开启")
        toggle().assertIsOn()

        ui.runOnIdle {
            gateway.nextWrite = { book, enabled ->
                gateway.settings[book] = setting(enabled)
                HttpText(502, """{"error":"测区回执丢失"}""")
            }
        }
        toggle().performClick()
        find(hasText("关闭结果未确认 · 测区回执丢失"))
        click("重试关闭")
        toggle().assertIsOff()
        ui.runOnIdle { assertEquals(listOf(east to true, east to true, east to false), gateway.writes) }
    }

    @Test fun backgroundCheckProgressAndFailureAreReadBackWithoutSubmittingDownloads() {
        open(local = true) {
            favorites.add(east)
            settings[east] = setting(true, baseline = true)
        }
        toggle().assertIsOn()
        find(hasText("等待建立基线", substring = true))
        ui.activityRule.scenario.moveToState(Lifecycle.State.CREATED)
        gateway.settings[east] = setting(true, pending = 2, error = "测幅索引暂时锁定")
        ui.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
        find(hasText("目录基线已建立。")).performScrollTo().assertIsDisplayed()
        find(hasText("待入队 2 章，下次收藏检查时重试。")).performScrollTo().assertIsDisplayed()
        find(hasText("测幅索引暂时锁定", substring = true)).performScrollTo().assertIsDisplayed()

        ui.activityRule.scenario.moveToState(Lifecycle.State.CREATED)
        gateway.settings[east] = setting(true)
        ui.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
        toggle().assertIsOn()
        ui.waitUntil(10_000) { ui.onAllNodesWithText("待入队", substring = true).fetchSemanticsNodes().isEmpty() }
        ui.onNodeWithText("测幅索引暂时锁定", substring = true).assertDoesNotExist()
        ui.runOnIdle { assertTrue(gateway.writes.isEmpty()) }
    }

    @Test fun lateResponseCannotEnableAnotherEditionOrRestoreARemovedSubscription() {
        val started = CompletableDeferred<Unit>()
        val release = CompletableDeferred<Unit>()
        val delivered = CompletableDeferred<Unit>()
        open {
            favorites.addAll(listOf(east, west))
            nextRead = {
                started.complete(Unit)
                withContext(NonCancellable) {
                    release.await()
                    delivered.complete(Unit)
                    setting(true, pending = 9)
                }
            }
        }
        try {
            ui.waitUntil(10_000) { started.isCompleted }
            select(west)
            toggle().assertIsOff()
        } finally {
            release.complete(Unit)
        }
        ui.waitUntil(10_000) { delivered.isCompleted }
        toggle().assertIsOff()
        ui.onNodeWithText("待入队", substring = true).assertDoesNotExist()
        select(east)

        val reread = CompletableDeferred<Unit>()
        val finish = CompletableDeferred<Unit>()
        val previousSubscriptionReturned = CompletableDeferred<Unit>()
        toggle().assertIsOff()
        click("取消收藏")
        ui.runOnIdle {
            gateway.nextRead = {
                reread.complete(Unit)
                withContext(NonCancellable) {
                    finish.await()
                    previousSubscriptionReturned.complete(Unit)
                    setting(true)
                }
            }
        }
        click("收藏")
        try {
            ui.waitUntil(10_000) { reread.isCompleted }
            click("取消收藏")
            click("收藏")
            toggle().assertIsOff()
        } finally {
            finish.complete(Unit)
        }
        ui.waitUntil(10_000) { previousSubscriptionReturned.isCompleted }
        toggle().assertIsOff()
        ui.runOnIdle { assertTrue(gateway.writes.isEmpty()) }
    }

    @Test fun unavailableAndImportedEditionsHaveNoSwitch() {
        open(local = true) {
            favorites.addAll(listOf(east, retired, imported))
            settings[retired] = setting(available = false)
        }
        toggle().assertIsOff()
        select(retired)
        find(hasText("取消收藏") and isEnabled())
        ui.openMangaDetailTools()
        ui.runOnIdle { assertTrue(retired in gateway.reads) }
        ui.onNode(autoDownloadSwitch).assertDoesNotExist()
        select(imported)
        find(hasText("取消收藏") and isEnabled())
        ui.openMangaDetailTools()
        ui.onNode(autoDownloadSwitch).assertDoesNotExist()
        ui.runOnIdle {
            assertTrue(imported !in gateway.reads)
            assertTrue(gateway.writes.isEmpty())
        }
    }
}
