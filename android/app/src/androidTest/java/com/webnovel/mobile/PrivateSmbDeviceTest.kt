package com.webnovel.mobile

import android.graphics.Bitmap
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.ui.test.*
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test

/** An owned Samba service via adb reverse; no real credentials embedded in the APK. */
class PrivateSmbDeviceTest : PrivateFilesDeviceUi() {
    @Test fun encryptedShareThenNativeOfflineReaderPreservesSelectedOriginal() {
        val inst = InstrumentationRegistry.getInstrumentation()
        val ctx = inst.targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") &&
            Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderPdf151")
        val fixture = File(ctx.filesDir, "smb065-fixture.json")
        assumeTrue(fixture.isFile)
        val settings = JSONObject(fixture.readText())
        val root = hasTestTag("nav_browse")
        val ready = root or hasTestTag("book_detail_list") or hasTestTag("novel_reader_title")
        ui.waitUntil("书库或恢复的原生阅读页", 30_000) {
            ui.onAllNodes(ready).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        // A retained-data upgrade may restore the reader from the previous run.
        repeat(4) {
            if (ui.onAllNodes(root).fetchSemanticsNodes(atLeastOneRootRequired = false).isEmpty()) {
                ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
                ui.waitForIdle()
            }
        }
        openLocation("private_smb")
        val fields = JSONObject.quote(settings.getJSONObject("connection").toString())
        js("""(() => { const values=JSON.parse($fields), f=document.querySelector('#connect');
            for (const k of ['name','url','username','password']) f.elements[k].value=values[k];
            f.requestSubmit(); })()""")
        try { until("document.querySelector('#files').textContent.includes('观测 & 海岸')") }
        catch (failure: Exception) {
            throw AssertionError("SMB directory: " + js("document.querySelector('#status').textContent"), failure)
        }
        assertEquals("true", js("document.querySelector('[name=password]').value === ''"))
        assertEquals("true", js("document.documentElement.scrollWidth <= innerWidth"))
        js("Array.from(document.querySelectorAll('#files button')).find(b=>b.textContent.includes('观测 & 海岸')).click()")
        until("document.querySelector('#files').textContent.includes('流标观测.txt')")
        fun visibleFile(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
            if (node == null) return null
            if (node.isVisibleToUser && node.isClickable && node.text?.contains("取回 · 流标观测.txt") == true) return node
            for (i in 0 until node.childCount) visibleFile(node.getChild(i))?.let { return it }
            return null
        }
        ui.waitUntil("屏幕上实际可点的共享文件", 10_000) {
            visibleFile(inst.uiAutomation.rootInActiveWindow) != null
        }
        screenshot("directory")
        assertTrue(requireNotNull(visibleFile(inst.uiAutomation.rootInActiveWindow))
            .performAction(AccessibilityNodeInfo.ACTION_CLICK))
        until("!document.querySelector('#publish').hidden")
        // Shut down only the synthetic server, before confirming the import.
        val stop = URL(settings.getString("stop")).openConnection() as HttpURLConnection
        try {
            stop.connectTimeout = 3000; stop.readTimeout = 8000
            assertEquals(200, stop.responseCode)
            assertEquals("stopped", stop.inputStream.bufferedReader().use { it.readText() })
        } finally { stop.disconnect() }
        js("document.querySelector('#publish').click()")
        until("!document.querySelector('#open').hidden")
        val original = File(OfflineStore.runtimeDir(ctx), "books/${settings.getString("key")}/original.txt")
        assertTrue(original.isFile)
        val digest = MessageDigest.getInstance("SHA-256").digest(original.readBytes()).joinToString("") { "%02x".format(it) }
        assertEquals(settings.getString("sha256"), digest)
        js("document.querySelector('#open').click()")
        readSecondChapterTwice()
        screenshot("offline-native")
        fixture.delete()
    }

    private fun screenshot(label: String) {
        if (label == "directory") {
            js("window.__smbFrame=false; requestAnimationFrame(()=>requestAnimationFrame(()=>window.__smbFrame=true))")
            until("window.__smbFrame===true")
        }
        ui.waitForIdle()
        val inst = InstrumentationRegistry.getInstrumentation()
        inst.uiAutomation.waitForIdle(250, 5000)
        val image = inst.uiAutomation.takeScreenshot()
        try { File(inst.targetContext.getExternalFilesDir(null), "smb065-$label.png").outputStream().use {
            assertTrue(image.compress(Bitmap.CompressFormat.PNG, 100, it))
        } } finally { image.recycle() }
    }
}
