package com.webnovel.mobile

import android.graphics.*
import android.util.Log
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import kotlinx.coroutines.runBlocking
import org.junit.*
import org.junit.Assert.*
import org.junit.Assume.assumeTrue

class MangaDialogueDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx
        get() = ui.activity.applicationContext

    @Before
    fun isolated() {
        assumeTrue(
            ctx.packageName.endsWith(".dialogue030qa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderDialogue030"
        )
    }

    private fun node(m: SemanticsMatcher, timeout: Long = 24000): SemanticsNodeInteraction {
        try {
            ui.waitUntil(timeout) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        } catch (e: ComposeTimeoutException) {
            val all = ui.onAllNodes(isRoot())
            throw AssertionError(
                "${m.description}\n" +
                    all.fetchSemanticsNodes().indices.joinToString("\n") {
                        all[it].printToString(10)
                    },
                e,
            )
        }
        return ui.onAllNodes(m)[0]
    }

    private fun click(s: String) =
        node(hasText(s) and isEnabled() and hasClickAction()).performClick()

    private fun synthetic(
        file: File,
        labels: List<String> = listOf("Harbor lights", "Silver moon"),
    ) {
        val b = Bitmap.createBitmap(960, 750, Bitmap.Config.ARGB_8888)
        val c = Canvas(b)
        c.drawColor(Color.rgb(45, 63, 83))
        val paint = Paint(Paint.ANTI_ALIAS_FLAG)
        for ((i, label) in labels.withIndex()) {
            val x = 120f + i * 220
            val y = 90f + i * 300
            paint.color = Color.WHITE
            c.drawOval(x - 45, y - 45, x + 395, y + 110, paint)
            paint.color = Color.BLACK
            paint.textSize = 42f
            c.drawText(label, x, y + 48, paint)
        }
        file.outputStream().use { b.compress(Bitmap.CompressFormat.JPEG, 94, it) }
        b.recycle()
    }

    private fun flow(published: Boolean) {
        val real = File(ctx.cacheDir, "pepper-p2.jpg")
        if (published) assumeTrue("需作者公开页样本", real.isFile)
        val book = SelfTestComic()
        book.create()
        val gateway = EngineGateway(ctx)
        val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        val loader = engineImageLoader(ctx, ep)
        try {
            val dir =
                File(
                    ctx.filesDir,
                    "runtime/manga/downloads/${book.sourceKey}/${book.comicIdValue}/${SelfTestComic.CH1_ID}",
                )
            val original = File(dir, "0000.jpg")
            if (published) real.copyTo(original, true) else synthetic(original)
            val originalBytes = original.readBytes()
            ReaderPrefs.save(
                ctx,
                ReaderPrefs.load(ctx)
                    .copy(horizontalPaging = true, wideSpreads = false, mangaPrefetchPages = 0),
            )
            ui.activityRule.scenario.onActivity { activity ->
                activity.setContent {
                    MaterialTheme {
                        MangaReaderScreen(
                            gateway,
                            ep,
                            book.sourceKey,
                            book.comicIdValue,
                            0,
                            1,
                            loader,
                            {},
                            localCatalog = true,
                        )
                    }
                }
            }
            node(hasContentDescription("第 1 页"))
            ui.tapReaderCenterAndShowControls()
            node(hasTestTag("dialogue_open") and isEnabled()).performScrollTo().performClick()
            val txt = node(hasTestTag("dialogue_text"))
            val lines = mutableListOf<String>()
            do {
                val value =
                    txt.fetchSemanticsNode()
                        .config[androidx.compose.ui.semantics.SemanticsProperties.Text]
                        .joinToString()
                lines.add(value)
                if (lines.size == 1) {
                    click("查看整页")
                    click("放大对白")
                }
                if (ui.onAllNodes(hasText("下一处") and isEnabled()).fetchSemanticsNodes().isEmpty())
                    break
                click("下一处")
            } while (lines.size < 100)
            Log.i("Dialogue030", "OCR readback: " + lines)
            assertTrue(lines.size >= 2)
            if (published) assertTrue(lines.any { it.contains("think", true) })
            else {
                assertEquals(2, lines.size)
                assertTrue(lines[0].contains("Harbor", true))
                assertTrue(lines[1].contains("moon", true))
            }
            repeat(lines.lastIndex) { click("上一处") }
            if (published) {
                val img = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
                File(ctx.cacheDir, "dialogue-real.png").outputStream().use {
                    img.compress(Bitmap.CompressFormat.PNG, 100, it)
                }
                img.recycle()
            }
            run {
                click("从此朗读")
                for (i in lines.indices) {
                    node(hasText("正在朗读第 ${i+1} 处"))
                    Log.i("Dialogue030", "system onStart ${i+1}: ${lines[i]}")
                }
                node(hasText("本页朗读完毕"))
                Log.i("Dialogue030", "final system onDone")
            }
            click("返回原页")
            node(hasContentDescription("第 1 页"))
            assertArrayEquals(originalBytes, original.readBytes())
            val history = runBlocking {
                gateway.httpText(
                    ep.port,
                    "/api/manga/history?source=${book.sourceKey}&comic_id=${book.comicIdValue}",
                )
            }
            assertTrue(
                org.json
                    .JSONObject(history.body)
                    .getJSONArray("history")
                    .getJSONObject(0)
                    .getString("pos")
                    .endsWith(" P1")
            )
        } finally {
            releaseEngineImageLoader(loader)
            gateway.close()
            book.cleanup()
        }
    }

    @Test
    fun diskReaderChineseWithoutServer() {
        val book = SelfTestComic()
        book.create()
        val loader = coil.ImageLoader.Builder(ctx).build()
        try {
            val dir =
                File(
                    ctx.filesDir,
                    "runtime/manga/downloads/${book.sourceKey}/${book.comicIdValue}/${SelfTestComic.CH1_ID}",
                )
            synthetic(File(dir, "0000.jpg"), listOf("海港灯光", "月亮升起"))
            ui.activityRule.scenario.onActivity {
                it.setContent {
                    MaterialTheme {
                        OfflineMangaReaderScreen(book.sourceKey, book.comicIdValue, loader) {}
                    }
                }
            }
            node(hasContentDescription("0000.jpg"))
            ui.openMangaReaderTools()
            node(hasTestTag("dialogue_open") and isEnabled()).performScrollTo().performClick()
            node(hasText("海港灯光"))
            click("下一处")
            node(hasText("月亮升起"))
            click("返回原页")
            node(hasContentDescription("0000.jpg"))
        } finally {
            loader.shutdown()
            book.cleanup()
        }
    }

    @Test fun twoBalloonsNativeAudioAndReturn() = flow(false)

    @Test fun publishedBalloonsAndOriginal() = flow(true)
}
