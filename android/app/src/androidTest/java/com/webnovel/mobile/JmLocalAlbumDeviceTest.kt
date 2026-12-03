package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.Color
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.captureToImage
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Kwarg
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File

class JmLocalAlbumDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    @Test fun validAlbumPageDisplaysOfflineAndSurvivesSelectiveRebuild() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val avd = Shell.run("getprop ro.boot.qemu.avd_name").trim()
        check((ctx.packageName.endsWith(".inboxqa") && avd == "ReaderLocalAlbum") ||
            (ctx.packageName.endsWith(".cbrqa") && avd == "ReaderCbr063"))
        val id = System.currentTimeMillis().toString()
        val work = File(OfflineStore.runtimeDir(ctx), "manga/downloads/jm/$id")
        check(!work.exists())
        val chapter = File(work, id)
        check(chapter.mkdirs())
        val gateway = EngineGateway(ctx)
        var loader: coil.ImageLoader? = null
        try {
            val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
            val row = JSONObject().put("id", id).put("name", "样章").put("group", "默认").put("download_page_count", 1)
            File(work, "_info.json").writeText(JSONObject().put("source", "jm").put("comic_id", id)
                .put("title", "单话离线读图样本").put("chapters", JSONArray().put(row)).toString())
            val color = Color.rgb(36, 135, 112)
            val bitmap = Bitmap.createBitmap(320, 400, Bitmap.Config.ARGB_8888)
            bitmap.eraseColor(color)
            val noise = java.util.Random(17)
            val margin = IntArray(32 * 400) { Color.rgb(noise.nextInt(256), noise.nextInt(256), noise.nextInt(256)) }
            bitmap.setPixels(margin, 0, 32, 0, 0, 32, 400)
            val page = File(chapter, "0000.png")
            page.outputStream().use { check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)) }
            bitmap.recycle()
            val original = page.readBytes()
            val base = "/api/manga/jm/$id"
            val marker = File(chapter, "_processed.json")
            marker.writeText("""{"jm":{"version":2}}""")
            val old = runBlocking { gateway.httpText(ep.port, "$base/chapter/$id/img/0?catalog=local") }
            assertEquals(409, old.code)
            val staleRebuild = runBlocking { gateway.httpPost(ep.port, "$base/rebuild-images", "{}").parsed() }
            assertEquals(1, staleRebuild.getInt("pending_pages"))
            assertEquals(0, staleRebuild.getInt("removed_files"))
            assertArrayEquals(original, page.readBytes())
            val py = Python.getInstance()
            val fresh = py.getModule("engine.manga.jm").callAttr("Jm", Kwarg("state_dir", ctx.cacheDir.absolutePath))
            val transfer = py.getModule("engine.manga.downloader").callAttr("ImageDownloader", fresh, work.absolutePath)
            val failed = runCatching {
                transfer.callAttr("get", "https://offline.example.invalid/0000.png", id, id, 0, Kwarg("timeout", 1))
            }.exceptionOrNull()
            assertTrue("旧处理页断网重取须明确失败", failed is com.chaquo.python.PyException)
            assertArrayEquals(original, page.readBytes())
            assertEquals(2, JSONObject(marker.readText()).getJSONObject("jm").getInt("version"))
            // Independent control: a current generation already on disk renders without fetching.
            marker.writeText("""{"jm":{"version":3}}""")
            val saved = transfer.callAttr("get", "https://offline.example.invalid/0000.png", id, id, 0).asList()
            assertArrayEquals(original, saved.first().toJava(ByteArray::class.java))
            val ids = py.getModule("json").callAttr("loads", JSONArray().put(id).toString())
            val budget = py.getModule("engine.manga.reserve_budget").callAttr("inspect", work.absolutePath,
                ids, fresh, Kwarg("comic_id", id))
            assertEquals(listOf(id), budget.callAttr("get", "complete").asList().map { it.toString() })
            val rebuilt = runBlocking { gateway.httpPost(ep.port, "$base/rebuild-images", "{}").parsed() }
            assertEquals(0, rebuilt.getInt("removed_files"))
            assertArrayEquals(original, page.readBytes())

            val images = engineImageLoader(ctx, ep)
            loader = images
            ui.setContent {
                MaterialTheme {
                    MangaReaderScreen(gateway, ep, "jm", id, 0, 1, images, {},
                        startChapterId = id, localCatalog = true, requireChapterId = true)
                }
            }
            val image = hasContentDescription("第 1 页")
            ui.waitUntil("显示原页中心像素", 30_000) {
                if (ui.onAllNodes(image, useUnmergedTree = true).fetchSemanticsNodes().size != 1) false
                else {
                    val pixels = ui.onNode(image, useUnmergedTree = true).captureToImage().toPixelMap()
                    pixels[pixels.width / 2, pixels.height / 2].toArgb() == color
                }
            }
        } finally {
            ui.activityRule.scenario.close()
            loader?.let(::releaseEngineImageLoader)
            gateway.close()
            work.deleteRecursively()
        }
    }
}
