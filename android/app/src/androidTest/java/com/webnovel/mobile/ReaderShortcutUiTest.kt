package com.webnovel.mobile

import android.content.Context
import android.content.Intent
import android.content.pm.ShortcutManager
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.util.Log
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.SdkSuppress
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.UUID
import kotlin.math.abs

/**
 * Parent verification on an isolated API 25+ AVD:
 * 1. Install matching app and androidTest APKs. Run this class and OfflineReaderShortcutUiTest.
 * 2. Open the app normally once. Long-press its launcher icon and tap each published action.
 * 3. Read another chapter and leave the reader normally. Force-stop the QA package (keep its
 *    data), then long-press 最近阅读 again. Check the observed body/page against the saved position.
 * The in-process cold case below destroys the Activity; step 3 also kills the engine process.
 */
@RunWith(AndroidJUnit4::class)
@SdkSuppress(minSdkVersion = 25)
@OptIn(ExperimentalTestApi::class)
class ReaderShortcutUiTest {
    @get:Rule val ui = createEmptyComposeRule()
    private val ctx: Context get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val run = UUID.randomUUID().toString()
    private val title = "港池断面测绘-$run"
    private val heading = "东岸复测"
    private val first = "survey_${run}_edition1"
    private val revised = "survey_${run}_edition2"
    private val source = "wukong_friends" // A retired transport with a strict local media contract.
    private val root get() = OfflineStore.runtimeDir(ctx)
    private val comicDir get() = File(root, "manga/downloads/$source/$run")
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var recent: Intent
    private lateinit var search: Intent
    private var prefs: ReaderPrefs? = null
    private var madeComic = false
    private val madeBooks = mutableListOf<String>()

