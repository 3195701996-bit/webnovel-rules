package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.ByteArrayOutputStream
import java.io.File
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*

class MergedCatalogEngineDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val root get() = File(OfflineStore.runtimeDir(ctx), "manga")
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private val a = SelfTestComic(source = "mangadex")
    private val b = SelfTestComic(source = "copymanga")
    private val created = mutableListOf<SelfTestComic>()
    private val common = "第一话 潮线"
    private val online = "外港在线附页"
    private val book = "港湾潮汐图志"
    private val ink = Color.rgb(30, 129, 111)
    private val onlineInk = Color.rgb(67, 76, 155)
    private val list = hasTestTag("merged_list")

    private fun ref(c: SelfTestComic) = EditionRef("manga", c.comicIdValue, book, c.sourceKey, local = true)
    private fun files(c: SelfTestComic) = File(root, "downloads/${c.sourceKey}/${c.comicIdValue}")
    private fun updateCatalog(c: SelfTestComic, ids: List<Int>) {
        val rows = JSONArray()
        for (n in ids) {
            val label = when {
                n == 3 -> online
                c === a && n == 2 -> "本源独章 岸站"
                else -> common
            }
            rows.put(JSONObject().put("id", "ch-$n").put("name", label).put("group", ""))
        }
        val cache = File(root, "_cache/${c.sourceKey}/${c.comicIdValue}/_info_full.json")
        val full = JSONObject(cache.readText())
        val data = full.getJSONObject("data").put("title", book).put("chapters", rows)
        File(files(c), "_info.json").writeText(data.toString())
        cache.writeText(full.toString())
    }
    private fun artwork(color: Int, label: String): ByteArray {
        val image = Bitmap.createBitmap(490, 680, Bitmap.Config.ARGB_8888)
        return try {
            Canvas(image).apply {
                drawColor(color)
                drawText(label, 20f, 58f, Paint(Paint.ANTI_ALIAS_FLAG).apply {
                    this.color = Color.WHITE
                    textSize = 27f
                })
            }
            ByteArrayOutputStream().use {
                check(image.compress(Bitmap.CompressFormat.JPEG, 95, it))
                it.toByteArray()
            }
        } finally { image.recycle() }
    }
    @Before fun prepare() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        for (c in listOf(a, b)) {
            c.create()
            created += c
            updateCatalog(c, listOf(1, 2, 3))
        }
        File(files(b), "ch-2/0000.jpg").writeBytes(artwork(ink, "Tide chart B / second entry"))
        runBlocking {
            val editions = EditionApi(gateway, ep.port)
            val current = editions.group(ref(a))
            editions.change(ref(a), current.editions.single(), current.revision,
                EditionChange.Link(ref(b), editions.group(ref(b)).revision))
        }
        ui.activityRule.scenario.recreate()
    }
    @After fun clean() {
        ui.activityRule.scenario.close()
        if (::ep.isInitialized && created.size == 2) runBlocking {
            val editions = EditionApi(gateway, ep.port)
            val current = editions.group(ref(a))
            if (current.editions.size > 1) editions.change(ref(a), current.editions.single { it.current },
                current.revision, EditionChange.Unlink)
        }
        val readingPages = ReadingPages(ctx)
        created.reversed().forEach { comic ->
            readingPages.close(ActivityBook("manga", comic.comicIdValue, comic.sourceKey))
            comic.cleanup()
        }
        gateway.close()
    }

    private fun waitFor(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 20_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun at(container: SemanticsMatcher, m: SemanticsMatcher): SemanticsNodeInteraction {
        val host = waitFor(container)
        ui.waitUntil(m.description, 20_000) { runCatching { host.performScrollToNode(m) }.isSuccess }
        return waitFor(m)
    }
    private fun fromShelf(full: Boolean = false) {
        ui.openCachedShelf()
        at(hasTestTag("shelf_cached_list"), hasTestTag("manga_cached:${a.sourceKey}:${a.comicIdValue}")).performClick()
        if (full) waitFor(hasText("查看完整目录") and hasClickAction()).performScrollTo().performClick()
        at(hasTestTag("manga_detail_list"), hasTestTag("merged_catalog_entry")).performClick()
        waitFor(list)
    }
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun screenshot(name: String) {
        inst.uiAutomation.waitForIdle(300, 3000)
        val bmp = inst.uiAutomation.takeScreenshot()
        try {
            val dir = File(ctx.getExternalFilesDir(null), "merged-catalog-022").apply { mkdirs() }
            File(dir, "${ctx.resources.configuration.screenWidthDp}dp-$name.png").outputStream().use {
                check(bmp.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { bmp.recycle() }
    }
    private fun record(c: SelfTestComic): JSONObject? = File(root, "_history.json").takeIf { it.exists() }
        ?.let { JSONObject(it.readText()).optJSONObject("${c.sourceKey}:${c.comicIdValue}") }
    private fun expandCommon() = at(list, hasText(common) and hasClickAction()).performClick()
    private fun secondChoice() = at(list, hasText("来源目录第 2 项", substring = true) and hasText(b.sourceKey, substring = true) and hasClickAction())
    private fun currentIds(comic: SelfTestComic) = runBlocking {
        EngineData.mangaDetail(gateway.httpText(ep.port, comic.detailUrl).body)!!.readingChapters.map { it.id }
    }
    private fun checkArtwork(expected: Int) {
        ui.waitUntil(15_000) {
            val bmp = inst.uiAutomation.takeScreenshot()
            try {
                val c = bmp.getPixel(bmp.width / 2, bmp.height / 3)
                kotlin.math.abs(Color.green(c) - Color.green(expected)) < 10 &&
                    kotlin.math.abs(Color.red(c) - Color.red(expected)) < 10 &&
                    kotlin.math.abs(Color.blue(c) - Color.blue(expected)) < 10
            } finally { bmp.recycle() }
        }
    }

    @Test fun linkedSourcesFilterOnlineAndOpenTheChosenDuplicateByIdAfterReordering() {
        fromShelf()
        at(list, hasText("仅本地") and isSelected())
        expandCommon()
        val wanted = secondChoice().performScrollTo().assertIsDisplayed()
        val aBefore = record(a)?.toString()
        val bBefore = record(b)?.toString()
        assertNull(bBefore)
        screenshot("选择同名目录项")
        assertEquals(listOf("ch-1", "ch-2"), currentIds(b))
        updateCatalog(b, listOf(2, 1, 3))
        assertEquals(listOf("ch-2", "ch-1"), currentIds(b))
        wanted.performClick()
        waitFor(hasContentDescription("第 1 页")).assertIsDisplayed()
        ui.waitUntil(15_000) { record(b)?.optString("chapter_id") == "ch-2" }
        assertEquals(aBefore, record(a)?.toString())
        checkArtwork(ink)
        screenshot("所选来源原图")
        back()
        at(list, hasText("完整目录") and hasClickAction()).performClick()
        at(list, hasText(online) and hasClickAction()).performClick()
        at(list, hasText("在线目录", substring = true) and hasText(b.sourceKey, substring = true))
        screenshot("完整目录在线章节")
        at(list, hasText("仅本地") and hasClickAction()).performClick()
        at(list, hasTestTag("merged_query")).performTextReplacement(online)
        at(list, hasText("搜索") and hasClickAction()).performClick()
        at(list, hasText("没有匹配的章节。"))
        back()
        waitFor(hasTestTag("detail_pane_title"))
    }

    @Test fun completeDetailOpensAnOnlineOnlyPageFromTheExplicitSource() {
        MangaPrefetchFixture().use { cdn ->
            cdn.jpeg = artwork(onlineInk, "Tide chart A / online appendix")
            val remote = "http://127.0.0.1:${cdn.endpoint.port}${cdn.root}/chapter/tide/img/0"
            val manifest = File(root, "_cache/${a.sourceKey}/${a.comicIdValue}/ch-3_imgs.json")
            manifest.writeText(JSONObject().put("v", 2).put("urls", JSONArray().put(remote)).toString())
            try {
                fromShelf(full = true)
                at(list, hasText("完整目录") and isSelected())
                at(list, hasText(online) and hasClickAction()).performClick()
                at(list, hasText(a.sourceKey, substring = true) and hasText("在线目录", substring = true) and hasClickAction()).performClick()
                ui.waitUntil(20_000) { cdn.imagePages("tide").contains(1) && record(a)?.optString("chapter_id") == "ch-3" }
                checkArtwork(onlineInk)
                assertNull(record(b))
                screenshot("在线独立图源")
            } finally { manifest.delete() }
        }
    }

    @Test fun localCatalogKeepsReadableEditionWhenOtherFilesAreMissingAndCanRetry() {
        val saved = File(ctx.cacheDir, b.comicIdValue)
        check(files(b).renameTo(saved))
        try {
            fromShelf()
            at(list, hasText("本源独章 岸站") and hasClickAction()).performClick()
            waitFor(hasContentDescription("第 1 页")).assertIsDisplayed()
            ui.waitUntil(15_000) { record(a)?.optString("chapter_id") == "ch-2" }
            back()
            at(list, hasText(b.sourceKey, substring = true) and hasText("没有本地可读章节", substring = true))
            check(saved.renameTo(files(b)))
            at(list, hasText("重新读取来源") and hasClickAction()).performClick()
            expandCommon()
            secondChoice().performScrollTo().assertIsDisplayed()
            back()
            runBlocking {
                val editions = EditionApi(gateway, ep.port)
                val group = editions.group(ref(a))
                editions.change(ref(a), group.editions.single { it.current }, group.revision, EditionChange.Unlink)
            }
            at(hasTestTag("manga_detail_list"), hasTestTag("merged_catalog_entry")).performClick()
            at(list, hasText("尚未关联其他漫画版本。", substring = true))
            ui.onAllNodes(hasTestTag("merged_group_0")).assertCountEquals(0)
        } finally {
            if (saved.exists()) check(saved.renameTo(files(b)))
        }
    }

    @Test fun removingTheSelectedChapterDoesNotOpenItsFormerOrdinalOrWriteHistory() {
        fromShelf()
        expandCommon()
        val target = secondChoice()
        val old = record(b)?.toString()
        // Remove its actual pages and replace the old index with the third chapter.
        val replacement = File(files(b), "ch-3").apply { mkdirs() }
        File(files(b), "ch-1/0000.jpg").copyTo(File(replacement, "0000.jpg"))
        assertTrue(File(files(b), "ch-2").deleteRecursively())
        updateCatalog(b, listOf(1, 3))
        assertEquals("ch-3", currentIds(b)[1])
        target.performClick()
        waitFor(hasText("未打开章节")).assertIsDisplayed()
        assertEquals(old, record(b)?.toString())
        ui.onNodeWithContentDescription("第 1 页").assertDoesNotExist()
        screenshot("原章节已移除")
        waitFor(hasText("刷新目录")).performClick()
        expandCommon()
        at(list, hasText(b.sourceKey, substring = true) and hasText("来源目录第 1 项", substring = true))
        ui.onAllNodes(hasText(b.sourceKey, substring = true) and hasText("来源目录第 2 项", substring = true)).assertCountEquals(0)
    }
}
