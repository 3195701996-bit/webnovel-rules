package com.webnovel.mobile

import android.content.Intent
import android.net.Uri
import android.os.Build
import androidx.activity.compose.setContent
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import com.chaquo.python.Kwarg
import org.junit.*
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

private fun fixtureFolder() = InstrumentationRegistry.getArguments().getString("cacheFixture", "ReaderCache080")

/** Host runs each phase after force-stop on the dedicated emulator. */
class MangaCacheLocationDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".cache080qa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderCache080")
        }
    }
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val runtime get() = OfflineStore.runtimeDir(ctx)
    private val old get() = File(runtime, "manga/_cache")
    private val page = "mangadex/harbor/tide/0001.jpg"
    private val realDownload get() = File(runtime, "manga/downloads/mangadex/atlas/lights/0000.jpg")
    private fun click(text: String) {
        val match = hasText(text) and hasClickAction() and isEnabled()
        ui.waitUntil(45_000) { ui.onAllNodes(match).fetchSemanticsNodes().isNotEmpty() }
        val node = ui.onAllNodes(match)[0]
        if (!node.isDisplayed()) node.performScrollTo()
        node.performClick()
    }
    private fun connect() = EngineGateway(ctx).let { gw ->
        try { (runBlocking { gw.connect() } as EngineState.Ready).endpoint } finally { gw.close() }
    }
    private fun webPage(ep: EngineEndpoint, path: String): ByteArray {
        val con = URL(ep.origin + "/api/manga/" + path).openConnection() as HttpURLConnection
        try {
            con.setRequestProperty("X-Mobile-Token", ep.token)
            assertEquals(200, con.responseCode)
            return con.inputStream.use { it.readBytes() }
        } finally { con.disconnect() }
    }
    private fun pick(directory: String) {
        click("选择本机缓存目录")
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        fun under(n: android.view.accessibility.AccessibilityNodeInfo, id: String) =
            generateSequence(n) { it.parent }.any { it.viewIdResourceName?.substringAfterLast('/') == id }
        ui.pickDocumentNode { it.text?.toString() in setOf(Build.MODEL,"Internal storage","内部存储空间") && under(it,"roots_list") }
        ui.pickDocumentNode { it.text?.toString() == "Documents" && under(it,"dir_list") }
        ui.pickDocumentNode { it.text?.toString() == directory && under(it,"dir_list") }
        ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("use this folder","使用此文件夹") }
        ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("allow","允许") }
    }
    @Test fun selectTreeWithExistingFiles() {
        connect()
        val bytes = SelfTestComic.makeJpeg(7)
        File(old, page).apply { parentFile!!.mkdirs(); writeBytes(bytes) }
        File(old, page.replace("0001", "0000")).writeBytes(SelfTestComic.makeJpeg(5))
        File(old, "mangadex/harbor/_info.json").writeText("""{"chapters":[{"id":"tide","name":"港口潮位","download_page_count":2}]}""")
        File(runtime, "manga/_history.json").writeText("""{"mangadex:harbor":{"ts":12345,"chapter_id":"tide","chapter_label":"港口潮位","pos":"港口潮位 P2"}}""")
        realDownload.apply { parentFile!!.mkdirs(); writeBytes(SelfTestComic.makeJpeg(8)) }
        click("设置")
        click("存储管理")
        pick(fixtureFolder())
        click("保存目录选择")
        ui.waitUntil(8_000) { MangaCacheLocation.pending(ctx) != null ||
            ui.onAllNodes(hasText("直接写入", substring = true)).fetchSemanticsNodes().isNotEmpty() }
        assertNotNull(MangaCacheLocation.pending(ctx))
        assertEquals(old, MangaCacheLocation.rootFor(runtime))
    }

    @Test fun detectConflictAndRetry() {
        connect()
        assertTrue(MangaCacheLocation.message(ctx), MangaCacheLocation.failed(ctx))
        assertEquals(old, MangaCacheLocation.rootFor(runtime))
        assertArrayEquals(SelfTestComic.makeJpeg(7), File(old,page).readBytes())
        click("设置"); click("存储管理"); click("重试迁移")
        ui.waitUntil(5_000) { !MangaCacheLocation.failed(ctx) }
    }

    @Test fun migratedEngineAndOfflineResume() {
        val ep = connect()
        val selected = MangaCacheLocation.rootFor(runtime)
        assertNotEquals(MangaCacheLocation.message(ctx), old, selected)
        val expected = File(old, page).readBytes()
        assertArrayEquals(expected, File(selected, page).readBytes())
        assertArrayEquals(expected, webPage(ep, "mangadex/harbor/chapter/tide/img/1?catalog=cached"))
        assertArrayEquals(realDownload.readBytes(), webPage(ep, "mangadex/atlas/chapter/lights/img/0?catalog=local"))
        val py = Python.getInstance()
        val builtins = py.getBuiltins()
        val scope = builtins.callAttr("dict", Kwarg("image", builtins.callAttr("bytes", expected)))
        builtins.callAttr("exec", """
            from unittest.mock import patch
            from types import SimpleNamespace
            transport = patch('engine.manga.downloader.fetch_image_checked',
                              return_value=SimpleNamespace(status_code=200, content=image))
            fetch = transport.start()
        """.trimIndent(), scope)
        try {
            val proxy = "mangadex/harbor/chapter/new/proxy?u=https%3A%2F%2Fimages.example.org%2Ftide.jpg"
            assertArrayEquals(expected, webPage(ep, proxy))
            assertArrayEquals(expected, webPage(ep, proxy))
            builtins.callAttr("exec", "fetch.assert_called_once()", scope)
            val stored = File(selected, "mangadex/harbor/new").listFiles()!!.single()
            assertArrayEquals(expected, stored.readBytes())
            assertFalse(File(old,"mangadex/harbor/new").exists())
        } finally { builtins.callAttr("exec", "transport.stop()", scope) }
        val urls = py.getBuiltins().callAttr("list", arrayOf("https://example.invalid/cache-test.jpg"))
        py.getModule("server.state").callAttr("_chapter_images_disk_save", "mangadex", "harbor", "new", urls)
        assertTrue(File(selected,"mangadex/harbor/new_imgs.json").isFile)
        assertFalse(File(old,"mangadex/harbor/new_imgs.json").exists())
        val dest = (runBlocking { resolveRecentShortcut(runtime) } as ShortcutResult.Open).dest as Dest.OfflineManga
        assertEquals(Dest.OfflineManga("mangadex","harbor","tide",2), dest)
        val files = OfflineStore.mangaChaptersFrom(runtime,"mangadex","harbor").single().second
        assertEquals(File(selected,page), files[1])
        val loader = ImageLoader.Builder(ctx).build()
        try {
            ui.activityRule.scenario.onActivity { a -> a.setContent {
                OfflineMangaReaderScreen("mangadex","harbor", loader, "tide", 2) {}
            } }
            ui.waitUntil(10_000) { ui.onAllNodesWithContentDescription("0001.jpg").fetchSemanticsNodes().isNotEmpty() }
            ui.onNodeWithContentDescription("0001.jpg").assertIsDisplayed()
        } finally { loader.shutdown() }
    }

    @Test fun losePersistedGrant() {
        val ep = connect()
        assertArrayEquals(File(old,page).readBytes(), webPage(ep,
            "mangadex/harbor/chapter/new/proxy?u=https%3A%2F%2Fimages.example.org%2Ftide.jpg"))
        val active = MangaCacheLocation.active(ctx)
        assertFalse(active.internal)
        ctx.contentResolver.releasePersistableUriPermission(Uri.parse(active.tree),
            Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
    }

    @Test fun fallbackAfterGrantLoss() {
        val ep = connect()
        assertEquals(old, MangaCacheLocation.rootFor(runtime))
        assertTrue(MangaCacheLocation.message(ctx).contains("退回"))
        assertArrayEquals(File(old,page).readBytes(), webPage(ep,"mangadex/harbor/chapter/tide/img/1?catalog=cached"))
        assertArrayEquals(realDownload.readBytes(), webPage(ep,"mangadex/atlas/chapter/lights/img/0?catalog=local"))
        assertEquals(Dest.OfflineManga("mangadex","harbor","tide",2),
            (runBlocking { resolveRecentShortcut(runtime) } as ShortcutResult.Open).dest)
    }

    @Test fun chooseNewWritesOnly() {
        connect()
        click("设置")
        click("存储管理")
        pick(fixtureFolder() + "Fresh")
        click("仅将新缓存写入这里")
        click("保存目录选择")
        ui.waitUntil(8_000) { MangaCacheLocation.pending(ctx)?.label?.contains(fixtureFolder() + "Fresh/") == true }
    }

    @Test fun freshCacheAndScheduleReturn() {
        val ep = connect()
        val selected = MangaCacheLocation.rootFor(runtime)
        assertTrue(selected.path.contains(fixtureFolder() + "Fresh/"))
        assertFalse(File(selected,page).exists())
        assertTrue(File(old,page).exists())
        assertArrayEquals(realDownload.readBytes(), webPage(ep,"mangadex/atlas/chapter/lights/img/0?catalog=local"))
        click("设置")
        click("存储管理")
        click("退回应用内原目录")
        click("取消切换")
        ui.waitUntil(5_000) { MangaCacheLocation.pending(ctx) == null }
        click("退回应用内原目录")
        ui.waitUntil(5_000) { MangaCacheLocation.pending(ctx)?.internal == true }
    }

    @Test fun returnedDefault() {
        val ep = connect()
        assertTrue(MangaCacheLocation.active(ctx).internal)
        assertEquals(old, MangaCacheLocation.rootFor(runtime))
        assertArrayEquals(File(old,page).readBytes(), webPage(ep,"mangadex/harbor/chapter/tide/img/1?catalog=cached"))
    }
}

