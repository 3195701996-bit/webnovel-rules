package com.webnovel.mobile

import android.graphics.Color
import android.net.Uri
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import kotlinx.coroutines.runBlocking
import org.junit.*
import java.io.File
import kotlin.math.abs

/** Cross-reader fixture files are produced by test_panel_edits_web and staged in QA private storage. */
class PanelExchangeDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = ui.activity.applicationContext
    private lateinit var gateway: EngineGateway
    private lateinit var endpoint: EngineEndpoint
    private lateinit var loader: ImageLoader
    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 20000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun click(text: String) = node(hasText(text) and hasClickAction() and isEnabled()).performClick()
    private fun open(name: String) {
        val file = File(ctx.filesDir, name)
        val key = runBlocking { uploadDocument(ctx, endpoint, Uri.fromFile(file),
            "/api/manga/import?filename=$name") }.getString("key")
        if (name == "plain-panels.cbz") {
            // Each run starts with the fixture's four inferred frames.
            for (root in mangaMediaRoots(OfflineStore.runtimeDir(ctx))) {
                val draft = File(root, "local_cbz/$key/.panel-edits.json")
                check(!draft.exists() || draft.delete())
            }
        }
        ui.activityRule.scenario.onActivity { it.setContent { MaterialTheme {
            OfflineMangaReaderScreen("local_cbz", key, loader, startPage = 1) {}
        } } }
        ui.openMangaReaderTools()
    }
    @Before fun setup() {
        Assume.assumeTrue(ctx.packageName.endsWith(".inboxqa") &&
            InstrumentationRegistry.getArguments().getString("panelExchange") == "1")
        gateway = EngineGateway(ctx)
        endpoint = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        loader = engineImageLoader(ctx, endpoint)
    }
    @After fun finish() {
        if (::loader.isInitialized) {
            ui.activityRule.scenario.onActivity { it.setContent {} }
            releaseEngineImageLoader(loader)
            gateway.close()
        }
    }
    @Test fun webCopyShowsFiveCorrectPanels() {
        open("web-panels.cbz")
        node(hasTestTag("panel_guide_open") and isEnabled()).performScrollTo().performClick()
        val colors = listOf("#865998","#c99c5e","#6d939b","#749069","#ad7886")
        colors.forEachIndexed { i, color ->
            node(hasText("第 1 页 · 第 ${i+1}/5 格")).assertIsDisplayed()
            val pixels = node(hasTestTag("panel_pixels")).captureToImage().toPixelMap()
            val actual = pixels[pixels.width/2, pixels.height/2].toArgb()
            val expected = Color.parseColor(color)
            Assert.assertTrue("第 ${i+1} 格像素 ${Integer.toHexString(actual)} 应为 $color",
                listOf(0,8,16).all { abs(((actual ushr it) and 255) - ((expected ushr it) and 255)) < 5 })
            if (i < 4) click("下一格")
        }
    }
    @Test fun correctPlainCbzAndExportThroughDocuments() {
        open("plain-panels.cbz")
        click("校正本页分镜")
        node(hasText("原第 1 页 · 第 1 / 4 格"))
        click("左右拆分")
        click("推后一格")
        node(hasText("原第 1 页 · 第 2 / 5 格"))
        click("保存本页校订")
        node(hasText("本页校订已保存"))
        click("导出全书校订副本")
        ui.pickDocumentNode { it.className == "android.widget.ImageButton" &&
                it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        ui.pickDownloadsRoot()
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
                it.text?.toString()?.lowercase() in setOf("save", "保存") }
        node(hasText("已保存全书校订副本"))
    }
}
