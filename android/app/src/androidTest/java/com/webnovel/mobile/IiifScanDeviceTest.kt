package com.webnovel.mobile

import android.graphics.Bitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest

class IiifScanDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val base = "https://survey-149.example/"
    private val title = "河口测绘原簿"
    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) {
            ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onAllNodes(m).onLast()
    }
    private fun see(s: String) = node(hasText(s))
    private fun click(s: String) = node(hasText(s) and hasClickAction()).performClick()
    private fun enter() {
        node(hasTestTag("nav_shelf")).performClick()
        ui.waitUntil("书架已显示在线书目或已缓存分栏", 30_000) {
            ui.onAllNodes(hasText("在线书目") or hasText("已缓存")).fetchSemanticsNodes().isNotEmpty()
        }
        if (ui.onAllNodesWithText("在线书目").fetchSemanticsNodes().isEmpty()) click("已缓存")
        node(hasText("在线书目") and hasClickAction()).performScrollTo().performClick()
        click("数字图书馆扫描册")
    }
    private fun screenshot(file: File) {
        val automation = inst.uiAutomation
        automation.waitForIdle(300, 5_000)
        val bitmap = automation.takeScreenshot()
        try { file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) } }
        finally { bitmap.recycle() }
    }
    @Test fun originalCanvasSelectedDownloadsAndOfflineReopen() {
        val ctx = inst.targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val phase = InstrumentationRegistry.getArguments().getString("scanPhase").orEmpty()
        val gateway = EngineGateway(ctx)
        val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        val py = Python.getInstance()
        val fixture = py.getModule("types").callAttr("ModuleType", "scan149")
        val code = inst.context.assets.open("iiif149/survey.py").bufferedReader().use { it.readText() }
        py.getModule("builtins").callAttr("exec", code, fixture.get("__dict__"))
        val source = fixture.callAttr("Survey")
        val id = MessageDigest.getInstance("SHA-256").digest((base + "manifest").toByteArray())
            .joinToString("") { "%02x".format(it) }
        val root = File(ctx.filesDir, "runtime")
        val metadata = File(root, "iiif/$id")
        val files = File(root, "manga/downloads/iiif/$id")
        fun view() = JSONObject(runBlocking { gateway.httpText(ep.port, "/api/iiif/books/$id") }.body)
        fun verifyFiles() {
            val downloaded = files.walk().filter { it.extension == "img" }.map { it.readBytes().toList() }.toSet()
            val expected = listOf("front", "west").map {
                fixture.callAttr("plate", it).toJava(ByteArray::class.java).toList()
            }.toSet()
            assertEquals(expected, downloaded)
            assertEquals(base + "canvas/west", view().getString("position"))
        }
        try {
            if (phase != "reopen") {
                metadata.deleteRecursively()
                files.deleteRecursively()
                enter()
                node(hasSetTextAction()).performTextInput(base + "manifest")
                click("打开扫描册")
                see("在线大图 · 尚未离线保存")
                click("画布 1 · 封面")
                click("画布 4 · 42")
                see("在线大图 · 尚未离线保存")
                click("缩放 100%")
                see("缩放 200%")
                click("选择要离线保存的原页")
                for (name in listOf("画布 2 · 未标页码", "画布 4 · 42", "画布 5 · 43")) click(name)
                click("保存选中页的大图")
                see("未取得大图：画布 5 · 43")
                see("已保存大图的画布：2、4")
                click("画布 4 · 42")
                click("画布 5 · 43")
                see("仅缩略图可读 · 大图不可用")
                click("画布 5 · 43")
                click("画布 4 · 42")
                see("正在阅读本机大图")
                verifyFiles()
            }
            source.callAttr("disconnect")
            if (phase == "reopen") enter()
            else click("返回我的扫描册")
            click(title)
            see("正在阅读本机大图")
            see("画布 4 · 42")
            see("已保存大图的画布：2、4")
            verifyFiles()
            assertTrue("离线重开不调用馆方服务", source.get("calls")!!.asList().isEmpty())
            see("选择要离线保存的原页").performTouchInput { click() }
            see("保存选页大图")
            click("关闭")
            screenshot(File(ctx.cacheDir, "scan149.png"))
        } finally {
            ui.activityRule.scenario.close()
            source.callAttr("close")
            gateway.close()
            if (phase != "prepare") { metadata.deleteRecursively(); files.deleteRecursively() }
        }
    }
}