/** This instrumentation starts neither MainActivity nor LocalServerService. */
class MangaCacheColdOfflineTest {
    @Test fun resumeWithEngineStopped() {
        MangaCacheLocationDeviceTest.isolatedOnly()
        assertFalse(Python.isStarted())
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val runtime = OfflineStore.runtimeDir(ctx)
        val location = MangaCacheLocation.rootFor(runtime)
        assertTrue(location.path.contains("/" + fixtureFolder() + "/WebNovelCache-"))
        val target = (runBlocking { resolveRecentShortcut(runtime) } as ShortcutResult.Open).dest
        assertEquals(Dest.OfflineManga("mangadex","harbor","tide",2), target)
        val pages = OfflineStore.mangaChapters(ctx,"mangadex","harbor").single().second
        assertEquals(File(location, "mangadex/harbor/tide/0001.jpg"), pages[1])
        val bitmap = android.graphics.BitmapFactory.decodeFile(pages[1].path)
        assertEquals(600, bitmap.height)
        bitmap.recycle()
        assertFalse(Python.isStarted())

        Python.start(com.chaquo.python.android.AndroidPlatform(ctx))
        val py = Python.getInstance()
        py.getModule("android_speech_segments")
        val modules = py.getModule("sys").get("modules")!!
        assertFalse(modules.callAttr("__contains__", "engine.config").toBoolean())
        val gw = EngineGateway(ctx)
        try {
            assertTrue(runBlocking { gw.connect() } is EngineState.Ready)
            assertEquals(location.path, py.getModule("engine.config").get("MANGA_CACHE_DIR").toString())
        } finally { gw.close() }
    }
}
