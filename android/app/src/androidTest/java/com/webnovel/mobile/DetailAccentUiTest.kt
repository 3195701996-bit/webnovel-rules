package com.webnovel.mobile

import android.content.ComponentName
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Color
import android.util.Base64
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.core.graphics.ColorUtils
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.io.File
import java.security.MessageDigest

class DetailAccentUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val novel = SelfTestBook("qa_accent_" + java.util.UUID.randomUUID(), "沿岸观测录")
    private val comic = SelfTestComic()
    private val prefs get() = ctx.getSharedPreferences("detail_accent", 0)
    private val root get() = OfflineStore.runtimeDir(ctx)
    private val novelDir get() = File(root, "books/${novel.bookKey}")
    private val mangaDir get() = File(root, "manga/downloads/${comic.sourceKey}/${comic.comicIdValue}")
    private val metadata get() = File(root, personalMetadataPath(comic.sourceKey, comic.comicIdValue))
    private val url = "https://example.invalid/fixture/cover.png"
    private val cached get() = File(novelDir, "source-cover-${digest(url.toByteArray())}.img")
    private val red = Color.rgb(159, 43, 51)
    private val green = Color.rgb(22, 103, 62)
    private val blue = Color.rgb(30, 60, 153)
    private var seeded = false
    private var oldNight = ""
    private var oldContrast = ""
    private var oldFixed: String? = null
    private var oldCover = false

    @Before fun setup() {
        assumeTrue("配色专项使用测试模拟器", Shell.run("getprop ro.kernel.qemu").trim() == "1")
        oldNight = Shell.run("cmd uimode night").substringAfter(":").trim()
        oldContrast = Shell.run("settings get secure high_text_contrast_enabled").trim()
        oldFixed = prefs.getString("fixed", null); oldCover = prefs.getBoolean("cover", false)
        seeded = true
        prefs.edit().clear().commit()
        Shell.run("cmd uimode night no"); Shell.run("settings put secure high_text_contrast_enabled 0")
        novel.create(); comic.create()
        bookCover { it.put("cover", url) }
        cached.writeBytes(png(red))
        File(mangaDir, "cover.png").writeBytes(png(green))
        ui.activityRule.scenario.recreate()
    }

    @After fun cleanup() {
        if (!seeded) return
        ui.activityRule.scenario.close()
        metadata.delete(); novel.cleanupFixtureOnly(); comic.cleanupFixtureOnly()
        prefs.edit().clear().putBoolean("cover", oldCover).putString("fixed", oldFixed).commit()
        if (oldContrast == "null") Shell.run("settings delete secure high_text_contrast_enabled")
        else Shell.run("settings put secure high_text_contrast_enabled $oldContrast")
        if (oldNight in listOf("yes","no","auto","custom")) Shell.run("cmd uimode night $oldNight")
    }

    private fun digest(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
    private fun png(ink: Int): ByteArray {
        val image = Bitmap.createBitmap(90, 120, Bitmap.Config.ARGB_8888)
        image.eraseColor(Color.WHITE)
        for (y in 8..111) for (x in 8..81) image.setPixel(x, y, ink)
        val out = ByteArrayOutputStream()
        image.compress(Bitmap.CompressFormat.PNG, 100, out); image.recycle()
        return out.toByteArray()
    }
    private fun bookCover(change: (JSONObject) -> Unit) {
        val file = File(novelDir, "_state.json")
        val state = JSONObject(file.readText())
        change(state.getJSONObject("book")); file.writeText(state.toString())
    }
    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 30_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun click(label: String) = wait(hasText(label) and hasClickAction()).performClick()
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun settings(cover: Boolean) {
        click("设置")
        wait(hasTestTag("detail_color_entry")).performScrollTo().performClick()
        click(if (cover) "随本地封面" else "固定配色")
        click("梅紫")
        wait(hasText("梅紫") and isSelected()).assertIsDisplayed()
        click("完成"); click("书架")
    }
    private fun manga() {
        ui.openCachedShelf()
        val card = hasTestTag("manga_cached:${comic.sourceKey}:${comic.comicIdValue}")
        wait(hasTestTag("shelf_cached_list")).performScrollToNode(card); wait(card).performClick()
    }
    private fun pixels(tag: String): Map<Int, Int> {
        val image = wait(hasTestTag(tag)).captureToImage().toPixelMap()
        val pixels = mutableMapOf<Int, Int>()
        val stride = if (tag == "detail_accent_surface") 11 else 2
        for (y in 0 until image.height step stride) for (x in 0 until image.width step stride) {
            val c = image[x, y].toArgb()
            pixels[c] = (pixels[c] ?: 0) + 1
        }
        return pixels
    }
    private fun verify(tag: String, name: String, ratio: Double = 4.5, accept: (Int) -> Boolean) {
        wait(hasTestTag(tag)).performScrollTo()
        var ink = 0
        ui.waitUntil("阅读按钮取得预期配色 $name", 15_000) {
            ink = pixels(tag).maxBy { it.value }.key
            accept(ink)
        }
        val surface = pixels("detail_accent_surface").maxBy { it.value }.key
        assertTrue("$name 按钮与页面对比", ColorUtils.calculateContrast(ink, surface) >= ratio)
        assertTrue("$name 按钮文字对比", pixels(tag).any { (c,n) ->
            c in listOf(Color.BLACK, Color.WHITE) && n >= 5 && ColorUtils.calculateContrast(c, ink) >= ratio
        })
        android.util.Log.i("Cover099", "$name 背景=%08x 强调=%08x 对比=%.2f".format(surface, ink, ColorUtils.calculateContrast(ink,surface)))
    }
    private fun shot(name: String) {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        automation.waitForIdle(200, 4000)
        val bitmap = automation.takeScreenshot()
        if (name.contains("深色")) {
            val statusBackground = bitmap.getPixel(bitmap.width / 2, 6)
            assertTrue("深色状态栏上的浅色图标须可见", ColorUtils.calculateContrast(Color.WHITE, statusBackground) >= 7)
        }
        val width = ctx.resources.configuration.screenWidthDp
        try { File(ctx.getExternalFilesDir(null), "accent-${width}dp-$name.png").outputStream().use {
            assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it))
        } } finally { bitmap.recycle() }
    }

    @Test fun realDetailsSwitchBetweenFixedAndCoverAcrossRestarts() {
        settings(false); ui.openCachedNovel(novel.title)
        verify("novel_detail_read","固定") { it == FixedAccent.Plum.rgb }
        back(); settings(true); ui.activityRule.scenario.recreate()
        ui.openCachedNovel(novel.title)
        verify("novel_detail_read","小说本地书源封面") { it == red }
        shot("小说浅色"); back(); manga()
        verify("manga_read_primary","漫画本地封面") { it == green }
        shot("漫画浅色"); back()
        val record = JSONObject().put("source", comic.sourceKey).put("comic_id", comic.comicIdValue).put("revision",1)
            .put("title","").put("description","").put("cover_b64",Base64.encodeToString(png(blue),Base64.NO_WRAP))
        metadata.parentFile!!.mkdirs(); metadata.writeText(record.toString())
        manga(); verify("manga_read_primary","个人替换封面") { it == blue }
        back(); assertTrue(cached.delete())
        ui.openCachedNovel(novel.title); verify("novel_detail_read","无图回退") { it == FixedAccent.Plum.rgb }
        back(); cached.writeText("not a bitmap")
        ui.openCachedNovel(novel.title); verify("novel_detail_read","损坏回退") { it == FixedAccent.Plum.rgb }
        back(); cached.writeBytes(png(red)); settings(false); manga()
        verify("manga_read_primary","重新固定") { it == FixedAccent.Plum.rgb }
    }

    @Test fun darkHighContrastAndDiskOnlyDetails() {
        settings(true)
        val data = png(red)
        val asset = digest(data) + ".png"
        File(novelDir,"assets").mkdirs(); File(novelDir,"assets/$asset").writeBytes(data)
        bookCover { it.put("epub_cover", asset) }
        assertTrue(cached.delete())
        Shell.run("cmd uimode night yes"); Shell.run("settings put secure high_text_contrast_enabled 1")
        ui.activityRule.scenario.recreate(); ui.openCachedNovel(novel.title)
        verify("novel_detail_read","深色高对比 EPUB",7.0) { Color.red(it) > Color.blue(it) + 20 && it != red }
        shot("小说深色高对比"); back(); manga()
        verify("manga_read_primary","深色高对比漫画",7.0) { Color.green(it) > Color.red(it) + 20 && it != green }
        shot("漫画深色高对比"); back()
        val gateway = EngineGateway(ctx)
        val comp = ComponentName(ctx, LocalServerService::class.java)
        val old = ctx.packageManager.getComponentEnabledSetting(comp)
        try {
            runBlocking { assertTrue(gateway.connect() is EngineState.Ready); assertTrue(gateway.stopEngine()) }
            gateway.close()
            ctx.packageManager.setComponentEnabledSetting(comp, PackageManager.COMPONENT_ENABLED_STATE_DISABLED, PackageManager.DONT_KILL_APP)
            ui.activityRule.scenario.recreate()
            val shelf = wait(hasTestTag("offline_shelf"))
            shelf.performScrollToNode(hasText(novel.title)); click(novel.title)
            verify("disk_resume","纯磁盘小说",7.0) { Color.red(it) > Color.blue(it) + 20 }
            back()
            wait(hasTestTag("offline_shelf")).performScrollToNode(hasText("作品详情")); click("作品详情")
            verify("manga_read_primary","纯磁盘漫画",7.0) { Color.green(it) > Color.red(it) + 20 }
            click("阅读本地漫画"); wait(hasTestTag("offline_manga_pages"))
        } finally {
            gateway.close(); ctx.packageManager.setComponentEnabledSetting(comp, old, PackageManager.DONT_KILL_APP)
        }
    }

    @Test fun neutralTransparentAndForeignAssetsHaveNoAccent() {
        val cover = DetailCover.Manga(comic.sourceKey, comic.comicIdValue)
        val downloaded = File(mangaDir, "cover.png")
        val inCache = File(root, "manga/_cache/${comic.sourceKey}/${comic.comicIdValue}/cover.png")
        inCache.parentFile!!.mkdirs()
        inCache.writeBytes(png(blue))
        assertEquals(green, readDetailAccent(ctx, cover))
        assertTrue(downloaded.delete())
        assertEquals(blue, readDetailAccent(ctx, cover))
        metadata.parentFile!!.mkdirs()
        metadata.writeText("{}")
        assertEquals(blue, readDetailAccent(ctx, cover))
        assertNull(readDetailAccent(ctx, DetailCover.Manga(comic.sourceKey, comic.comicIdValue + "-other")))

        cached.writeBytes(png(Color.GRAY)); assertNull(readDetailAccent(ctx, DetailCover.Novel(novel.bookKey)))
        cached.writeBytes(png(Color.TRANSPARENT)); assertNull(readDetailAccent(ctx, DetailCover.Novel(novel.bookKey)))
        val foreign = File(ctx.cacheDir,"accent-foreign.png").apply { writeBytes(png(red)) }
        try {
            assertTrue(cached.delete())
            android.system.Os.symlink(foreign.absolutePath,cached.absolutePath)
            assertTrue(runCatching { readDetailAccent(ctx,DetailCover.Novel(novel.bookKey)) }.getOrNull() == null)
            assertNull(readDetailAccent(ctx,DetailCover.Manga("../downloads", comic.comicIdValue)))
        } finally { cached.delete(); foreign.delete() }
    }
}
