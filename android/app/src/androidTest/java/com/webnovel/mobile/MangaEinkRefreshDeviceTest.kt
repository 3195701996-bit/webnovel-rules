package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Color
import android.view.View
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.UUID
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.abs

class MangaEinkRefreshDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedEmulator() {
            val context = InstrumentationRegistry.getInstrumentation().targetContext
            check(context.packageName.endsWith(".einkqa"))
            check(Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderEinkPolicy")
        }
    }
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val ctx get() = ui.activity.applicationContext
    private val id = UUID.randomUUID().toString()
    private val calls = AtomicInteger()
    private val recorder = EinkPanel { root ->
        assertTrue(root === root.rootView && root.hasWindowFocus())
        calls.incrementAndGet()
    }
    private val colors = (0..5).map { Color.rgb(52 + it * 26, 148, 75) }
    private val pages = colors.map { color ->
        val bitmap = Bitmap.createBitmap(200, 480, Bitmap.Config.ARGB_8888).apply { eraseColor(color) }
        ByteArrayOutputStream().use { out ->
            bitmap.compress(Bitmap.CompressFormat.JPEG, 96, out)
            bitmap.recycle()
            out.toByteArray()
        }
    }
    private var source: MangaPrefetchFixture? = null
    private var gateway: EngineGateway? = null
    private var loader: ImageLoader? = null
    private var files: File? = null
    private val settings get() = ctx.getSharedPreferences("manga_eink_refresh", Context.MODE_PRIVATE)
    @Before fun reset() { settings.edit().clear().commit() }
    @After fun close() {
        ui.activityRule.scenario.close()
        loader?.let(::releaseEngineImageLoader)
        gateway?.close()
        source?.close()
        files?.deleteRecursively()
    }

    class PublicViewContract(context: Context) : View(context) {
        companion object {
            const val EINK_WAVEFORM_MODE_GC16 = 2
            const val EINK_UPDATE_MODE_FULL = 32
        }
        var mode = 0
        fun invalidate(updateMode: Int) { mode = updateMode }
    }

    @Test fun publicFirmwareSignatureUsesGc16AndFullTogether() {
        ui.runOnUiThread {
            val view = PublicViewContract(ctx)
            requireNotNull(mobiscribePanel(PublicViewContract::class.java)).fullRefresh(view)
            assertEquals(34, view.mode)
            assertNull(mobiscribePanel()) // Real Android framework of the stock emulator.
        }
    }

    @Test fun ordinaryAndroidExplainsUnavailableCapabilityWithoutFrequencyControl() {
        ui.setContent { MaterialTheme { MangaImageSettingsButton(rememberMangaImageControls()) } }
        ui.onNodeWithTag("manga_image_settings").performClick()
        ui.onNodeWithText("当前屏幕未提供兼容的 GC16 整屏刷新接口。").assertIsDisplayed()
        ui.onNodeWithTag("eink_refresh_options").assertDoesNotExist()
    }

    private fun waitNode(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 12_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }
    private fun pixels(description: String, color: Int) {
        val match = hasContentDescription(description)
        ui.waitUntil("decoded $description", 12_000) {
            if (ui.onAllNodes(match, useUnmergedTree = true).fetchSemanticsNodes().size != 1) false else {
                val map = ui.onNode(match, useUnmergedTree = true).captureToImage().toPixelMap()
                val rgb = map[map.width / 2, map.height / 2].toArgb()
                abs(Color.red(rgb) - Color.red(color)) < 4 && abs(Color.green(rgb) - Color.green(color)) < 4
            }
        }
        ui.waitForIdle()
    }

    private fun mountPager(fixture: MangaPrefetchFixture, local: Boolean = false) {
        val api = EngineGateway(ctx).also { gateway = it }
        val images = engineImageLoader(ctx, fixture.endpoint).also { loader = it }
        ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(horizontalPaging = true, wideSpreads = false, mangaPrefetchPages = 0))
        ui.setContent { MaterialTheme { CompositionLocalProvider(LocalEinkPanel provides recorder) {
            MangaReaderScreen(api, fixture.endpoint, fixture.source, id, 0, 1, images, {}, localCatalog = local)
        } } }
    }

    @Test fun onlinePagerRefreshesOnThirdActualChangeAfterFailedPageRecovers() {
        val fixture = MangaPrefetchFixture("technical", id, 6, true) { pages[it] }.also { source = it }
        val fail = AtomicBoolean(true)
        fixture.imageStatus = { if (it.path!!.endsWith("/1") && fail.get()) 503 else 200 }
        mountPager(fixture)
        val pager = waitNode(hasTestTag("manga_pager"))
        pixels("第 1 页", colors[0])
        pager.performTouchInput { click(center) }
        waitNode(hasTestTag("manga_image_settings")).performClick()
        ui.onNodeWithTag("eink_refresh_options").performScrollTo().performClick()
        ui.onNodeWithText("应用翻页间隔").performScrollTo().performClick()
        assertEquals(3, settings.getInt("interval", 0))
        ui.onNodeWithText("完成").performClick()
        ui.waitForIdle()
        pager.performScrollToIndex(1)
        waitNode(hasTestTag("manga_page_retry_1"))
        assertEquals(0, calls.get())
        fail.set(false)
        ui.onNodeWithTag("manga_page_retry_1").performClick()
        pixels("第 2 页", colors[1])
        pager.performScrollToIndex(5) // Jumping four page numbers is one displayed change.
        pixels("第 6 页", colors[5])
        assertEquals(0, calls.get())
        pager.performScrollToIndex(2)
        pixels("第 3 页", colors[2])
        ui.waitUntil(5000) { calls.get() == 1 }
        pager.performScrollToIndex(2)
        ui.waitForIdle()
        assertEquals(1, calls.get())
    }

    @Test fun guidedLocalCatalogCountsDecodedPagesAcrossWindowsButNotPanels() {
        val fixture = MangaPrefetchFixture("technical", id, 6) { pages[it] }.also { source = it }
        fixture.panelResponse = { uri, _, _ ->
            val direction = uri.getQueryParameter("direction")
            """{"ok":true,"direction":"$direction","panels":[{"x":0,"y":0,"w":0.5,"h":1},{"x":0.5,"y":0,"w":0.5,"h":1}]}"""
        }
        settings.edit().putInt("interval", 1).commit()
        mountPager(fixture, local = true)
        pixels("第 1 页", colors[0])
        ui.onNodeWithTag("manga_pager").performTouchInput { click(center) }
        waitNode(hasTestTag("panel_guide_open") and isEnabled()).performScrollTo().performClick()
        waitNode(hasText("第 1 页 · 第 1/2 格"))
        ui.onNodeWithText("下一格").performClick()
        waitNode(hasText("第 1 页 · 第 2/2 格"))
        assertEquals(0, calls.get())
        ui.onNodeWithText("下一格").performClick()
        waitNode(hasText("第 2 页 · 第 1/2 格"))
        ui.waitUntil(5000) { calls.get() == 1 }
        ui.onNodeWithText("返回整页").performClick()
        pixels("第 2 页", colors[1])
        assertEquals(1, calls.get())
    }

    @Test fun diskReaderRefreshesOnceOnChangingToAnotherReadableChapter() {
        val dir = File(OfflineStore.runtimeDir(ctx), "manga/downloads/technical/$id").also { files = it }
        val catalog = JSONArray()
        for ((index, key) in listOf("a", "b", "c").withIndex()) {
            val chapter = File(dir, key).apply { mkdirs() }
            // The disk catalog recognizes the JPEG signature; Coil must still reject its body.
            val image = if (key == "b") ByteArray(4096) { 65 }.also { pages[index].copyInto(it, endIndex = 3) }
                else pages[index]
            File(chapter, "0000.jpg").writeBytes(image)
            catalog.put(JSONObject().put("id", key).put("name", key.uppercase()))
        }
        File(dir, "_info.json").writeText(JSONObject().put("chapters", catalog).toString())
        val images = engineImageLoader(ctx, null).also { loader = it }
        ui.setContent { MaterialTheme { CompositionLocalProvider(LocalEinkPanel provides recorder) {
            OfflineMangaReaderScreen("technical", id, images, startChapterId = "a", onBack = {})
        } } }
        pixels("0000.jpg", colors[0])
        waitNode(hasTestTag("manga_image_settings")).performClick()
        ui.onNodeWithTag("eink_refresh_options").performScrollTo().performClick()
        ui.onNodeWithText("每次换章刷新").performScrollTo().performClick()
        assertEquals(-1, settings.getInt("interval", 0))
        ui.onNodeWithText("完成").performClick()
        ui.waitForIdle()
        assertEquals(0, calls.get())
        waitNode(hasText("下一话") and hasClickAction()).performClick()
        waitNode(hasText("图片读取失败"))
        assertEquals(0, calls.get())
        waitNode(hasText("下一话") and hasClickAction()).performClick()
        pixels("0000.jpg", colors[2])
        ui.waitUntil(5000) { calls.get() == 1 }
    }

    @Test fun firmwareRejectionStopsFurtherRequests() {
        ui.setContent { androidx.compose.material3.Text("阅读窗口") }
        ui.onNodeWithText("阅读窗口").assertIsDisplayed()
        ui.waitUntil("阅读窗口已取得焦点", 5000) { ui.activity.window.decorView.hasWindowFocus() }
        var attempts = 0
        ui.runOnUiThread {
            val refresh = MangaEinkRefresh(ctx, EinkPanel { attempts++; throw SecurityException() })
            refresh.select(1)
            for (page in 1..4) refresh.displayed(ui.activity.window.decorView, "chapter", page)
            assertEquals(1, attempts)
            assertTrue(refresh.rejected)
            assertFalse(refresh.supported)
        }
    }
}
