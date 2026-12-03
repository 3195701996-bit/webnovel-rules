package com.webnovel.mobile

import android.content.ContentValues
import android.provider.MediaStore
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test

class BackgroundOperationsDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            val ctx = InstrumentationRegistry.getInstrumentation().targetContext
            assumeTrue(ctx.packageName.endsWith(".inboxqa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderBackground102")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ins get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = ins.targetContext

    private fun await(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(60_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(matcher)[0]
    }

    private fun openTasks() {
        await(hasTestTag("nav_download")).performClick()
        await(hasTestTag("background_operations")).performClick()
    }

    private fun leaveTasks() {
        await(hasText("关闭") and hasClickAction()).performClick()
        await(hasTestTag("nav_shelf")).performClick()
    }

    private fun restoreDocument(name: String, content: ByteArray, expected: String, damageAfterPreview: Boolean = false) {
        val resolver = ctx.contentResolver
        val doc = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, "application/zip")
        }))
        try {
            requireNotNull(resolver.openOutputStream(doc)).use { it.write(content) }
            await(hasTestTag("nav_settings")).performClick()
            await(hasText("备份与恢复") and hasClickAction()).performScrollTo().performClick()
            await(hasTestTag("backup_restore")).performScrollTo().performClick()
            val system = ins.uiAutomation
            ui.waitUntil(10_000) { system.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
            system.waitForIdle(300, 5_000)
            if (system.rootInActiveWindow.findAccessibilityNodeInfosByText(name).none { it.text?.toString() == name }) {
                ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
                system.waitForIdle(300, 5_000)
                ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
            }
            ui.pickDocumentNode { it.text?.toString() == name }
            val confirm = await(hasTestTag("backup_point_confirm"))
            if (damageAfterPreview) requireNotNull(resolver.openOutputStream(doc, "wt")).use { it.write("broken ZIP".toByteArray()) }
            confirm.performClick()
            await(hasText(expected, substring = true))
            if (damageAfterPreview) await(hasText("取消") and hasClickAction()).performClick()
            await(hasText("← 返回") and hasClickAction()).performClick()
        } finally {
            resolver.delete(doc, null, null)
        }
    }

    @Test fun parallelShelfCheckAndRestoreRemainVisibleOnReturn() {
        val engine = EngineGateway(ctx)
        val dir = Backup.dataDir(ctx)
        val index = File(dir, "manga/_library.json")
        val original = index.takeIf { it.exists() }?.readBytes()
        try {
            val ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
            index.parentFile!!.mkdirs()
            val books = JSONArray()
            for (i in 1..6) books.put(JSONObject().put("source", "fixture102").put("comic_id", "book$i")
                .put("status", "done").put("title", "测绘卷$i"))
            index.writeText(books.toString())
            openTasks()
            val start = runBlocking { engine.httpPost(ep.port, "/api/manga/library/check-updates") }
            assertTrue(start.body, start.ok && JSONObject(start.body).getInt("total") == 6)
            await(hasText("漫画书库刷新 · 进行中"))
            await(hasText("测绘卷", substring = true))
            leaveTasks()
            openTasks()
            await(hasText("漫画书库刷新 · 有失败"))
            await(hasText("已处理 6 / 6 部 · 6 部失败"))
            leaveTasks()

            val archive = ins.context.assets.open("backup083/desktop-v1.zip").use { it.readBytes() }
            restoreDocument("reader102-valid.zip", archive, "恢复完成：写入 3 个文件")
            assertTrue(File(dir, "personal_shelves.json").readText().contains("海图书架"))
            openTasks()
            await(hasText("备份恢复 · 已完成"))
            await(hasText("已处理 3 / 3 个文件"))
            await(hasText("进行中 0 项"))
            ui.waitUntil(12_000) { ui.onAllNodes(hasText("正在读取后台进度…")).fetchSemanticsNodes().isEmpty() }
            ui.onNodeWithText("暂时无法读取书库进度，稍后自动重试").assertDoesNotExist()
            leaveTasks()

            restoreDocument("reader102-invalid.zip", archive, "缺少 manifest.json", damageAfterPreview = true)
            openTasks()
            await(hasText("备份恢复 · 有失败"))
            ui.onNodeWithText("已处理 3 / 3 个文件").assertDoesNotExist()
            assertTrue(File(dir, "personal_shelves.json").readText().contains("海图书架"))
        } finally {
            engine.close()
            if (original == null) index.delete() else index.writeBytes(original)
        }
    }
}
