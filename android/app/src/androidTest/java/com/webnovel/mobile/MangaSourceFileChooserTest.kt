package com.webnovel.mobile

import android.content.ContentValues
import android.net.Uri
import android.provider.MediaStore
import android.view.View
import android.view.ViewGroup
import android.webkit.WebView
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.util.UUID
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Real production WebView, system Downloads picker and embedded registry in a disposable app. */
@RunWith(AndroidJUnit4::class)
class MangaSourceFileChooserTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private lateinit var web: WebView

    private fun webView(view: View): WebView? {
        if (view is WebView) return view
        if (view is ViewGroup) {
            for (i in 0 until view.childCount) webView(view.getChildAt(i))?.let { return it }
        }
        return null
    }

    private fun js(code: String): String {
        val result = ArrayBlockingQueue<String>(1)
        inst.runOnMainSync { web.evaluateJavascript(code) { result.offer(it) } }
        return requireNotNull(result.poll(5, TimeUnit.SECONDS)) { "WebView did not return: $code" }
    }

    private fun until(condition: String) = ui.waitUntil(20_000) { js(condition) == "true" }

    private fun pickFile(filename: String?) {
        val system = inst.uiAutomation
        ui.waitUntil(10_000) {
            var focused = false
            inst.runOnMainSync { focused = web.hasWindowFocus() && web.isShown }
            focused && js("document.visibilityState === 'visible'") == "true"
        }
        system.waitForIdle(300, 5000)
        js("document.querySelector('#file').scrollIntoView({block:'center',behavior:'instant'})")
        val drawn = CountDownLatch(1)
        inst.runOnMainSync {
            web.postVisualStateCallback(0, object : WebView.VisualStateCallback() {
                override fun onComplete(requestId: Long) { drawn.countDown() }
            })
        }
        assertTrue("File input was not drawn", drawn.await(5, TimeUnit.SECONDS))
        val point = JSONArray(js("""(() => {const r=document.querySelector('#file').getBoundingClientRect();
            return [(r.x+Math.min(24,r.width/2))*devicePixelRatio,(r.y+r.height/2)*devicePixelRatio];})()"""))
        val origin = IntArray(2)
        inst.runOnMainSync { web.getLocationOnScreen(origin) }
        Shell.run("input tap ${origin[0]+point.getInt(0)} ${origin[1]+point.getInt(1)}")
        ui.waitUntil(15_000) { system.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        system.waitForIdle(300, 5000)
        if (filename == null) {
            Shell.run("input keyevent KEYCODE_BACK")
        } else {
            if (system.rootInActiveWindow?.findAccessibilityNodeInfosByText(filename).orEmpty().none {
                    it.text?.toString() == filename }) {
                ui.pickDocumentNode { it.contentDescription?.toString() in
                    setOf("Show roots", "显示根目录", "显示根文件夹") }
                ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
            }
            ui.pickDocumentNode { it.text?.toString() == filename }
        }
        ui.waitUntil(15_000) { system.rootInActiveWindow?.packageName == inst.targetContext.packageName }
    }

    @Test fun installUpgradeAndRejectSourceTakeoverThroughDocumentsUi() {
        assumeTrue(inst.targetContext.packageName.endsWith(".source005qa") &&
            Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ui.waitUntil(90_000) { ui.onAllNodesWithText("设置").fetchSemanticsNodes().isNotEmpty() }
        ui.onAllNodesWithText("设置")[0].performClick()
        ui.onNodeWithText("打开网页诊断页").performScrollTo().performClick()
        ui.waitUntil(30_000) {
            var found: WebView? = null
            inst.runOnMainSync { found = webView(ui.activity.window.decorView) }
            found?.let { web = it } != null
        }
        for (href in listOf("/sources", "/manga-source-packages")) {
            val link = "document.querySelector('a[href=\"$href\"]')"
            until("!!$link")
            js("$link.click()")
        }
        until("!!document.querySelector('#file')")
        val suffix = UUID.randomUUID().toString().take(8)
        val packageId = "org.example.prints-$suffix"
        val docs = mutableListOf<Uri>()
        val resolver = inst.targetContext.contentResolver
        fun write(spec: JSONObject, version: Int): String {
            val name = "prints-$suffix-v$version.json"
            val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                put(MediaStore.MediaColumns.MIME_TYPE, "application/json")
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }))
            docs.add(uri)
            requireNotNull(resolver.openOutputStream(uri)).use { it.write(spec.toString().toByteArray()) }
            resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
            return name
        }
        val gateway = EngineGateway(inst.targetContext)
        try {
            val ep = (kotlinx.coroutines.runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            fun get(path: String): JSONObject {
                val reply = kotlinx.coroutines.runBlocking { gateway.httpText(ep.port, path) }
                assertTrue(reply.body.take(200), reply.ok)
                return JSONObject(reply.body)
            }
            fun entry(): JSONObject? {
                val rows = get("/api/manga-source-packages").getJSONArray("items")
                return (0 until rows.length()).map(rows::getJSONObject).singleOrNull { it.getString("packageId") == packageId }
            }
            val spec = get("/static/manga-sources/cleveland-prints.manga-source.json").put("packageId", packageId)
            pickFile(null)
            assertNull(entry())
            pickFile(write(spec, 1))
            until("!document.querySelector('#review').hidden && document.querySelector('#identity').textContent === '$packageId'")
            assertNull(entry())
            js("document.querySelector('#install').click()")
            ui.waitUntil(10_000) { entry()?.optInt("version") == 1 }
            val key = entry()!!.getString("source")
            val row = "Array.from(document.querySelectorAll('#installed li')).find(r=>r.textContent.includes('$packageId'))"
            until("!!($row)")
            js("($row).querySelector('button').click()")
            ui.waitUntil(10_000) { entry()?.getBoolean("enabled") == false }
            spec.put("version", 2).put("pageSize", 5)
            pickFile(write(spec, 2))
            until("!document.querySelector('#review').hidden && document.querySelector('#name').textContent.endsWith('v2')")
            js("document.querySelector('#install').click()")
            ui.waitUntil(10_000) { entry()?.optInt("version") == 2 }
            val upgraded = requireNotNull(entry())
            assertEquals(key, upgraded.getString("source"))
            assertFalse(upgraded.getBoolean("enabled"))
            spec.put("version", 3).getJSONObject("detail").put("root", "different")
            pickFile(write(spec, 3))
            until("document.querySelector('#status').textContent.includes('身份已改变')")
            assertEquals(upgraded.getString("revision"), entry()!!.getString("revision"))
            assertEquals("true", js("document.querySelector('#review').hidden"))
        } finally {
            docs.forEach { resolver.delete(it, null, null) }
            gateway.close()
        }
    }
}
