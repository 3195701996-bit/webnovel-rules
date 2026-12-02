package com.webnovel.mobile

import android.view.View
import android.view.ViewGroup
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test

/** Uses tests/dav_fixture.py via adb reverse. The fixture stops serving after the selected TXT. */
class PrivateDavDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".davqa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderDav065")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ins get() = InstrumentationRegistry.getInstrumentation()
    private lateinit var web: WebView
    private fun find(view: View): WebView? {
        if (view is WebView) return view
        if (view is ViewGroup) for (i in 0 until view.childCount) find(view.getChildAt(i))?.let { return it }
        return null
    }

    private fun js(code: String): String {
        val result = ArrayBlockingQueue<String>(1)
        ins.runOnMainSync { web.evaluateJavascript(code) { result.offer(it) } }
        return requireNotNull(result.poll(5, TimeUnit.SECONDS))
    }
    private fun until(code: String) = ui.waitUntil(code, 25_000) { js(code) == "true" }

    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 35_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }

    @Test fun browseSelectAndResumeInNativeReaderAfterServerStops() {
        node(hasTestTag("nav_browse")).performClick()
        node(hasTestTag("private_dav")).performScrollTo().performClick()
        ui.waitUntil("WebDAV 目录页", 30_000) {
            var view: WebView? = null
            ins.runOnMainSync {
                view = WindowInspector.getGlobalWindowViews().mapNotNull(::find)
                    .firstOrNull { it.url.orEmpty().contains("/private-files") }
            }
            view?.let { web = it }
            view != null
        }
        until("document.querySelector('#locations')?.textContent.length > 0")
        js("""(() => { const f=document.querySelector('#connect'), e=f.elements;
            e.name.value='验收目录'; e.url.value='http://127.0.0.1:48665/cabinet/';
            e.username.value='fixture'; e.password.value='local-only'; f.requestSubmit(); })()""")
        until("document.querySelector('#files').textContent.includes('港湾 图册')")
        js("document.querySelector('#files button').click()")
        until("document.querySelector('#files').textContent.includes('流标观测.txt')")
        js("Array.from(document.querySelectorAll('#files button')).find(b=>b.textContent.includes('流标观测.txt')).click()")
        until("document.querySelector('#publish').hidden === false")
        js("document.querySelector('#publish').click()")
        until("!document.querySelector('#open').hidden")
        js("document.querySelector('#open').click()")
        ui.novelInfoNode(hasText("查看目录")).performClick()
        node(hasText("第2章 归航", substring=true) and hasClickAction()).performClick()
        node(hasText("灯船回到第二座浮标。", substring=true)).assertIsDisplayed()
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        node(hasTestTag("book_detail_list"))
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        node(hasText("灯船回到第二座浮标。", substring=true)).assertIsDisplayed()
    }
}
