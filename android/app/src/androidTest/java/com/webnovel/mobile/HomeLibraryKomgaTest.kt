package com.webnovel.mobile

import android.graphics.Bitmap
import android.net.Uri
import kotlinx.coroutines.runBlocking
import java.util.zip.ZipFile
import android.graphics.BitmapFactory
import android.graphics.Color
import android.util.Log
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.io.File

/** Private fixture provisioned in cache through run-as on a disposable emulator. */
class HomeLibraryKomgaTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private fun awaitNode(matcher: SemanticsMatcher, timeout: Long = 35_000): SemanticsNodeInteraction {
        ui.waitUntil(timeout) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(matcher)[0]
    }
    private fun click(text: String) = awaitNode(hasText(text) and hasClickAction() and isEnabled()).performClick()
    private fun back() { Shell.run("input keyevent KEYCODE_BACK"); ui.waitForIdle() }

    private fun seePage(evidence: File) {
        val pages = awaitNode(hasTestTag("manga_pages") or hasTestTag("manga_pager"))
        ui.waitUntil(35_000) {
            val pixels = pages.captureToImage().toPixelMap()
            var teal = 0
            for (y in 0 until pixels.height step 20) for (x in 0 until pixels.width step 20) {
                val p = pixels[x, y]
                if (p.red < .06f && p.green in .46f..0.55f && p.blue in .46f..0.55f) teal++
            }
            teal > 50
        }
        evidence.outputStream().use { pages.captureToImage().asAndroidBitmap().compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    @Test fun connectRotateKeyBrowseReadDownloadForgetAndReadLocalCopy() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val credentials = File(ctx.cacheDir, "home086-test.json")
        assumeTrue(Shell.run("getprop ro.boot.qemu.avd_name").trim() == "HomeLibrary086_API35" && credentials.isFile)
        val fixture = JSONObject(credentials.readText())
        val name = "海岸连接"
        click("浏览")
        click("家庭书库")
        awaitNode(hasText("还没有连接家庭书库。"))
        click("连接 Komga 服务器")
        ui.onNodeWithTag("home_connection_name").performTextReplacement(name)
        ui.onNodeWithTag("home_connection_url").performTextReplacement(fixture.getString("url"))
        ui.onNodeWithTag("home_connection_key").performTextReplacement("invalid-synthetic-key")
        click("验证并连接")
        awaitNode(hasText("账号或密钥无权访问", substring = true))
        ui.onNodeWithTag("home_connection_key").performTextReplacement(fixture.getString("first"))
        click("验证并连接")
        awaitNode(hasText("海岸图册"))
        back()
        click("更新密钥")
        ui.onNodeWithTag("home_connection_key").performTextReplacement(fixture.getString("second"))
        click("验证并更新")
        awaitNode(hasText("海岸图册"))
        val audit = EngineGateway(ctx)
        val archive = File(ctx.cacheDir, "home086-backup.zip")
        try {
            val ep = (runBlocking { audit.connect() } as EngineState.Ready).endpoint
            val secrets = listOf(fixture.getString("first"), fixture.getString("second"))
            for (path in listOf("/api/diagnostics/report", "/api/sources/export", "/api/home-libraries/connections")) {
                val reply = runBlocking { audit.httpText(ep.port, path) }
                assertTrue("Expected a readable public export", reply.ok)
                assertTrue("Secret in response", secrets.none { it in reply.body })
            }
            runBlocking { Backup.create(ctx, Uri.fromFile(archive), "home086") }
            ZipFile(archive).use { zip -> zip.entries().asSequence().forEach { entry ->
                assertFalse("Credential store in backup", entry.name.contains("komga.sqlite3"))
                val content = zip.getInputStream(entry).use { it.readBytes().toString(Charsets.ISO_8859_1) }
                assertTrue("Secret in a decompressed backup entry", secrets.none { it in content })
            } }
        } finally { archive.delete(); audit.close() }
        click("海岸图册")
        ui.onNodeWithTag("home_series_query").performTextReplacement("查无此系列")
        click("搜索")
        awaitNode(hasText("此书库中没有匹配的系列。"))
        ui.onNodeWithTag("home_series_query").performTextReplacement("海岸")
        click("搜索")
        click("海岸交班簿")
        awaitNode(hasTestTag("manga_read_primary")).performClick()
        seePage(File(ctx.cacheDir, "home086-remote.png"))
        Log.i("Home086", "account-bound series opened; remote first page contains fixture teal pixels")
        back()
        val catalog = awaitNode(hasTestTag("manga_detail_list"))
        catalog.performScrollToNode(hasText("下载") and hasClickAction())
        click("下载")
        click("补齐下载")
        var work = ""
        ui.waitUntil(60_000) {
            val item = OfflineStore.manga(ctx).singleOrNull { it.source == "komga" && it.imageCount == 6 }
            if (item != null) work = item.comicId
            item != null
        }
        val volumes = OfflineStore.mangaChapters(ctx, "komga", work)
        assertEquals(listOf(3, 3), volumes.map { it.second.size })
        val expected = listOf(Color.rgb(0,128,128), Color.rgb(255,165,0), Color.rgb(0,0,128))
        for ((_, pages) in volumes) for ((page, file) in pages.withIndex()) {
            val image = requireNotNull(BitmapFactory.decodeFile(file.absolutePath))
            assertEquals(386, image.width)
            assertEquals(570, image.height)
            assertEquals(expected[page], image.getPixel(16, 16))
            image.recycle()
        }
        Log.i("Home086", "2 volumes, 6 decoded local images; each 386x570 with matching source page color")
        back() // download pane to catalog
        val more = hasTestTag("manga_detail_more")
        catalog.performScrollToNode(more)
        ui.onNode(more).performClick()
        val importCopy = "将完整下载的册转为独立本地 CBZ"
        catalog.performScrollToNode(hasText(importCopy))
        click(importCopy)
        awaitNode(hasTestTag("manga_read_primary"))
        val copy = OfflineStore.manga(ctx).single { it.source == "local_cbz" && it.imageCount == 6 }
        assertNotEquals(work, copy.comicId)
        val original = File(OfflineStore.runtimeDir(ctx), "manga/downloads/local_cbz/${copy.comicId}/original.cbz")
        ZipFile(original).use { zip -> assertEquals(6, zip.entries().asSequence().count {
            it.name.endsWith(".png", ignoreCase = true) || it.name.endsWith(".jpg", ignoreCase = true)
        }) }
        back() // imported local detail to source tools
        back() // tools to catalog
        back() // catalog to original series query
        awaitNode(hasTestTag("home_series_query") and hasText("海岸"))
        back()
        back()
        click("移除连接")
        click("取消")
        click("移除连接")
        click("确认移除")
        awaitNode(hasText("还没有连接家庭书库。"))
        back()
        ui.openCachedShelf()
        awaitNode(hasTestTag("manga_cached:komga:$work") and hasText("家庭书库副本")).performClick()
        awaitNode(hasTestTag("manga_read_primary")).performClick()
        seePage(File(ctx.cacheDir, "home086-local.png"))
        Log.i("Home086", "connection removed; first page rendered from cached shelf")
        back()
        awaitNode(hasTestTag("manga_detail_list"))
        back()
        ui.openCachedShelf()
        val localCard = hasTestTag("manga_cached:local_cbz:${copy.comicId}") and hasText("本地 CBZ 导入")
        awaitNode(hasTestTag("shelf_cached_list")).performScrollToNode(localCard)
        awaitNode(localCard).performClick()
        awaitNode(hasTestTag("manga_read_primary")).performClick()
        seePage(File(ctx.cacheDir, "home086-independent.png"))
        Log.i("Home086", "independent local_cbz with six archived pages opened after source removal; diagnostics and backup exclude both keys")
    }
}
