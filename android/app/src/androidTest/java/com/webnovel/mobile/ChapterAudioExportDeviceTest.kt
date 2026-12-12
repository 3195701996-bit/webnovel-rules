package com.webnovel.mobile

import android.content.ContentValues
import android.os.SystemClock
import android.provider.MediaStore
import android.util.Log
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest

/** The inputs are the two files downloaded by the desktop Chrome acceptance run. */
class ChapterAudioExportDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    private fun node(match: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(match.description, 25_000) { ui.onAllNodes(match).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(match)[0]
    }

    private fun shelf(match: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(30_000) {
            ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty() ||
                ui.onAllNodesWithText("书架还是空的").fetchSemanticsNodes().isNotEmpty()
        }
        if (ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty()) {
            ui.onNodeWithText("已缓存").performClick()
            node(hasTestTag("shelf_cached_list")).performScrollToNode(match)
        } else node(match).performScrollTo()
        return node(match)
    }

    @Test fun playSelectedDesktopExportsWithoutNetwork() {
        val inst = InstrumentationRegistry.getInstrumentation()
        val ctx = inst.targetContext
        check(ctx.packageName.endsWith(".audioexportqa") && Shell.run("getprop ro.boot.qemu.avd_name").trim() == "Reader157Audio")
        check("Active default network: none" in Shell.run("dumpsys connectivity"))
        val gateway = EngineGateway(ctx)
        try {
            val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
            fun books() = runBlocking { loadAudiobooks(gateway, ep) }
            fun audioPlaying() = Shell.run("dumpsys audio").lineSequence().any {
                it.trimStart().startsWith("AudioPlaybackConfiguration") && "u/pid:${ctx.applicationInfo.uid}/" in it &&
                    "state:started" in it && "USAGE_MEDIA" in it
            }
            val inputs = requireNotNull(File(ctx.filesDir, "qa157").listFiles()) { "Load the Chrome downloads into the QA package first" }.sortedBy { it.name }
            assertEquals(listOf("0001 · 北堤初读.m4b", "0003 · 南堤复核.m4b"), inputs.map { it.name })
            assertTrue(books().isEmpty())
            for ((index, file) in inputs.withIndex()) {
                val bytes = file.readBytes()
                val id = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
                assertEquals(InstrumentationRegistry.getArguments().getString("sha" + index), id)
                val r = ctx.contentResolver
                val uri = requireNotNull(r.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                    put(MediaStore.MediaColumns.DISPLAY_NAME, file.name)
                    put(MediaStore.MediaColumns.MIME_TYPE, "audio/mp4")
                    put(MediaStore.MediaColumns.IS_PENDING, 1)
                }))
                try {
                    requireNotNull(r.openOutputStream(uri)).use { it.write(bytes) }
                    r.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
                    ui.openShelfImportTools()
                    ui.onNodeWithTag("import_audiobook").performScrollTo().assertIsDisplayed().performClick()
                    val system = inst.uiAutomation
                    ui.waitUntil(15_000) { system.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
                    system.waitForIdle(200, 5000)
                    if (system.rootInActiveWindow?.findAccessibilityNodeInfosByText(file.name).orEmpty().none { it.text?.toString() == file.name }) {
                        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
                        ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
                    }
                    ui.pickDocumentNode { it.text?.toString() == file.name }
                    node(hasText("确认入架") and hasClickAction()).performClick()
                    ui.waitUntil(15_000) { books().any { it.id == id } }
                } finally { r.delete(uri, null, null) }
                val track = books().single { it.id == id }
                assertEquals(file.nameWithoutExtension, track.title)
                assertTrue(track.duration > 2000)
                shelf(hasTestTag("audio_book:$id")).performClick()
                node(hasText("播放") and hasClickAction() and isEnabled()).performClick()
                ui.waitUntil(8_000) { audioPlaying() }
                SystemClock.sleep(1000)
                node(hasText("暂停") and hasClickAction()).performClick()
                ui.waitUntil(6_000) { !audioPlaying() && books().single { it.id == id }.position > 700 }
                Log.i("Audio157", "${track.title} sha=$id duration=${track.duration} paused=${books().single { it.id == id }.position}")
                node(hasText("← 返回") and hasClickAction()).performClick()
            }
            assertEquals(2, books().size)
        } finally { gateway.close() }
    }
}
