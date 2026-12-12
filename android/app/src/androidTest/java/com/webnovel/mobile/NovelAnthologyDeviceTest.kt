package com.webnovel.mobile

import android.graphics.Bitmap
import android.net.Uri
import android.os.ParcelFileDescriptor
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.zip.ZipFile
import javax.xml.parsers.DocumentBuilderFactory

class NovelAnthologyDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 40_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }

    @Test fun cachedShelfReordersTwoOriginalsAndSavesThroughDocuments() {
        val inst = InstrumentationRegistry.getInstrumentation()
        val ctx = inst.targetContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val root = File(OfflineStore.runtimeDir(ctx), "books")
        val originals = mutableMapOf<String, ByteArray>()
        val outputName = "合订验收" + System.currentTimeMillis()
        val download = "/sdcard/Download/$outputName.epub"
        val evidence = ctx.getExternalFilesDir(null)!!
        try {
            for (sample in listOf("a.epub", "b.epub")) {
                val raw = inst.context.assets.open("anthology/$sample").use { it.readBytes() }
                val temp = File.createTempFile("anthology", ".epub", ctx.cacheDir)
                try {
                    temp.writeBytes(raw)
                    val data = runBlocking { uploadDocument(ctx, ep, Uri.fromFile(temp), "/api/books/import?filename=$sample") }
                    check(data.getBoolean("created")) { "本用例需要独立的空模拟器书库" }
                    originals[data.getString("key")] = raw
                } finally { temp.delete() }
            }
            Shell.run("svc wifi disable")
            Shell.run("svc data disable")
            ui.activityRule.scenario.recreate()
            ui.openShelfImportTools()
            node(hasText("合订 EPUB") and hasClickAction()).performScrollTo().performClick()
            val dialog = hasAnyAncestor(isDialog())
            for (title in listOf("甲卷灯记", "乙卷灯记")) {
                node(dialog and hasText(title) and isToggleable()).performScrollTo().performClick()
            }
            node(hasContentDescription("上移乙卷灯记")).performScrollTo().performClick()
            node(hasText("1. 乙卷灯记")).performScrollTo()
            node(hasText("合订本名称") and hasSetTextAction()).performTextReplacement(outputName)
            val screenshot = inst.uiAutomation.takeScreenshot()
            try { File(evidence, "anthology.png").outputStream().use { screenshot.compress(Bitmap.CompressFormat.PNG, 100, it) } }
            finally { screenshot.recycle() }
            node(hasText("保存 EPUB") and hasClickAction()).performClick()
            ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" || it.text?.toString()?.lowercase() in setOf("save", "保存") }
            node(hasText("合订本已保存", substring = true))
            val fd = inst.uiAutomation.executeShellCommand("cat $download")
            val exported = File(evidence, "anthology.epub")
            ParcelFileDescriptor.AutoCloseInputStream(fd).use { input -> exported.outputStream().use { input.copyTo(it) } }
            ZipFile(exported).use { epub ->
                val toc = epub.getInputStream(epub.getEntry("EPUB/nav.xhtml")).use {
                    DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(it)
                }
                val labels = toc.getElementsByTagName("span")
                assertEquals(listOf("乙卷灯记","甲卷灯记"), (0 until labels.length).map { labels.item(it).textContent })
            }
            node(hasText("关闭") and hasClickAction()).performClick()
            for (short in listOf("甲","乙")) {
                ui.openCachedNovel(short + "卷灯记")
                ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
                node(hasText(short + "卷的岸灯。"))
                node(hasContentDescription(short + "卷灯色"))
                ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
                node(hasTestTag("book_detail_list"))
                ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
            }
            originals.forEach { (key, raw) ->
                assertArrayEquals(raw, File(root, "$key/original.epub").readBytes())
                assertTrue(runBlocking { gateway.httpText(ep.port, bookPath(key, "/chapter/1")) }.parsed().getString("content").contains("岸灯"))
            }
        } finally {
            ui.activityRule.scenario.close()
            Shell.run("rm -f $download")
            Shell.run("svc data enable")
            Shell.run("svc wifi enable")
            originals.keys.forEach {
                ReadingPages(ctx).close(ActivityBook("novel", it))
                File(root,it).deleteRecursively()
            }
            gateway.close()
        }
    }
}
