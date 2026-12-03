package com.webnovel.mobile

import android.content.ContentValues
import android.graphics.Color
import android.provider.MediaStore
import android.view.KeyEvent
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import kotlin.math.abs
import kotlinx.coroutines.runBlocking
import org.junit.*
import org.junit.Assert.*

class PublisherDialogueDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            val target = InstrumentationRegistry.getInstrumentation().targetContext
            Assume.assumeTrue(target.packageName.endsWith(".acbfqa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderAcbf167")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = ui.activity.applicationContext
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var loader: ImageLoader
    private val green = Color.rgb(91,128,68)
    private val red = Color.rgb(176,70,54)
    private val blue = Color.rgb(41,79,146)

    @Before fun connect() {
        gateway = EngineGateway(ctx)
        ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        loader = engineImageLoader(ctx, ep)
        ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(horizontalPaging = true, wideSpreads = false, mangaPrefetchPages = 0))
    }

    @After fun close() {
        ui.activityRule.scenario.onActivity { it.setContent {} }
        if (::loader.isInitialized) releaseEngineImageLoader(loader)
        gateway.close()
    }

    private fun importSample(plain: Boolean = false): String {
        val resolver = ctx.contentResolver
        val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, if (plain) "plain.cbz" else "harbour.cbz")
            put(MediaStore.MediaColumns.MIME_TYPE, "application/zip")
        }))
        try {
            InstrumentationRegistry.getInstrumentation().context.assets.open("harbour.cbz").use { input ->
                requireNotNull(resolver.openOutputStream(uri)).use { output ->
                    if (plain) ZipInputStream(input).use { src -> ZipOutputStream(output).use { dst ->
                        while (true) {
                            val entry = src.nextEntry ?: break
                            if (entry.name.endsWith(".acbf")) continue
                            dst.putNextEntry(ZipEntry(entry.name))
                            src.copyTo(dst)
                            dst.closeEntry()
                        }
                    } } else input.copyTo(output)
                }
            }
            return (runBlocking { importDocument(ctx, ep, uri) } as Dest.MangaDetail).comicId
        } finally { resolver.delete(uri, null, null) }
    }

    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        try {
            ui.waitUntil(20_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        } catch (e: ComposeTimeoutException) {
            throw AssertionError("等待 $m\n" + ui.onAllNodes(isRoot()).printToString(), e)
        }
        return ui.onAllNodes(m)[0]
    }

    private fun click(t: String) = node(hasText(t) and hasClickAction() and isEnabled()).performClick()

    private fun open(id: String, disk: Boolean = false) {
        ReaderPrefs.setBookDirection(ctx,"local_cbz",id,"auto")
        ui.activityRule.scenario.onActivity { it.setContent { MaterialTheme {
            if (disk) OfflineMangaReaderScreen("local_cbz", id, loader, startPage = 1) {}
            else MangaReaderScreen(gateway,ep,"local_cbz",id,0,1,loader,{},localCatalog=true)
        } } }
        if (disk) click("操作栏布局") else {
            node(hasContentDescription("第 1 页"))
            ui.tapReaderCenterAndShowControls()
        }
        node(hasTestTag("panel_guide_open") and isEnabled()).performScrollTo().performClick()
    }

    private fun frame(p: Int, i: Int, color: Int) {
        node(hasText("第 " + p + " 页 · 第 " + i + "/3 格")).assertIsDisplayed()
        val map = node(hasTestTag("panel_pixels")).captureToImage().toPixelMap()
        val pixel = map[map.width/2,map.height/2].toArgb()
        assertTrue("pixel=$pixel expected=$color", listOf(0,8,16).all { s ->
            abs(((pixel ushr s) and 255) - ((color ushr s) and 255)) < 5
        })
    }

    private fun whiteSamples(): Int {
        val image = node(hasTestTag("panel_pixels")).captureToImage().toPixelMap()
        var white = 0
        for (x in 0 until image.width step 8) for (y in 0 until image.height step 8) {
            if (image[x,y].toArgb() == Color.WHITE) white++
        }
        return white
    }

    @Test fun authoredOrderRtlLanguageAndWholePage() {
        open(importSample())
        frame(1,1,green)
        val image = node(hasTestTag("panel_pixels")).captureToImage().toPixelMap()
        val scale = minOf(image.width/400f, image.height/150f)
        val x = (image.width/2 + 184*scale).toInt()
        val y = (image.height/2 - 63*scale).toInt()
        assertEquals(Color.BLACK, image[x,y].toArgb())
        click("书内对白 · 原图"); click("zh")
        node(hasText("本页没有 zh 对白，显示原图。")).assertIsDisplayed()
        node(hasTestTag("panel_pixels")).performTouchInput { swipeRight() }
        frame(1,2,red)
        ControllerInput.press(KeyEvent.KEYCODE_DPAD_LEFT)
        frame(1,3,blue)
        click("下一格"); frame(2,1,blue)
        node(hasText("蓝灯已亮。")).assertIsDisplayed()
        val lettering = whiteSamples()
        click("书内对白 · zh"); click("原图")
        frame(2,1,blue)
        assertTrue("对白背景应覆盖原蓝色画格", lettering > whiteSamples() + 10)
        click("书内对白 · 原图"); click("en")
        frame(2,1,blue)
        node(hasText("Blue lamp lit.")).assertIsDisplayed()
        click("下一格"); frame(2,2,green)
        click("下一格"); frame(2,3,red)
        click("下一格")
        node(hasText("本页没有可用的出版者分镜，显示整页")).assertIsDisplayed()
        click("上一格"); frame(2,3,red)
    }

    @Test fun reopenImportedPagesWithEngineStopped() {
        val id = importSample()
        assertTrue(runBlocking { gateway.stopEngine() })
        open(id, disk = true)
        frame(1,1,green)
        repeat(3) { click("下一格") }
        frame(2,1,blue)
        click("书内对白 · 原图"); click("en")
        node(hasText("Blue lamp lit.")).assertIsDisplayed()
    }

    @Test fun plainCbzRetainsUsualGuide() {
        open(importSample(plain = true))
        ui.waitUntil(20_000) {
            ui.onAllNodes(hasText("未识别到画格，显示整页")
                or hasText("页 · 第", substring=true)).fetchSemanticsNodes().isNotEmpty()
        }
        ui.onNodeWithText("书内对白", substring=true).assertDoesNotExist()
        node(hasTestTag("panel_pixels")).assertIsDisplayed()
    }
}
