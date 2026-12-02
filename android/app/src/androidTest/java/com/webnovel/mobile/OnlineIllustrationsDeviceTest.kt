package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.os.ParcelFileDescriptor
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.w3c.dom.Element
import java.io.File
import java.util.zip.ZipFile
import javax.xml.parsers.DocumentBuilderFactory

class OnlineIllustrationsDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 35_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun tap(s: String) = node(hasText(s) and hasClickAction()).performClick()

    @Test fun downloadRepairAndReadOfflineThenSaveBothPlatesThroughDocuments() {
        val inst = InstrumentationRegistry.getInstrumentation()
        val ctx = inst.targetContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val py = Python.getInstance()
        val module = py.getModule("types").callAttr("ModuleType", "plates")
        val script = inst.context.assets.open("online_illustrations/plates.py").bufferedReader().use { it.readText() }
        py.getModule("builtins").callAttr("exec", script, module.get("__dict__"))
        val pub = module.callAttr("Plates", File(OfflineStore.runtimeDir(ctx), "books").absolutePath)
        val key = pub.get("key").toString()
        val uid = pub.get("uid").toString()
        val title = pub.get("title").toString()
        val folder = File(pub.get("directory").toString())
        val output = File(ctx.cacheDir, "$title.epub")
        val download = "/sdcard/Download/$title-阅读版.epub"
        val colors = listOf(Color.rgb(211,51,61), Color.rgb(29,114,189))
        try {
            ui.activityRule.scenario.onActivity { host -> host.setContent { MaterialTheme {
                var shelf by remember { mutableStateOf(false) }
                if (shelf) AppShell(gateway, EngineState.Ready(ep), "", {})
                else NovelSearchScreen(gateway, ep, {}, { shelf = true }, replay = remember {
                    JSONObject().put("q", title).put("source", uid)
                })
            } } }
            node(hasContentDescription("查看${title}详情（${uid}）")).performScrollTo().performClick()
            tap("下载到书库")
            ui.waitUntil("正文下载任务已保存一张插图", 35_000) {
                runCatching {
                    val state = JSONObject(File(folder, "_state.json").readText())
                    state.getJSONArray("completed").length() == 2 &&
                        state.getJSONArray("chapters").getJSONObject(0).getJSONArray("unavailable_images").length() == 1
                }.getOrDefault(false)
            }
            node(hasTestTag("novel_search_back")).performClick()
            ui.openCachedNovel(title)
            node(hasTestTag("book_detail_list")).performScrollToNode(hasText("查看完整目录"))
            tap("查看完整目录")
            ui.novelTool(hasText("补采章节插图") and hasClickAction()).performClick()
            pub.callAttr("recover")
            tap("补采本章")
            node(hasText("本章已保存 2 处插图，待补 0 处。"))
            tap("关闭")
            ui.closeNovelTools()
            pub.callAttr("offline")
            val before = pub.callAttr("visits").toString()
            Shell.run("svc wifi disable")
            Shell.run("svc data disable")
            ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
            for ((i, name) in listOf("西岸红灯", "东岸蓝灯").withIndex()) {
                val img = node(hasContentDescription(name)).performScrollTo()
                ui.waitUntil("屏幕绘出$name", 10_000) {
                    val bitmap = img.captureToImage().asAndroidBitmap()
                    bitmap.getPixel(bitmap.width / 2, bitmap.height / 2) == colors[i]
                }
            }
            val screenshot = inst.uiAutomation.takeScreenshot()
            try {
                File(ctx.getExternalFilesDir(null), "online-plates.png").outputStream().use {
                    check(screenshot.compress(Bitmap.CompressFormat.PNG, 100, it))
                }
            } finally { screenshot.recycle() }
            ui.onNodeWithContentDescription("返回").performClick()
            ui.novelTool(hasTestTag("reader_edition_button")).performClick()
            node(hasTestTag("reader_edition_format_epub")).performScrollTo().performClick()
            node(hasTestTag("reader_edition_confirm")).performClick()
            node(hasText("正文插图 2 处 · 图像文件 2 个", substring = true))
            tap("保存阅读版")
            ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" || it.text?.toString()?.lowercase() in setOf("save","保存") }
            node(hasText("已导出 ", substring = true))
            val fd = inst.uiAutomation.executeShellCommand("cat $download")
            ParcelFileDescriptor.AutoCloseInputStream(fd).use { input -> output.outputStream().use { input.copyTo(it) } }
            ZipFile(output).use { zip ->
                val doc = zip.getInputStream(zip.getEntry("EPUB/chapter-1.xhtml")).use {
                    DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(it)
                }
                val rows = doc.getElementsByTagName("p")
                assertEquals(5, rows.length)
                assertEquals("先看西岸。", rows.item(0).textContent)
                assertEquals("再看东岸。", rows.item(2).textContent)
                assertEquals("记录完毕。", rows.item(4).textContent)
                for (i in colors.indices) {
                    val img = (rows.item(1 + i * 2) as Element).getElementsByTagName("img").item(0) as Element
                    assertEquals(listOf("西岸红灯", "东岸蓝灯")[i], img.getAttribute("alt"))
                    val name = img.getAttribute("src")
                    val bytes = zip.getInputStream(zip.getEntry("EPUB/$name")).use { it.readBytes() }
                    assertArrayEquals(File(folder, name).readBytes(), bytes)
                    val image = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                    try { assertEquals(colors[i], image.getPixel(4,4)) } finally { image.recycle() }
                }
            }
            output.copyTo(File(ctx.getExternalFilesDir(null), "offline-plates.epub"), overwrite = true)
            assertEquals(before, pub.callAttr("visits").toString())
        } finally {
            ui.activityRule.scenario.close()
            ReadingPages(ctx).close(ActivityBook("novel", key))
            pub.callAttr("close")
            output.delete()
            Shell.run("rm -f $download")
            Shell.run("svc data enable")
            Shell.run("svc wifi enable")
            gateway.close()
        }
    }
}
