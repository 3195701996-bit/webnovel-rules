package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.graphics.Rect
import android.util.Base64
import android.util.Log
import android.view.ViewGroup
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.core.view.descendants
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.math.abs
import kotlin.math.roundToInt

class MangaTranslationDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private lateinit var web: WebView

    private val setup get() = InstrumentationRegistry.getArguments().getString("translationModels")

    @Before fun isolatedModels() {
        Assume.assumeTrue(ctx.packageName.endsWith(".inboxqa") &&
            setup in setOf("installed", "download"))
    }

    private fun js(script: String): String {
        val queue = ArrayBlockingQueue<String>(1)
        ui.runOnUiThread { web.evaluateJavascript(script) { queue.offer(it) } }
        return requireNotNull(queue.poll(10, TimeUnit.SECONDS))
    }

    private fun node(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 40_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(matcher)[0]
    }

    private fun click(label: String) = node(hasText(label) and hasClickAction() and isEnabled()).performClick()

    private fun fixture(book: SelfTestComic, filename: String, art: String): File {
        val dir = File(ctx.filesDir, "runtime/manga/downloads/${book.sourceKey}/${book.comicIdValue}/${SelfTestComic.CH1_ID}")
        return File(dir, filename).apply {
            inst.context.assets.open("translation031/$art.png").use { writeBytes(it.readBytes()) }
        }
    }

    private fun open(number: Int, disk: Boolean, vertical: Boolean) {
        if (disk) click("操作栏布局") else if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) {
            node(hasTestTag("manga_pager")).performTouchInput { click(center) }
        }
        node(hasTestTag("dialogue_open") and isEnabled()).performScrollTo().performClick()
        if (vertical) node(hasTestTag("dialogue_vertical")).performScrollTo().performClick()
        node(hasTestTag("dialogue_text"))
        node(hasText("画内翻译") and isEnabled()).performScrollTo().performClick()
        ui.waitUntil("本页画内翻译", 20_000) {
            ui.runOnUiThread {
                WindowInspector.getGlobalWindowViews().filterIsInstance<ViewGroup>()
                    .flatMap { it.descendants.filterIsInstance<WebView>().toList() }
                    .firstOrNull { it.url.orEmpty().endsWith("/manga-translation/index.html") }
                    ?.also { web = it } != null
            }
        }
        ui.waitUntil("第 $number 页的语言包", 30_000) {
            js("document.querySelector('#page')?.textContent === '原第 $number 页' && !document.querySelector('#toggle').disabled") == "true"
        }
    }

    private fun canvas(): Bitmap {
        val encoded = js("document.querySelector('canvas').toDataURL().split(',')[1]").trim('"')
        val png = Base64.decode(encoded, Base64.DEFAULT)
        return requireNotNull(BitmapFactory.decodeByteArray(png, 0, png.size))
    }

    /** Sample the composited WebView from the device display, excluding changing native controls. */
    private fun capture(): Bitmap {
        val dims = JSONArray(js("(()=>{const r=document.querySelector('canvas').getBoundingClientRect();return [r.x,r.y,r.width,r.height,innerWidth]})()"))
        val pos = IntArray(2)
        val scale = ui.runOnUiThread { web.getLocationOnScreen(pos); web.width / dims.getDouble(4) }
        // JS completion may lead the compositor by several frames on the emulator.
        val presented = ArrayBlockingQueue<Boolean>(1)
        ui.runOnUiThread {
            web.postVisualStateCallback(0, object : WebView.VisualStateCallback() {
                override fun onComplete(requestId: Long) {
                    web.postOnAnimation { web.postOnAnimation { web.postOnAnimation { presented.offer(true) } } }
                }
            })
            web.invalidate()
        }
        assertEquals(true, presented.poll(10, TimeUnit.SECONDS))
        val screen = inst.uiAutomation.takeScreenshot()
        val out = Bitmap.createBitmap(screen, pos[0] + (dims.getDouble(0)*scale).roundToInt(),
            pos[1] + (dims.getDouble(1)*scale).roundToInt(), (dims.getDouble(2)*scale).roundToInt(),
            (dims.getDouble(3)*scale).roundToInt())
        screen.recycle()
        return out
    }

    private fun shot(name: String, visible: (Bitmap) -> Boolean): Bitmap {
        // takeScreenshot reads the last presented SurfaceFlinger buffer, which can
        // still be the prior WebView frame even after a visual state callback.
        var frame = capture()
        val deadline = android.os.SystemClock.elapsedRealtime() + 15_000
        while (!visible(frame) && android.os.SystemClock.elapsedRealtime() < deadline) {
            frame.recycle()
            frame = capture()
        }
        File(ctx.cacheDir, "031-$name.png").outputStream().use { frame.compress(Bitmap.CompressFormat.PNG, 100, it) }
        assertTrue("屏幕未显示预期画面 $name", visible(frame))
        return frame
    }

    private fun bitmapDiff(a: Bitmap, b: Bitmap, vertical: Boolean, display: Boolean = false): List<Int> {
        assertEquals(a.width, b.width)
        assertEquals(a.height, b.height)
        val regions = if (vertical) listOf(Rect(515,52,590,266), Rect(164,269,243,489))
            else listOf(Rect(75,125,315,190), Rect(323,375,615,444))
        val counts = IntArray(3)
        val row = IntArray(a.width)
        val other = IntArray(a.width)
        for (y in 0 until a.height) {
            a.getPixels(row, 0, a.width, 0, y, a.width, 1)
            b.getPixels(other, 0, b.width, 0, y, b.width, 1)
            for (x in row.indices) if (row[x] != other[x]) {
                // The GPU compositor rounds antialiased edge channels by one level between frames.
                if (display && abs(Color.red(row[x])-Color.red(other[x])) <= 1 &&
                    abs(Color.green(row[x])-Color.green(other[x])) <= 1 &&
                    abs(Color.blue(row[x])-Color.blue(other[x])) <= 1) continue
                val index = regions.indexOfFirst { it.contains(x*800/a.width, y*720/a.height) }
                counts[index+1]++
            }
        }
        return counts.toList()
    }

    private fun verify(art: String, number: Int, disk: Boolean, target: String, words: List<String>) {
        val vertical = art == "vertical"
        open(number, disk, vertical)
        js("document.querySelector('#target').value='$target';document.querySelector('#target').onchange()")
        assertEquals(setup == "download", js("document.querySelector('#toggle').textContent.includes('下载语言包')") == "true")
        val initial = canvas()
        val before = shot("$art-before") { it.getPixel(10, 10) == initial.getPixel(10, 10) }
        js("document.querySelector('#toggle').click()")
        try {
            ui.waitUntil("本机模型译文", if (setup == "download") 240_000 else 60_000) {
                js("document.querySelector('ol').children.length === 2") == "true"
            }
        } catch (e: AssertionError) {
            throw AssertionError(js("document.body.innerText"), e)
        }
        val rows = JSONArray(js("Array.from(document.querySelectorAll('ol li'),li=>li.textContent)"))
        for (i in words.indices) assertTrue(rows.toString(), rows.getString(i).contains(words[i], true))
        val translated = canvas()
        val raw = bitmapDiff(initial, translated, vertical)
        assertEquals(raw.toString(), 0, raw[0])
        assertTrue(raw.toString(), raw.drop(1).all { it > 150 })
        val on = shot("$art-on") { bitmapDiff(before, it, vertical, display = true).drop(1).all { n -> n > 150 } }
        val diff = bitmapDiff(before, on, vertical, display = true)
        Log.i("Manga031", "$art $rows canvas $raw display $diff [outside, first, second]")
        assertEquals(diff.toString(), 0, diff.first())
        assertTrue(diff.toString(), diff.drop(1).all { it > 150 })
        js("document.querySelector('#toggle').click()")
        shot("$art-off") { bitmapDiff(before, it, vertical, display = true) == listOf(0,0,0) }
        assertEquals("关闭后应逐像素还原", listOf(0,0,0), bitmapDiff(initial, canvas(), vertical))
        js("document.querySelector('#toggle').click()")
        assertEquals("再开启应逐像素重现", listOf(0,0,0), bitmapDiff(translated, canvas(), vertical))
        shot("$art-again") { bitmapDiff(on, it, vertical, display = true) == listOf(0,0,0) }
        click("返回对白")
        click("返回原页")
    }

    @Test fun serviceBookTwoPages() {
        val book = SelfTestComic()
        book.create()
        val first = fixture(book, "0000.jpg", "harbour")
        val second = fixture(book, "0001.jpg", "garden")
        val bytes = listOf(first.readBytes(), second.readBytes())
        val gateway = EngineGateway(ctx)
        val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        val loader = engineImageLoader(ctx, ep)
        try {
            ReaderPrefs.save(ctx, ReaderPrefs.load(ctx).copy(horizontalPaging = true, wideSpreads = false, mangaPrefetchPages = 0))
            ui.setContent { MaterialTheme {
                MangaReaderScreen(gateway, ep, book.sourceKey, book.comicIdValue, 0, 1, loader, {}, localCatalog = true)
            } }
            node(hasContentDescription("第 1 页"))
            verify("harbour", 1, false, "zh", listOf("河", "车"))
            node(hasContentDescription("第 1 页")).performTouchInput { click(percentOffset(.85f,.46f)) }
            node(hasContentDescription("第 2 页"))
            verify("garden", 2, false, "fr", listOf("arbre", "lune"))
            node(hasContentDescription("第 2 页"))
            assertArrayEquals(bytes[0], first.readBytes())
            assertArrayEquals(bytes[1], second.readBytes())
        } finally {
            ui.activityRule.scenario.close()
            releaseEngineImageLoader(loader)
            gateway.close()
            book.cleanup()
        }
    }

    @Test fun diskBookVerticalAtSamePageNumber() {
        val book = SelfTestComic()
        book.create()
        val original = fixture(book, "0000.jpg", "vertical")
        val bytes = original.readBytes()
        val loader = ImageLoader.Builder(ctx).build()
        try {
            ui.setContent { MaterialTheme { OfflineMangaReaderScreen(book.sourceKey, book.comicIdValue, loader) {} } }
            node(hasContentDescription("0000.jpg"))
            verify("vertical", 1, true, "en", listOf("moon", "window"))
            node(hasContentDescription("0000.jpg"))
            assertArrayEquals(bytes, original.readBytes())
        } finally {
            ui.activityRule.scenario.close()
            loader.shutdown()
            book.cleanup()
        }
    }
}
