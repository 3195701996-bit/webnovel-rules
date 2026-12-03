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
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderLocalAlbum")
        val id = System.currentTimeMillis().toString()
        val work = File(OfflineStore.runtimeDir(ctx), "manga/downloads/jm/$id")
        check(!work.exists())
        val chapter = File(work, id)
        check(chapter.mkdirs())
        val gateway = EngineGateway(ctx)
        var loader: coil.ImageLoader? = null
        try {
            val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
            val row = JSONObject().put("id", id).put("name", "样章").put("group", "默认")
            File(work, "_info.json").writeText(JSONObject().put("source", "jm").put("comic_id", id)
                .put("title", "单话离线读图样本").put("chapters", JSONArray().put(row)).toString())
            val color = Color.rgb(36, 135, 112)
            val bitmap = Bitmap.createBitmap(320, 400, Bitmap.Config.ARGB_8888)
            bitmap.eraseColor(color)
            val page = File(chapter, "0000.png")
            page.outputStream().use { check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)) }
            bitmap.recycle()
            val original = page.readBytes()
            val base = "/api/manga/jm/$id"
            val marker = File(chapter, "_processed.json")
            marker.writeText("""{"jm":{"version":2}}""")
            val old = runBlocking { gateway.httpText(ep.port, "$base/chapter/$id/img/0?catalog=local") }
            assertEquals(409, old.code)
            marker.writeText("""{"jm":{"version":3}}""")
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
