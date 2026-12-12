package com.webnovel.mobile

import android.accessibilityservice.AccessibilityService
import android.content.Context
import android.content.ContextWrapper
import android.content.Intent
import android.content.res.Configuration
import android.util.DisplayMetrics
import android.view.ViewGroup
import android.webkit.WebView
import androidx.compose.foundation.layout.*
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.core.view.descendants
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.intent.IntentCallback
import androidx.test.runner.intent.IntentMonitorRegistry
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.util.UUID
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.math.roundToInt

class CachedShelfLayoutUiTest {
    private companion object {
        const val WIDTH_DP = 320
        const val HEIGHT_DP = 480
        const val FONT_SCALE = 1.8f
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val id = UUID.randomUUID().toString()
    private val title = "潮汐"
    private val localFile = "导入 TXT、EPUB 或 CBZ / CBR、PDF"
    private val tools = listOf(localFile, "打开本地授权书", "从文件夹导入", "在线书目", "导入单书转移包",
        "导入有声书（MP3、M4B、DAISY）", "合订 EPUB", "按时长选章", "批量改书目")
    private lateinit var gateway: EngineGateway

    @Before fun prepareHost() {
        assertEquals("仅在测试模拟器运行", "1", Shell.run("getprop ro.kernel.qemu").trim())
        ui.prepareEmptyReleaseHost()
    }

    // Control the shelf inventory without clearing any books. Child screens and WebView use the real engine.
    private fun render(hasBook: Boolean = true, hasHistory: Boolean = false) {
        val context = object : ContextWrapper(ui.activity) {
            override fun getSharedPreferences(name: String, mode: Int) =
                super.getSharedPreferences(if (name == "reading_pages") id else name, mode)
        }
        gateway = object : EngineGateway(context.applicationContext) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                val body = when (path) {
                    "/api/books" -> if (!hasBook) """{"books":[]}""" else
                        """{"books":[{"key":"survey","name":"$title","total":2,"done":2,"percent":100}]}"""
                    "/api/audiobooks" -> """{"books":[]}"""
                    "/api/manga/library" -> """{"comics":[]}"""
                    "/api/manga/history?view=timeline" -> if (hasHistory)
                        """{"history":[{"source":"survey","comic_id":"atlas","title":"海图"}]}""" else """{"history":[]}"""
                    "/api/manga/favorites" -> """{"favorites":[]}"""
                    "/api/manga/favorites/check-updates/status" ->
                        """{"running":false,"total":0,"checked":0,"succeeded":0,"failed":0}"""
                    else -> return super.httpText(port, path, auth)
                }
                return HttpText(200, body)
            }
        }
        val endpoint = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint.copy(instanceId = id)
        MangaFavoriteStartupCheck.claim(id)
        ui.setContent {
            BoxWithConstraints(Modifier.fillMaxSize().safeDrawingPadding(), contentAlignment = Alignment.TopEnd) {
                val scale = minOf(constraints.maxWidth.toFloat() / WIDTH_DP, constraints.maxHeight.toFloat() / HEIGHT_DP)
                val config = Configuration(LocalConfiguration.current).apply {
                    screenWidthDp = WIDTH_DP
                    screenHeightDp = HEIGHT_DP
                    smallestScreenWidthDp = WIDTH_DP
                    orientation = Configuration.ORIENTATION_PORTRAIT
                    densityDpi = (scale * DisplayMetrics.DENSITY_DEFAULT).roundToInt()
                    fontScale = FONT_SCALE
                }
                CompositionLocalProvider(LocalContext provides context, LocalConfiguration provides config,
                    LocalDensity provides Density(scale, FONT_SCALE)) {
                    Box(Modifier.size(WIDTH_DP.dp, HEIGHT_DP.dp).testTag("shelf_window")) {
                        MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                            AppShell(gateway, EngineState.Ready(endpoint), "", {})
                        }
                    }
                }
            }
        }
    }

    @After fun close() {
        ui.activityRule.scenario.close()
        MangaFavoriteStartupCheck.release(id)
        if (::gateway.isInitialized) gateway.close()
        inst.targetContext.deleteSharedPreferences(id)
    }

    private fun find(match: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(match.description, 30_000) {
            ui.onAllNodes(match).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onNode(match)
    }

    private fun clickTool(label: String) {
        find(hasText(label) and hasClickAction()).performScrollTo().assertIsDisplayed().performTouchInput { click() }
    }

    private fun cached() {
        find(hasTestTag("shelf_tab_1")).assertIsDisplayed().performClick()
        find(hasTestTag("shelf_cached_list")).assertIsDisplayed()
    }

    private fun SemanticsNodeInteraction.visibleBoundsOnScreen(): Rect {
        val node = assertIsDisplayed().fetchSemanticsNode()
        return ui.runOnIdle { node.boundsInWindow.translate(node.positionOnScreen - node.positionInWindow) }
    }

    private fun menu() {
        val shelf = ui.onNodeWithTag("shelf_window").visibleBoundsOnScreen()
        find(hasContentDescription("书架工具") and hasClickAction()).assertIsDisplayed().performTouchInput { click() }
        val item = find(hasText("导入与工具") and hasClickAction() and hasAnyAncestor(isPopup())).performScrollTo()
        // The dropdown has its own Android window. Tap a visible point shared with the compact shelf on screen.
        val hit = item.visibleBoundsOnScreen().intersect(shelf)
        assertTrue("菜单项在短屏内应有可点击区域：$hit", hit.width >= 1f && hit.height >= 1f)
        Shell.run("input tap ${hit.center.x} ${hit.center.y}")
        find(hasText("返回书架") and hasClickAction()).performScrollTo().assertIsDisplayed()
    }

    @Test fun shortLargeTypeShelfShowsEntireFirstBookTitleBeforeScrolling() {
        render()
        cached()
        ui.onNodeWithTag("shelf_window").assertWidthIsEqualTo(WIDTH_DP.dp).assertHeightIsEqualTo(HEIGHT_DP.dp)
        val shelf = hasTestTag("shelf_cached_list")
        val name = ui.onNode(hasText(title) and hasAnyAncestor(shelf), useUnmergedTree = true)
        val bounds = name.assertIsDisplayed().getUnclippedBoundsInRoot()
        val viewport = ui.onNode(shelf).getUnclippedBoundsInRoot()
        assertTrue("书名应完整落在已缓存首屏内", bounds.bottom > bounds.top &&
            bounds.top >= viewport.top && bounds.bottom <= viewport.bottom &&
            bounds.left >= viewport.left && bounds.right <= viewport.right)
        tools.forEach { ui.onNode(hasText(it) and hasClickAction()).assertDoesNotExist() }
        menu()
        val controls = tools.map { ui.onNode(hasText(it) and hasClickAction()).getUnclippedBoundsInRoot() }
        val window = ui.onNodeWithTag("shelf_window").getUnclippedBoundsInRoot()
        assertTrue("工具按钮应在窗口宽度内", controls.all { it.left >= window.left && it.right <= window.right })
        assertTrue("每项工具独占一行", controls.sortedBy { it.top }.zipWithNext().all { (a, b) -> a.bottom <= b.top })
        clickTool("返回书架")
        ui.onNodeWithTag("shelf_tab_1").assertIsSelected()
        name.assertIsDisplayed()
    }

    private fun verifyPicker(label: String, mime: String) {
        val intents = ArrayBlockingQueue<Intent>(1)
        val monitor = IntentMonitorRegistry.getInstance()
        val capture = IntentCallback { if (it.action == Intent.ACTION_OPEN_DOCUMENT) intents.offer(Intent(it)) }
        monitor.addIntentCallback(capture)
        try {
            clickTool(label)
            val launch = requireNotNull(intents.poll(8, TimeUnit.SECONDS)) { "$label 未打开文件选择器" }
            assertTrue("$label 文件类型", mime in launch.getStringArrayExtra(Intent.EXTRA_MIME_TYPES).orEmpty())
            ui.waitUntil(15_000) { inst.uiAutomation.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
            assertTrue(inst.uiAutomation.performGlobalAction(AccessibilityService.GLOBAL_ACTION_BACK))
            ui.waitUntil(15_000) { inst.uiAutomation.rootInActiveWindow?.packageName == inst.targetContext.packageName }
        } finally {
            monitor.removeIntentCallback(capture)
        }
    }

    @Test fun emptyShelfShortcutOpensLocalFilePicker() {
        render(hasBook = false)
        find(hasText("书架还是空的")).assertIsDisplayed()
        find(hasText("导入与工具") and hasClickAction()).assertIsDisplayed().performClick()
        verifyPicker(localFile, "application/pdf")
    }

    @Test fun historyWithoutDownloadsStillOffersImportOnCachedTab() {
        render(hasBook = false, hasHistory = true)
        cached()
        find(hasText("还没有已缓存的书")).assertIsDisplayed()
        ui.onNodeWithTag("empty_shelf_import").assertIsDisplayed().performClick()
        verifyPicker(localFile, "application/pdf")
    }

    @Test fun cachedShelfToolsLaunchAllNineDestinations() {
        render()
        cached()
        menu()
        verifyPicker(localFile, "text/plain")
        verifyPicker("打开本地授权书", "application/vnd.readium.lcp.license.v1.0+json")
        verifyPicker("导入单书转移包", "*/*")

        clickTool("从文件夹导入")
        find(hasText("授权文件夹")).assertIsDisplayed()
        find(hasText("返回") and hasAnyAncestor(isDialog())).assertIsDisplayed().performTouchInput { click() }
        clickTool("在线书目")
        find(hasTestTag("opds_catalog_list")).assertIsDisplayed()
        find(hasText("← 返回") and hasAnyAncestor(isDialog())).assertIsDisplayed().performTouchInput { click() }

        clickTool("合订 EPUB")
        find(hasText("保存 EPUB") and hasAnyAncestor(isDialog())).assertIsDisplayed()
        find(hasText("关闭") and hasAnyAncestor(isDialog())).assertIsDisplayed().performTouchInput { click() }
        clickTool("按时长选章")
        find(hasText("阅读速度") and hasClickAction()).assertIsDisplayed()
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }

        menu()
        verifyPicker("导入有声书（MP3、M4B、DAISY）", "audio/*")
        find(hasTestTag("shelf_cached_list")).assertIsDisplayed()
        menu()
        clickTool("批量改书目")
        val root = ui.activity.window.decorView as ViewGroup
        ui.waitUntil("批量书目页面已载入", 30_000) {
            val result = ArrayBlockingQueue<String>(1)
            val requested = ui.runOnUiThread {
                root.descendants.filterIsInstance<WebView>().singleOrNull()?.takeIf {
                    it.url?.let(android.net.Uri::parse)?.let { url ->
                        url.scheme == "http" && url.host == "127.0.0.1" && url.path == "/library" &&
                            url.getQueryParameter("view") == "bulk-metadata"
                    } == true
                }?.also {
                    it.evaluateJavascript("document.querySelector('#editions') !== null") { value -> result.offer(value) }
                } != null
            }
            requested && result.poll(2, TimeUnit.SECONDS) == "true"
        }
    }
}
