package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.Color
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import android.view.View
import android.view.ViewGroup
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test

/** The remote holds the real packages exported in test_private_book_transfer.py. */
class PrivateBookRetrievalDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun fixtureOnly() {
            val app = InstrumentationRegistry.getInstrumentation().targetContext
            assumeTrue(app.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderBooks082")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ins = InstrumentationRegistry.getInstrumentation()
    private lateinit var web: WebView
    private val title = "潮尺交接手册"
    private fun find(view: View): WebView? {
        if (view is WebView) return view
        if (view is ViewGroup) for (i in 0 until view.childCount) find(view.getChildAt(i))?.let { return it }
        return null
    }
    private fun js(script: String): String {
        val result = ArrayBlockingQueue<String>(1)
        ins.runOnMainSync { web.evaluateJavascript(script) { result.offer(it) } }
        return requireNotNull(result.poll(5, TimeUnit.SECONDS))
    }
    private fun until(script: String) = ui.waitUntil(script, 30_000) { js(script) == "true" }
    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 35_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onLast()
    }
    private fun readSecond() {
        ui.novelInfoNode(hasText("查看目录")).performClick()
        node(hasText("第二章 换班", substring = true) and hasClickAction()).performClick()
        node(hasText("西岸测量员复核了铜尺刻线。", substring = true)).assertIsDisplayed()
    }

    private fun connectDav() {
        node(hasTestTag("nav_browse")).performClick()
        node(hasTestTag("private_dav")).performScrollTo().performClick()
        ui.waitUntil("私有目录", 30_000) {
            var view: WebView? = null
            ins.runOnMainSync {
                view = WindowInspector.getGlobalWindowViews().mapNotNull(::find).firstOrNull { it.url.orEmpty().contains("/private-files") }
            }
            view?.let { web = it }
            view != null
        }
        until("document.querySelector('#locations')?.textContent.length > 0")
        js("""(() => {const f=document.querySelector('#connect'), e=f.elements;
            e.name.value='本人验收柜'; e.url.value='http://127.0.0.1:48682/cabinet/'+encodeURIComponent('港湾 图册')+'/';
            e.username.value='fixture'; e.password.value='local-only'; f.requestSubmit();})()""")
    }

    @Test fun receiveSplitCoverPackage() {
        connectDav()
        until("Array.from(document.querySelectorAll('#files button')).some(b => b.textContent.includes('港区测线'))")
        js("Array.from(document.querySelectorAll('#files button')).find(b => b.textContent.includes('港区测线')).click()")
        until("document.querySelector('#step').textContent.includes('确认后加入本机书库')")
        val runtime = File(ins.targetContext.filesDir, "runtime")
        val work = File(runtime, "manga/downloads/copymanga/harbour-m1")
        assertFalse(work.exists())
        js("document.querySelector('#publish').click()")
        until("!document.querySelector('#open').hidden")
        assertTrue(File(work, "cover.png").isFile && File(work, "survey/0000.png").isFile)
    }

    /** Run in a fresh app process after removing the DAV connection on the host. */
    @Test fun openSplitCoverPagesWithoutDav() {
        assertEquals("1", Shell.run("settings get global airplane_mode_on").trim())
        ui.openCachedShelf()
        val card = hasTestTag("manga_cached:copymanga:harbour-m1")
        node(hasTestTag("shelf_cached_list")).performScrollToNode(card)
        node(card).performClick()
        fun colorOnScreen(surface: SemanticsMatcher, color: Int) {
            val image = node(surface)
            ui.waitUntil("离线图像颜色", 25_000) {
                val pixels = image.captureToImage().toPixelMap()
                pixels[pixels.width / 2, pixels.height / 2].toArgb() == color
            }
        }
        colorOnScreen(hasTestTag("open_full_cover"), Color.rgb(0, 128, 128))
        val reader = hasTestTag("manga_read_primary")
        node(hasTestTag("manga_detail_list")).performScrollToNode(reader)
        node(reader).performClick()
        colorOnScreen(hasContentDescription("第 1 页"), Color.rgb(255, 215, 0))
    }

    @Test fun receiveFromOwnDavAndSaveReturnCopy() {
        connectDav()
        until("document.querySelector('#files').textContent.includes('水尺图版')")
        js("Array.from(document.querySelectorAll('#files button')).find(b=>b.textContent.includes('潮尺交接手册')).click()")
        until("document.querySelector('#step').textContent.includes('确认后加入本机书库')")
        val runtime = File(ins.targetContext.filesDir, "runtime")
        assertTrue(File(runtime, "books").listFiles().orEmpty().none { it.name.startsWith("local_") })
        js("document.querySelector('#publish').click()")
        until("!document.querySelector('#open').hidden")
        js("document.querySelector('#open').click()")
        readSecond()
        val original = File(runtime, "books").walk().single { it.name == "original.txt" }
        assertEquals("第一章 复零\n复测东岸基准点。\n第二章 换班\n西岸测量员复核了铜尺刻线。\n", original.readText())
        assertTrue(File(runtime, "manga/downloads").walk().none { it.name == "original.cbz" })
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        node(hasTestTag("book_detail_list"))
        ui.novelTool(hasText("转移这本书")).performClick()
        node(hasText("保存到我的 WebDAV")).performClick()
        node(hasText("保存到 本人验收柜")).performClick()
        node(hasText("已保存到所选位置：", substring = true)).assertExists()
    }

    @Test fun reopenAfterDavRemovedFromDevice() {
        val sentence = hasText("西岸测量员复核了铜尺刻线。", substring = true)
        val shelf = hasTestTag("nav_shelf")
        val detail = hasTestTag("book_detail_list")
        fun present(m: SemanticsMatcher) = ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        ui.waitUntil("冷启动恢复阅读器或书架", 45_000) { present(sentence) || present(shelf) || present(detail) }
        if (!present(sentence)) {
            if (!present(detail)) ui.openCachedNovel(title)
            ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        }
        node(sentence).assertIsDisplayed()
        val image = ins.uiAutomation.takeScreenshot()
        try {
            File(ins.targetContext.cacheDir, "privatebook082-offline.png").outputStream().use {
                image.compress(Bitmap.CompressFormat.PNG, 100, it)
            }
        } finally { image.recycle() }
    }
}
