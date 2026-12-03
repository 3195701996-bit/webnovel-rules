package com.webnovel.mobile

import android.content.ContentValues
import android.graphics.Bitmap
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest

class RestoreReviewDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ins get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = ins.targetContext

    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(30_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }

    private fun pick(name: String) {
        node(hasTestTag("backup_restore")).performScrollTo().performClick()
        val system = ins.uiAutomation
        ui.waitUntil(10_000) { system.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        system.waitForIdle(300, 5_000)
        if (system.rootInActiveWindow.findAccessibilityNodeInfosByText(name).none { it.text?.toString() == name }) {
            ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
            ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
        }
        ui.pickDocumentNode { it.text?.toString() == name }
    }

    @Test fun reviewAndTrialKeepTheEditedAnnotationAndBindConfirmation() {
        check(ctx.packageName.endsWith(".trial158qa") && Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderTrial158")
        val engine = EngineGateway(ctx)
        val resolver = ctx.contentResolver
        val name = "reader-158-${System.nanoTime()}.zip"
        val doc = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, "application/zip")
        }))
        fun port() = runBlocking { (engine.connect() as EngineState.Ready).endpoint.port }
        fun post(path: String, body: String): JSONObject = runBlocking {
            val r = engine.httpPost(port(), path, body)
            assertTrue(r.body, r.ok)
            JSONObject(r.body)
        }
        fun get(path: String): JSONObject = runBlocking {
            val r = engine.httpText(port(), path)
            assertTrue(r.body, r.ok)
            JSONObject(r.body)
        }
        val root = Backup.dataDir(ctx)
        // DocumentsUI pauses the Activity and updates its lifecycle heartbeat.
        // Hash every other runtime file, including records outside the v1 scope.
        fun digest() = root.walkTopDown().filter { it.isFile && it != File(root, ".last_activity") }.associate {
            it.relativeTo(root).path to MessageDigest.getInstance("SHA-256").digest(it.readBytes()).toList()
        }
        try {
            val filename = "岸线测量.txt"
            val key = post("/api/books/import?filename=" + Uri.encode(filename), "第1章 航路\n沿岸测量。\n第2章 泊位\n测量水深。").getString("key")
            val book = bookPath(key, "")
            val chapter = get("$book/chapter/1")
            val url = chapter.getString("url")
            val marks = "$book/annotations"
            val mark = post(marks, JSONObject().put("url", url).put("chapter_revision", chapter.getString("revision"))
                .put("start", JSONObject("""{"paragraph":0,"offset":0}""")).put("end", JSONObject("""{"paragraph":0,"offset":2}"""))
                .put("quote","沿岸").put("color","blue").put("note","旧批注").toString()).getJSONObject("item")
            fun edit(revision: String, note: String) = post("$marks/" + mark.getString("id"),
                JSONObject().put("revision", revision).put("color", "rose").put("note", note).toString()).getJSONObject("item")
            fun progress(pct: Int) = post("$book/progress", JSONObject().put("idx",1).put("pct",pct)
                .put("name",chapter.getString("name")).put("chapter_url",url).toString())
            progress(37)
            post("/api/shelves", """{"op":"create","name":"沿岸书架"}""")
            runBlocking { Backup.create(ctx, doc, "test") }
            progress(82)
            val newer = edit(mark.getString("revision"), "今天的勘误")
            node(hasTestTag("nav_settings")).performClick()
            node(hasText("备份与恢复") and hasClickAction()).performScrollTo().performClick()
            val before = digest()
            pick(name)
            node(hasText("隔离试恢复")).performClick()
            node(hasText("试恢复完成"))
            node(hasText("批注 · ", substring=true) and hasText("今天的勘误", substring=true)).assertExists()
            node(hasText("37%", substring=true)).assertExists()
            ins.uiAutomation.takeScreenshot().let { image ->
                try { File(ctx.cacheDir,"trial158.png").outputStream().use { image.compress(Bitmap.CompressFormat.PNG, 100, it) } }
                finally { image.recycle() }
            }
            node(hasText("取消")).performClick()
            assertEquals(before, digest())
            android.util.Log.i("RestoreTrial158", "取消后 ${before.size} 个运行库文件的 SHA-256 均一致")
            assertEquals(82, get("$book/progress").getInt("pct"))
            pick(name)
            node(hasText("确认恢复这些数据"))
            val latest = edit(newer.getString("revision"), "确认前的新批注")
            node(hasText("确认恢复这些数据")).performClick()
            node(hasText("请重新预览", substring = true))
            assertEquals(82, get("$book/progress").getInt("pct"))
            node(hasText("重新预览")).performClick()
            node(hasText("确认恢复这些数据")).performClick()
            node(hasText("恢复完成：写入", substring = true))
            assertEquals(37, get("$book/progress").getInt("pct"))
            val actual = get(marks).getJSONArray("items").getJSONObject(0)
            assertEquals(latest.getString("revision"), actual.getString("revision"))
            assertEquals("确认前的新批注", actual.getString("note"))
            assertTrue(get("/api/shelves").toString().contains("沿岸书架"))

            // Exercise the other normal product entry with one real automatic point.
            fun press(label: String) = node(hasText(label) and hasClickAction()).performScrollTo().performClick()
            Shell.run("mkdir -p /sdcard/Documents/ReaderTrial158")
            press("自动备份")
            press("选择备份目录")
            ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
            fun under(n: android.view.accessibility.AccessibilityNodeInfo, id: String) =
                generateSequence(n) { it.parent }.any { it.viewIdResourceName?.substringAfterLast('/') == id }
            ui.pickDocumentNode { it.text?.toString() in setOf(Build.MODEL, "Internal storage", "内部存储空间") && under(it, "roots_list") }
            ui.pickDocumentNode { it.text?.toString() == "Documents" && under(it, "dir_list") }
            ui.pickDocumentNode { it.text?.toString() == "ReaderTrial158" && under(it, "dir_list") }
            ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("use this folder", "使用此文件夹") }
            ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("allow", "允许") }
            press("保存备份计划")
            node(hasText("备份计划已保存"))
            press("立即备份到已保存目录")
            node(hasText("已生成并核验恢复点"))
            progress(66)
            node(hasTestTag("backup_point_0")).performScrollTo().performClick()
            node(hasText("隔离试恢复")).performClick()
            node(hasText("试恢复完成"))
            node(hasText("37%", substring = true)).assertExists()
            node(hasTestTag("backup_point_confirm")).performClick()
            node(hasText("恢复完成：写入", substring = true))
            assertEquals(37, get("$book/progress").getInt("pct"))
            assertEquals(latest.getString("revision"), get(marks).getJSONArray("items").getJSONObject(0).getString("revision"))

            // A damaged document fails during the read-only preview, before the engine stops.
            press("← 返回备份与恢复")
            val intact = digest()
            resolver.openOutputStream(doc, "wt")!!.use { it.write("broken ZIP".toByteArray()) }
            pick(name)
            node(hasText("缺少 manifest.json", substring = true))
            ui.onNodeWithTag("backup_point_confirm").assertDoesNotExist()
            node(hasText("取消")).performClick()
            assertEquals(intact, digest())
            android.util.Log.i("RestoreTrial158", "系统文件与自动恢复点均从进度接口读回 37%，批注接口保留最新修订；损坏包拒绝。")
        } finally {
            resolver.delete(doc, null, null)
            engine.close()
        }
    }
}
