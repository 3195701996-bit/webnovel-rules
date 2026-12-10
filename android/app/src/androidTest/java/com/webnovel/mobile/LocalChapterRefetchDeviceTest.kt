package com.webnovel.mobile

import android.graphics.Color
import android.os.Process
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test

/** Run the three phases with android/tools/verify_local_chapter_refetch.sh. */
@OptIn(ExperimentalTestApi::class)
class LocalChapterRefetchDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun dedicatedDevice() {
            val ctx = InstrumentationRegistry.getInstrumentation().targetContext
            check(ctx.packageName.endsWith(".chapterrefetchqa"))
            check(Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderChapterRefetch")
        }
    }
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val id = "12175"
    private val colors = listOf(Color.rgb(31, 123, 113), Color.rgb(168, 98, 56), Color.rgb(63, 92, 169))
    private lateinit var gateway: EngineGateway
    private lateinit var endpoint: EngineEndpoint
    private lateinit var sample: PyObject
    private lateinit var loader: coil.ImageLoader
    private var leaveInFlight = false

    @Before fun start() {
        val ctx = ui.activity.applicationContext
        gateway = EngineGateway(ctx)
        endpoint = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        loader = engineImageLoader(ctx, endpoint)
        val py = Python.getInstance()
        val scope = py.getModule("types").callAttr("ModuleType", "refetch_sample")
        val script = InstrumentationRegistry.getInstrumentation().context.assets
            .open("chapter_refetch/survey.py").bufferedReader().use { it.readText() }
        py.getModule("builtins").callAttr("exec", script, scope["__dict__"])
        sample = scope.callAttr("Sample", "offline")
        val prefs = ReaderPrefs.load(ctx)
        ReaderPrefs.save(ctx, prefs.copy(horizontalPaging = true, wideSpreads = false, mangaPrefetchPages = 0))
    }

    @After fun close() {
        ui.activityRule.scenario.close()
        releaseEngineImageLoader(loader)
        // The harness force-stops the QA app with page 2 outstanding in this phase.
        if (!leaveInFlight) {
            sample.callAttr("close")
            gateway.close()
        }
    }

    private fun open(page: Int = 1) {
        ui.setContent { MaterialTheme {
            MangaReaderScreen(gateway, endpoint, "jm", id, 0, page, loader, {},
                startChapterId = id, localCatalog = true, requireChapterId = true)
        } }
    }

    private fun waitFor(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 40_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }

    private fun confirm() {
        waitFor(hasTestTag("stale_cache_rebuild") and isEnabled()).performClick()
        waitFor(hasTestTag("chapter_refetch_confirm")).performClick()
    }

    private fun hits() = sample["hits"]!!.asList().map { it.toString() }

    private fun verifyPixels() {
        val pager = waitFor(hasTestTag("manga_pager"))
        colors.forEachIndexed { i, color ->
            pager.performScrollToIndex(i)
            verifyCurrentPixels(i, color)
        }
    }

    private fun verifyCurrentPixels(i: Int, color: Int) {
        val node = hasContentDescription("第 ${i + 1} 页")
        ui.waitUntil("第 ${i + 1} 页显示新色卡的中心像素", 30_000) {
            if (ui.onAllNodes(node, useUnmergedTree = true).fetchSemanticsNodes().size != 1) false else {
                val pixels = ui.onNode(node, useUnmergedTree = true).captureToImage().toPixelMap()
                pixels[pixels.width / 2, pixels.height / 2].toArgb() == color
            }
        }
    }

    @Test fun networkFailureThenInterruptedStaging() {
        sample.callAttr("seed")
        open()
        waitFor(hasTestTag("stale_cache_rebuild")).performClick()
        waitFor(hasText("取消") and hasClickAction()).performClick()
        assertTrue(hits().isEmpty())
        sample.put("mode", "fail")
        confirm()
        waitFor(hasText("覆盖重下未完成，已保留原章节"))
        assertTrue(sample.callAttr("original").toBoolean())
        assertTrue(hits().containsAll(listOf("/manifest", "/0.png", "/1.png")))
        assertFalse("/2.png" in hits())
        sample.put("mode", "hold")
        confirm()
        ui.waitUntil("暂存第一页，第二页仍等待上游", 30_000) {
            sample["holding"]!!.callAttr("is_set").toBoolean()
        }
        assertTrue(sample.callAttr("original").toBoolean())
        assertTrue(sample.callAttr("incomplete").toBoolean())
        ui.activity.getFileStreamPath("refetch-qa-pid").writeText(Process.myPid().toString())
        Log.i("ChapterRefetchQA", "进程终止前旧三页 SHA-256 ${sample.callAttr("hashes")}，原处理标记相同，请求 ${hits()}")
        leaveInFlight = true
    }

    @Test fun retryAfterProcessDeath() {
        assertNotEquals(ui.activity.getFileStreamPath("refetch-qa-pid").readText(), Process.myPid().toString())
        assertTrue(sample.callAttr("incomplete").toBoolean())
        assertTrue(sample.callAttr("original").toBoolean())
        sample.put("mode", "ready")
        open()
        assertTrue(hits().isEmpty())
        confirm()
        ui.waitUntil("整章切换后旧版提醒消失", 40_000) {
            ui.onAllNodes(hasTestTag("stale_cache_banner")).fetchSemanticsNodes().isEmpty()
        }
        verifyPixels()
        assertEquals(listOf("/manifest", "/0.png", "/1.png", "/2.png"), hits())
        Log.i("ChapterRefetchQA", "三张新色卡逐页像素吻合，SHA-256 ${sample.callAttr("hashes")}，原站请求 ${hits()}")
    }

    @Test fun truncatedLocalPageCanBeRepairedAfterConfirmation() {
        sample.callAttr("seed_truncated")
        open()
        waitFor(hasText("第 1 页本地图片损坏"))
        ui.onAllNodes(hasTestTag("manga_page_retry_0")).assertCountEquals(0)
        waitFor(hasTestTag("stale_cache_rebuild")).performClick()
        waitFor(hasText("取消") and hasClickAction()).performClick()
        assertTrue(hits().isEmpty())
        sample.put("mode", "ready")
        confirm()
        verifyPixels()
        assertEquals(listOf("/manifest", "/0.png", "/1.png", "/2.png"), hits())
    }

    @Test fun repairingSparseChapterStaysOnOriginalPage() {
        sample.callAttr("seed_truncated", 1)
        assertTrue(java.io.File(sample["chapter"].toString(), "0000.png").delete())
        open(page = 2)
        waitFor(hasText("第 2 页本地图片损坏"))
        assertTrue(hits().isEmpty())
        sample.put("mode", "ready")
        confirm()
        verifyCurrentPixels(1, colors[1])
        assertEquals(listOf("/manifest", "/0.png", "/1.png", "/2.png"), hits())
    }

    @Test fun coldOfflineReader() {
        check(NetState.header(ui.activity) == "offline_confirmed")
        open()
        verifyPixels()
        assertTrue(hits().isEmpty())
        Log.i("ChapterRefetchQA", "飞行模式冷启动：第 1–3 页中心像素均吻合，原站请求 0")
    }
}
