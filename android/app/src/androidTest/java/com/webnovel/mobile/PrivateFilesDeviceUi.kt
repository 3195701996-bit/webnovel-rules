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
import org.junit.Rule

abstract class PrivateFilesDeviceUi {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ins get() = InstrumentationRegistry.getInstrumentation()
    private lateinit var web: WebView
    private fun find(view: View): WebView? {
        if (view is WebView) return view
        if (view is ViewGroup) for (i in 0 until view.childCount) find(view.getChildAt(i))?.let { return it }
        return null
    }

    protected fun js(code: String): String {
        val result = ArrayBlockingQueue<String>(1)
        ins.runOnMainSync { web.evaluateJavascript(code) { result.offer(it) } }
        return requireNotNull(result.poll(5, TimeUnit.SECONDS))
    }
    protected fun until(code: String) = ui.waitUntil(code, 25_000) { js(code) == "true" }

    protected fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 35_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }

    protected fun openLocation(tag: String) {
        node(hasTestTag("nav_browse")).performClick()
        node(hasTestTag(tag)).performScrollTo().performClick()
        ui.waitUntil("私有目录页", 30_000) {
            var view: WebView? = null
            ins.runOnMainSync {
                view = WindowInspector.getGlobalWindowViews().mapNotNull(::find)
                    .firstOrNull { it.url.orEmpty().contains("/private-files") }
            }
            view?.let { web = it }
            view != null
        }
        until("document.querySelector('#locations')?.textContent.length > 0")
    }

    protected fun readSecondChapterTwice() {
        ui.novelInfoNode(hasText("查看目录")).performClick()
        node(hasText("第2章 归航", substring=true) and hasClickAction()).performClick()
        node(hasText("灯船回到第二座浮标。", substring=true)).assertIsDisplayed()
        ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
        node(hasTestTag("book_detail_list"))
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        node(hasText("灯船回到第二座浮标。", substring=true)).assertIsDisplayed()
    }
}