    @Before fun start() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1") { "仅在隔离模拟器上运行" }
        val manager = requireNotNull(ctx.getSystemService(ShortcutManager::class.java))
        ActivityScenario.launch(MainActivity::class.java).use {
            ui.waitUntil(60_000) {
                manager.dynamicShortcuts.map { s -> s.id }.containsAll(listOf("recent_reading", "novel_search"))
            }
            fun published(id: String, label: String): Intent {
                val entry = manager.dynamicShortcuts.single { s -> s.id == id }
                assertTrue(entry.isEnabled)
                assertEquals(label, entry.shortLabel.toString())
                val intent = requireNotNull(entry.intent)
                assertEquals(ctx.packageName, intent.component?.packageName)
                assertEquals(MainActivity::class.java.name, intent.component?.className)
                return intent
            }
            recent = published("recent_reading", "最近阅读")
            search = published("novel_search", "搜小说")
            gateway = EngineGateway(ctx)
            ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        }
    }

    @After fun cleanup() {
        prefs?.let { ReaderPrefs.save(ctx, it) }
        if (::gateway.isInitialized) gateway.close()
        madeBooks.forEach { key -> SelfTestBook(key).cleanupFixtureOnly() }
        if (madeComic) {
            MangaReadCache.invalidate(source, run)
            SelfTestComic(source, run).cleanupFixtureOnly()
        }
    }

    private fun assertSingleHost(expected: MainActivity) {
        ui.runOnUiThread {
            val monitor = ActivityLifecycleMonitorRegistry.getInstance()
            val hosts = Stage.values().filter { it != Stage.DESTROYED }
                .flatMap { monitor.getActivitiesInStage(it) }.filterIsInstance<MainActivity>()
            assertEquals("暖启动后的存活 MainActivity", 1, hosts.size)
            assertSame("快捷方式应复用最初打开的实例", expected, hosts.single())
            assertEquals(Stage.RESUMED, monitor.getLifecycleStageOf(expected))
        }
    }

    private fun post(path: String, body: JSONObject) {
        val reply = runBlocking { gateway.httpPost(ep.port, path, body.toString()) }
        assertTrue("POST $path: ${reply.code} ${reply.body}", reply.ok && JSONObject(reply.body).getBoolean("ok"))
    }

    private fun address(key: String, section: String) = "local://survey/$key/$section"
    private fun observation(key: String, section: String) = "${key.takeLast(8)} · $section · 基准点高程已复核。"
    private fun book(key: String, vararg sections: String) {
        val dir = File(root, "books/$key")
        if (key !in madeBooks) {
            check(!dir.exists() && dir.mkdirs())
            madeBooks.add(key)
        }
        val rows = JSONArray()
        for (section in sections) {
            val url = address(key, section)
            rows.put(JSONObject().put("name", heading).put("url", url))
            File(dir, OfflineStore.cacheKeyOf(url) + ".cache").writeText("$heading\n\n${observation(key, section)}\n")
        }
        File(dir, "_state.json").writeText(JSONObject().put("book", JSONObject().put("name", title))
            .put("chapters", rows).toString())
    }

    private fun saveBook(key: String, section: String) {
        post(bookPath(key, "/progress"), JSONObject().put("idx", 1).put("pct", 0)
            .put("name", heading).put("chapter_url", address(key, section)))
    }

    private fun waitFor(matcher: SemanticsMatcher) {
        ui.waitUntil(60_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }

    private fun body(key: String, section: String) {
        val expected = hasText(observation(key, section)) and hasAnyAncestor(hasTestTag("novel_chapter_body"))
        waitFor(expected)
        ui.onNode(expected).assertIsDisplayed()
    }

    @Test fun coldRecentUsesReorderedChapterAndEditionThenWarmLaunchReadsNewProgress() {
        book(first, "baseline")
        saveBook(first, "baseline")
        book(revised, "target", "outfall")
        saveBook(revised, "target")
        // Both editions and all chapters have identical display names. The old ordinal now opens the inlet.
        book(revised, "inlet", "target", "outfall")

        ActivityScenario.launch<MainActivity>(Intent(recent)).use { active ->
            body(revised, "target")
            val next = hasText("下一章") and hasClickAction()
            ui.onAllNodes(next).onFirst().performClick()
            body(revised, "outfall")
            ui.onNodeWithContentDescription("返回").performClick()
            waitFor(hasTestTag("nav_download"))
            val record = requireNotNull(OfflineStore.readJson(File(root, "book_progress.json"))?.optJSONObject(revised))
            assertEquals(address(revised, "outfall"), record.getString("chapter_url"))

            lateinit var initial: MainActivity
            active.onActivity { initial = it }
            ctx.startActivity(Intent(search))
            waitFor(hasTestTag("novel_search_field"))
            assertSingleHost(initial)
            ctx.startActivity(Intent(recent))
            body(revised, "outfall")
            ui.onNodeWithContentDescription("返回").performClick()
            waitFor(hasTestTag("nav_download"))
            // A consumed launch intent must not reopen the reader on configuration/process state restoration.
            active.recreate()
            waitFor(hasTestTag("nav_download"))
            ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
        }
    }

    @Test fun movedNewestNovelKeepsItsCursorInsteadOfOpeningReadableOlderEdition() {
        book(first, "baseline")
        saveBook(first, "baseline")
        book(revised, "target")
        saveBook(revised, "target")
        val requests = mutableListOf<String>()
        fun resolve() = runBlocking {
            requests.clear()
            resolveRecentShortcut(root) { path ->
                requests.add(path)
                check(path == bookPath(revised, "/progress")) { "不属于最新小说的请求 $path" }
                gateway.httpText(ep.port, path)
            }
        }

        val dest = (resolve() as ShortcutResult.Open).dest as Dest.Novel
        assertEquals(revised, dest.key)
        assertEquals(address(revised, "target"), dest.url)
        assertEquals(listOf(bookPath(revised, "/progress")), requests)

        val removed = File(root, "books/$revised")
        val moved = File(ctx.cacheDir, "moved-$revised")
        check(!moved.exists() && removed.renameTo(moved))
        try {
            assertTrue(File(root, "books/$first/_state.json").isFile)
            assertTrue(requireNotNull(OfflineStore.readJson(File(root, "book_progress.json"))).has(revised))
            assertEquals(ShortcutResult.Unavailable("最近阅读的作品已移除或暂时无法打开。"), resolve())
            assertTrue("本地已确认作品不在目录中", requests.isEmpty())
            ActivityScenario.launch<MainActivity>(Intent(recent)).use {
                waitFor(hasText("最近阅读的作品已移除或暂时无法打开。"))
                ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
                ui.onNodeWithText("返回书架").performClick()
                waitFor(hasTestTag("nav_download"))
            }
        } finally {
            moved.deleteRecursively()
        }
    }

    @Test fun warmRecentUsesLocalPlateIdentityAndOriginalPageThenDeletedWorkReturnsToShelf() {
        prefs = ReaderPrefs.load(ctx)
        ReaderPrefs.save(ctx, requireNotNull(prefs).copy(horizontalPaging = true, wideSpreads = false))
        book(first, "baseline")
        saveBook(first, "baseline")
        check(!comicDir.exists() && comicDir.mkdirs())
        madeComic = true
        val target = "edition-2-section-b"
        val rows = JSONArray()
        val expected = Color.rgb(27, 122, 113)
        for (id in listOf("edition-1-section-a", target)) {
            val dir = File(comicDir, id)
            check(dir.mkdir())
            for (i in 0..1) {
                val color = if (id == target && i == 1) expected else Color.rgb(176, 70 + i * 9, 39)
                drawShortcutSurveyPlate(File(dir, "000$i.jpg"), color, "Harbor transect $id / P${i + 1}")
            }
            rows.put(JSONObject().put("id", id).put("name", heading).put("download_page_count", 2))
        }
        File(comicDir, "_info.json").writeText(JSONObject().put("source", source).put("comic_id", run)
            .put("title", title).put("chapters", rows).toString())
        post("/api/manga/history", JSONObject().put("source", source).put("comic_id", run)
            .put("idx", 0).put("chapter_id", target).put("chapter_label", heading)
            .put("pos", "$heading P2").put("title", title))

        ActivityScenario.launch<MainActivity>(Intent(search)).use { active ->
            lateinit var initial: MainActivity
            active.onActivity { initial = it }
            waitFor(hasTestTag("novel_search_field"))
            ctx.startActivity(Intent(recent))
            val pager = hasTestTag("manga_pager")
            waitFor(pager)
            assertSingleHost(initial)
            ui.waitUntil(30_000) {
                val image = ui.onNode(pager).captureToImage().toPixelMap()
                val rgb = image[image.width / 2, image.height / 2].toArgb()
                listOf(0, 8, 16).all { abs(((rgb ushr it) and 255) - ((expected ushr it) and 255)) <= 5 }
            }
            assertNotNull("阅读器应使用本地目录", MangaReadCache.getDetail(source, run, true))
            assertNull("本地命中不需要完整目录", MangaReadCache.getDetail(source, run, false))
            ctx.startActivity(Intent(search))
            waitFor(hasTestTag("novel_search_field"))
            assertSingleHost(initial)
            check(comicDir.deleteRecursively())
            // Keep the persisted history AND the warm reader cache. Neither proves the work still exists.
            ctx.startActivity(Intent(recent))
            waitFor(hasText("最近阅读的作品已移除或暂时无法打开。"))
            ui.onNode(pager).assertDoesNotExist()
            ui.onNodeWithText("返回书架").performClick()
            waitFor(hasTestTag("nav_download"))
            assertSingleHost(initial)
            // Record completion before closing. use keeps any assertion failure primary
            // even if closing the scenario also throws.
            Log.i("ReaderShortcutQA", "P2 图像与本地目录匹配，删除后返回书架，同一 MainActivity 已恢复前台")
        }
    }
}

internal fun drawShortcutSurveyPlate(file: File, color: Int, name: String) {
    val image = Bitmap.createBitmap(240, 360, Bitmap.Config.ARGB_8888)
    try {
        val canvas = Canvas(image)
        canvas.drawColor(color)
        val pen = Paint(Paint.ANTI_ALIAS_FLAG).apply { this.color = Color.WHITE; textSize = 15f }
        canvas.drawText(name, 12f, 22f, pen)
        for (line in 1..7) canvas.drawLine(12f, 32f + line * 9, 218f, 34f + line * 7, pen)
        file.outputStream().use { check(image.compress(Bitmap.CompressFormat.JPEG, 94, it)) }
    } finally { image.recycle() }
}
