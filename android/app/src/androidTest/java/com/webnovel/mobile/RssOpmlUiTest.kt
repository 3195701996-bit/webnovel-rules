package com.webnovel.mobile

import android.os.Build
import android.os.ParcelFileDescriptor
import android.view.accessibility.AccessibilityNodeInfo
import android.util.Xml
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import java.io.StringReader
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import org.xmlpull.v1.XmlPullParser

class RssOpmlUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    private fun waitFor(match: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(match.description, 25000) { ui.onAllNodes(match).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(match)
    }
    private fun selectDocumentFolder(folder: String) {
        fun under(node: AccessibilityNodeInfo, id: String) = generateSequence(node) { it.parent }
            .any { it.viewIdResourceName?.endsWith("/$id") == true }
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        ui.pickDocumentNode { it.text?.toString() in setOf(Build.MODEL, "Internal storage", "内部存储空间") && under(it, "roots_list") }
        ui.pickDocumentNode { it.text?.toString() == "Documents" && under(it, "dir_list") }
        ui.pickDocumentNode { it.text?.toString() == folder && under(it, "dir_list") }
    }
    @Test fun previewSelectRetryAndSaveFromSystemPicker() {
        val ctx = ui.activity.applicationContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val id = UUID.randomUUID().toString().take(12)
        val folder = "Outline-$id"
        val parent = "/sdcard/Documents/$folder"
        val url = "https://bulletins.example/$id"
        val ignored = "https://unselected.example/$id"
        val gateway = EngineGateway(ctx)
        val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val py = Python.getInstance().getModule("builtins")
        val scope = py.callAttr("dict")
        scope.callAttr("__setitem__", "target", url)
        py.callAttr("exec", """
            from engine import rss
            original = rss.fetch
            calls = []
            def mock(url):
                calls.append(url)
                if url != target or len(calls) == 1:
                    raise rss.FeedUnavailable("测试源暂时不可用")
                return rss.parse(b"<rss><channel><title>Measured</title></channel></rss>", url)
            rss.fetch = mock
        """.trimIndent(), scope)
        Shell.run("mkdir -p $parent")
        try {
            val pipe = InstrumentationRegistry.getInstrumentation().uiAutomation.executeShellCommandRw("dd of=$parent/source.opml")
            ParcelFileDescriptor.AutoCloseOutputStream(pipe[1]).use { it.write(
                """<opml version="2.0"><body><outline text="计量"><outline text="实验">
                <outline text="Selected bulletin" xmlUrl="$url"/></outline></outline>
                <outline text="存档"><outline text="Again" xmlUrl="$url"/></outline>
                <outline text="Skip bulletin" xmlUrl="$ignored"/></body></opml>""".toByteArray()) }
            ParcelFileDescriptor.AutoCloseInputStream(pipe[0]).use { it.readBytes() }
            waitFor(hasText("浏览") and hasClickAction()).performClick()
            waitFor(hasTestTag("rss_open")).performClick()
            waitFor(hasText("迁移订阅")).performClick()
            waitFor(hasText("选择 OPML 文件")).performClick()
            selectDocumentFolder(folder)
            ui.pickDocumentNode { it.text?.toString() == "source.opml" }
            waitFor(hasText("可选 2 个，重复 1 项，无效 0 项。"))
            assertEquals(0, py.callAttr("len", scope.callAttr("__getitem__", "calls")).toInt())
            waitFor(hasText("Skip bulletin") and isToggleable()).performClick()
            waitFor(hasText("导入所选（1）")).performClick()
            waitFor(hasText("完成 0 个，失败 1 个。"))
            waitFor(hasText("导入所选（1）")).performClick()
            waitFor(hasText("完成 1 个，失败 0 个。"))
            assertEquals(listOf(url, url), scope.callAttr("__getitem__", "calls").asList().map { it.toString() })
            waitFor(hasText("导出我的 OPML")).performClick()
            selectDocumentFolder(folder)
            ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
                it.text?.toString()?.lowercase() in setOf("save", "保存") }
            waitFor(hasText("已导出 OPML。"))
            val xml = Xml.newPullParser().apply { setInput(StringReader(Shell.run("cat $parent/subscriptions.opml"))) }
            val paths = mutableListOf<String>()
            val seen = mutableListOf<List<String>>()
            while (xml.next() != XmlPullParser.END_DOCUMENT) {
                if (xml.name != "outline") continue
                if (xml.eventType == XmlPullParser.START_TAG) {
                    val href = xml.getAttributeValue(null, "xmlUrl")
                    assertNotEquals(ignored, href)
                    if (href == url) seen.add(paths.toList())
                    paths.add(xml.getAttributeValue(null, "text"))
                } else if (xml.eventType == XmlPullParser.END_TAG) paths.removeAt(paths.lastIndex)
            }
            assertEquals(setOf(listOf("计量", "实验"), listOf("存档")), seen.toSet())
        } finally {
            py.callAttr("exec", "rss.fetch = original", scope)
            runBlocking {
                val feeds = JSONObject(gateway.httpText(ep.port, "/api/rss").body).getJSONArray("feeds")
                for (i in 0 until feeds.length()) {
                    val row = feeds.getJSONObject(i)
                    if (row.getString("url") in setOf(url, ignored)) gateway.httpDelete(ep.port, "/api/rss/" + row.getString("id"))
                }
            }
            Shell.run("rm -rf $parent")
            gateway.close()
        }
    }
}
