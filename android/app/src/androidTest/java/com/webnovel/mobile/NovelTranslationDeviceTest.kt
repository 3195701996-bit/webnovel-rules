package com.webnovel.mobile

import android.view.ViewGroup
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.core.view.descendants
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit

class NovelTranslationDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private lateinit var web: WebView
    private fun js(code: String): String {
        val result = ArrayBlockingQueue<String>(1)
        ui.runOnUiThread { web.evaluateJavascript(code) { result.offer(it) } }
        return requireNotNull(result.poll(5, TimeUnit.SECONDS))
    }
    private fun until(code: String, timeout: Long = 60_000) = ui.waitUntil(code, timeout) { js(code) == "true" }

    @Test fun translateTwoChaptersAndReturnToTheNativeParagraph() {
        val setup = InstrumentationRegistry.getArguments().getString("translationModels")
        assumeTrue(setup in setOf("installed", "download"))
        val translationTimeout = if (setup == "download") 240_000L else 60_000L
        val context = ui.activity.applicationContext
        val key = "paragraph_" + UUID.randomUUID()
        val directory = File(context.filesDir, "runtime/books/$key")
        val gateway = EngineGateway(context)
        val train = "The train carried seventeen red bicycles across the river."
        val rain = "On Wednesday morning, the librarian put three red umbrellas by the window."
        try {
            val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            val models = JSONObject(runBlocking { gateway.httpText(ep.port, "/api/translation-models") }.body)
            for (pair in listOf("enzh", "enfr")) {
                assertEquals(setup == "installed", models.getJSONObject(pair).getBoolean("ready"))
            }
            val urls = listOf("urn:river:one", "urn:river:two")
            val chapters = JSONArray(urls.mapIndexed { i, url -> JSONObject().put("url", url).put("name", "日志 " + (i + 1)) })
            assertTrue(directory.mkdirs())
            File(directory, "_state.json").writeText(JSONObject().put("book", JSONObject().put("name", key))
                .put("chapters", chapters).put("completed", JSONArray(urls)).toString())
            val raw = (0 until 50).joinToString("\n") { "Day ${it + 1}. $train" }
            val first = File(directory, SelfTestBook.cacheKeyOf(urls.first()) + ".cache")
            first.writeText(raw)
            File(directory, SelfTestBook.cacheKeyOf(urls.last()) + ".cache").writeText(rain)
            ui.setContent { MaterialTheme { NovelReaderScreen(gateway, ep, key, 1, 0, {}) } }
            val body = hasTestTag("novel_chapter_body")
            ui.waitUntil(40_000) { ui.onAllNodes(body).fetchSemanticsNodes().isNotEmpty() }
            ui.onNode(body).performScrollToIndex(16)
            val mark = hasText("Day 16. $train") and hasAnyAncestor(body)
            val top = ui.onNode(mark).fetchSemanticsNode().boundsInRoot.top
            ui.onNodeWithText("目录", useUnmergedTree = true).performClick()
            ui.onNodeWithTag("translation_entry").performClick()
            ui.waitUntil("已授权的本机对照页", 30_000) {
                ui.runOnUiThread {
                    WindowInspector.getGlobalWindowViews().filterIsInstance<ViewGroup>()
                        .flatMap { it.descendants.filterIsInstance<WebView>().toList() }
                        .firstOrNull { it.url.orEmpty().contains("/paragraph-translation") }?.let { web = it }
                }
                ::web.isInitialized
            }
            until("document.querySelector('main section p')?.textContent === 'Day 16. $train'")
            if (setup == "download") until("document.querySelector('#start').textContent.includes('下载语言包')")
            js("document.querySelector('#start').click()")
            until("document.querySelector('section p:nth-child(2)')?.textContent.includes('自行车')", translationTimeout)
            js("const chapter=document.querySelector('#chapter');chapter.selectedIndex=1;chapter.onchange()")
            until("document.querySelector('section p:nth-child(2)')?.textContent.includes('伞')")
            js("const target=document.querySelector('#target');target.value='fr';target.onchange();document.querySelector('#start').click()")
            until("document.querySelector('section p:nth-child(2)')?.textContent.includes('parapluies')", translationTimeout)
            js("chapter.selectedIndex=0;chapter.onchange()")
            until("document.querySelector('section p')?.textContent === 'Day 16. $train' && document.querySelector('section p:nth-child(2)').textContent.includes('vélos')")
            ui.onNodeWithText("返回原文").performClick()
            assertEquals(top, ui.onNode(mark).fetchSemanticsNode().boundsInRoot.top, 1f)
            assertEquals(raw, first.readText())
        } finally {
            ui.activityRule.scenario.close()
            gateway.close()
            SelfTestBook(key).cleanupFixtureOnly()
        }
    }
}
