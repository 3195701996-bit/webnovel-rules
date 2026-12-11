package com.webnovel.mobile

import android.view.View
import android.view.ViewGroup
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.util.UUID
import org.json.JSONTokener
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test

/** A separate generic client connects through adb forward while this owner screen is open. */
class AssistantMcpDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            val expectedAvd = InstrumentationRegistry.getArguments().getString("qaAvdName")
            val actualAvd = Shell.run("getprop ro.boot.qemu.avd_name").trim()
            val explicitEmulator = !expectedAvd.isNullOrBlank() && expectedAvd == actualAvd &&
                Shell.run("getprop ro.kernel.qemu").trim() == "1"
            assumeTrue(explicitEmulator ||
                InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".mcpqa") &&
                actualAvd == "ReaderMcp096")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()

    private fun find(view: View): WebView? {
        if (view is WebView) return view
        if (view is ViewGroup) for (i in 0 until view.childCount) find(view.getChildAt(i))?.let { return it }
        return null
    }

    @Test fun localClientReadsOneEditionThenOwnerRevokes() {
        val book = SelfTestBook("mcp-" + UUID.randomUUID(), "雾港测绘")
        val other = SelfTestBook("mcp-" + UUID.randomUUID(), "私人航线")
        val files = File(inst.targetContext.cacheDir, "mcp096")
        files.mkdirs()
        val offer = File(files, "connection.json")
        val read = File(files, "read")
        val revoked = File(files, "revoked")
        val verified = File(files, "verified")
        val markers = listOf(offer, read, revoked, verified)
        markers.forEach { it.delete() }
        try {
            book.create()
            other.create()
            ui.waitUntil(35_000) { ui.onAllNodesWithTag("nav_settings").fetchSemanticsNodes().isNotEmpty() }
            ui.onNodeWithTag("nav_settings").performClick()
            ui.waitUntil(25_000) { ui.onAllNodesWithTag("assistant_access").fetchSemanticsNodes().isNotEmpty() }
            ui.onNodeWithTag("assistant_access").performScrollTo().performClick()
            var view: WebView? = null
            ui.waitUntil("授权页", 30_000) {
                inst.runOnMainSync {
                    view = WindowInspector.getGlobalWindowViews().mapNotNull(::find)
                        .firstOrNull { it.url.orEmpty().contains("/settings/assistant") }
                }
                view != null
            }
            fun js(code: String) = readerMailScript(requireNotNull(view), code)
            fun until(expr: String) = ui.waitUntil(expr, 25_000) { js(expr) == "true" }
            until("document.querySelectorAll('input[name=edition]').length === 2")
            js("""(() => {const field=[...document.querySelectorAll('label.edition')].find(e=>e.textContent.includes('雾港测绘')).querySelector('input');field.checked=true;field.form.requestSubmit()})()""")
            until("!!document.querySelector('input[name=draft]')")
            js("document.querySelector('input[name=draft]').form.requestSubmit()")
            until("!!document.querySelector('#config')")
            assertTrue(!js("document.querySelector('main ul').innerText").contains("私人航线"))
            val raw = JSONTokener(js("document.getElementById('config').value")).nextValue() as String
            val pending = File(files, "pending")
            pending.writeText(raw)
            check(pending.renameTo(offer))
            ui.waitUntil("独立 MCP 客户端读取所选版", 90_000) { read.exists() }
            js("document.querySelector('input[name=connection]').form.requestSubmit()")
            until("!!document.querySelector('input[name=edition]')")
            revoked.createNewFile()
            ui.waitUntil("客户端确认授权失效", 60_000) { verified.exists() }
        } finally {
            markers.forEach { it.delete() }
            other.cleanup()
            book.cleanup()
        }
    }
}
