package com.webnovel.mobile

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.lifecycle.Lifecycle
import coil.ImageLoader
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID

class ReadingStatsDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val book = SelfTestBook("stats-" + UUID.randomUUID(), "观测站实读时长")
    private val comic = SelfTestComic()
    private lateinit var app: Context
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var loader: ImageLoader
    private val outbox get() = ReadingIntervals.get(app)
    private var screen by mutableStateOf("idle")

    @Before fun start() {
        app = ui.activity.applicationContext
        check(app.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        book.create()
        comic.create()
        gateway = EngineGateway(app)
        ep = connect()
        loader = engineImageLoader(app, ep)
        ui.setContent {
            MaterialTheme {
                val back = { screen = "idle" }
                when (screen) {
                    "shelf" -> AppShell(gateway, EngineState.Ready(ep), "", {})
                    "offline-novel" -> OfflineNovelReaderScreen(book.bookKey, 1, back)
                    "offline-manga" -> OfflineMangaReaderScreen(comic.sourceKey, comic.comicIdValue, loader, onBack = back)
                    "novel" -> NovelReaderScreen(gateway, ep, book.bookKey, 1, 0, back)
                    "manga" -> MangaReaderScreen(gateway, ep, comic.sourceKey, comic.comicIdValue, 0, 1, loader, back,
                        localCatalog = true)
                    else -> Text("阅读器已关闭")
                }
            }
        }
    }

    @After fun close() {
        if (!::gateway.isInitialized) return
        Shell.run("input keyevent KEYCODE_WAKEUP")
        Shell.run("wm dismiss-keyguard")
        ui.activityRule.scenario.close()
        gateway.close()
        releaseEngineImageLoader(loader)
        book.cleanupFixtureOnly()
        comic.cleanupFixtureOnly()
    }

    private fun connect(): EngineEndpoint {
        val ready = runBlocking { gateway.connect() }
        assertTrue(ready.toString().substringBefore("endpoint"), ready is EngineState.Ready)
        return (ready as EngineState.Ready).endpoint
    }

    private fun page(name: String) {
        ui.runOnIdle { screen = name }
        ui.waitForIdle()
    }

    private fun waitFor(m: SemanticsMatcher) = ui.waitUntil(30_000) {
        ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty()
    }

    private fun query(zone: String = "Asia/Shanghai"): ReadingSummary = runBlocking {
        readingSummary(gateway, ep.port, StatsPeriod.Year, zone, null)
    }

    private data class Span(val id: String, val kind: String, val start: Long, val end: Long)
    private fun spans(): List<Span> {
        runBlocking { outbox.count() } // disk barrier after composition disposal or lifecycle callbacks
        return SQLiteDatabase.openDatabase(app.getDatabasePath("reading-intervals.db").path, null,
            SQLiteDatabase.OPEN_READONLY).use { db ->
            db.rawQuery("SELECT id,kind,start_ms,end_ms FROM spans ORDER BY start_ms", null).use { rows ->
                buildList { while (rows.moveToNext()) add(Span(rows.getString(0), rows.getString(1), rows.getLong(2), rows.getLong(3))) }
            }
        }
    }

    private fun drain() = runBlocking { outbox.flush(gateway, ep.port) }
    private fun stableWhileHidden() {
        SystemClock.sleep(450)
        val before = spans()
        SystemClock.sleep(5_500)
        assertEquals(before, spans())
    }

    @Test fun diskReadersPersistAcrossEngineStopScreenOffAndBackgroundThenReplayExactlyOnce() {
        drain()
        val before = query().total
        assertTrue(runBlocking { gateway.stopEngine() })
        page("offline-novel")
        waitFor(hasText(SelfTestBook.CHAPTER1_BODY_1))
        ui.waitUntil(12_000) { spans().any { it.kind == "novel" } }
        ui.activityRule.scenario.moveToState(Lifecycle.State.CREATED)
        stableWhileHidden()
        ui.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
        waitFor(hasText(SelfTestBook.CHAPTER1_BODY_1))
        SystemClock.sleep(900)
        page("offline-manga")
        waitFor(hasTestTag("offline_manga_pages"))
        ui.waitUntil(12_000) { spans().any { it.kind == "manga" } }
        Shell.run("input keyevent KEYCODE_SLEEP")
        val power = app.getSystemService(PowerManager::class.java)
        assertFalse(power.isInteractive)
        // Screen-off and Activity pause are distinct OS callbacks during the lock animation.
        val deadline = SystemClock.elapsedRealtime() + 5_000
        while (ui.activityRule.scenario.state.isAtLeast(Lifecycle.State.STARTED) &&
            SystemClock.elapsedRealtime() < deadline) SystemClock.sleep(30)
        assertFalse(ui.activityRule.scenario.state.isAtLeast(Lifecycle.State.STARTED))
        stableWhileHidden()
        Shell.run("input keyevent KEYCODE_WAKEUP")
        Shell.run("wm dismiss-keyguard")
        waitFor(hasTestTag("offline_manga_pages"))
        SystemClock.sleep(900)
        page("idle")
        val rows = spans()
        assertTrue(rows.count { it.kind == "novel" } >= 2 && rows.count { it.kind == "manga" } >= 2)
        assertTrue(rows.all { it.end - it.start in 1..12_000 })
        val expected = rows.sumOf { it.end - it.start }
        ep = connect()
        // Open the normal shelf so its production handoff drains the existing SQLite rows.
        page("shelf")
        ui.waitUntil(30_000) { spans().isEmpty() }
        assertEquals(before + expected, query().total)
        // Simulate a successful server commit followed by a lost response on the original client.
        val replay = org.json.JSONArray()
        rows.forEach { replay.put(JSONObject().put("id", it.id).put("kind", it.kind)
            .put("start_ms", it.start).put("end_ms", it.end)) }
        val reply = runBlocking { gateway.httpPost(ep.port, "/api/reading-stats/intervals",
            JSONObject().put("intervals", replay).toString()) }
        assertTrue(reply.ok)
        assertEquals(before + expected, query().total)
        assertEquals(before + expected, query("America/New_York").total)
        Log.i("ReadingStatsQA", "disk novel/manga ${rows.size} spans, ${expected}ms; background and screen off stable, replay delta=0; Shanghai/New_York OK")
    }

    @Test fun engineReadersCalendarNavigationAndHistoricalProgressHasNoDuration() {
        drain()
        val baseline = query().total
        // The fixture contains actual downloaded books and manga history when the shelf first opens.
        page("shelf")
        waitFor(hasTestTag("open_reading_stats"))
        ui.onNodeWithTag("open_reading_stats").performClick()
        waitFor(hasTestTag("stats_total"))
        assertEquals(baseline, query().total)
        ui.onNodeWithTag("stats_Month").performClick()
        waitFor(hasText("阅读日历"))
        val today = query(java.util.TimeZone.getDefault().id).today
        ui.onNodeWithContentDescription("$today，阅读 ", substring = true).performScrollTo().performClick()
        waitFor(hasText(today))
        ui.onNodeWithTag("stats_Year").performClick()
        waitFor(hasTestTag("stats_total"))
        ui.onNodeWithText(today.take(7) + " · ", substring = true).performScrollTo().performClick()
        waitFor(hasText("阅读日历"))
        ui.onNodeWithText("返回书架").performScrollTo().performClick()
        waitFor(hasTestTag("open_reading_stats"))
        page("novel")
        waitFor(hasText(SelfTestBook.CHAPTER1_BODY_2))
        ui.waitUntil(15_000) { spans().any { it.kind == "novel" } }
        page("manga")
        ui.waitUntil(25_000) { spans().any { it.kind == "manga" } }
        page("idle")
        val rows = spans()
        drain()
        assertEquals(baseline + rows.sumOf { it.end - it.start }, query().total)
    }

    @Test fun loadingAndCorruptMangaPagesNeverStartAClock() {
        drain()
        // The shelf has indexed real images before they become unreadable on disk.
        val catalog = OfflineStore.mangaFileCatalog(OfflineStore.runtimeDir(app), comic.sourceKey, comic.comicIdValue)
        assertTrue(catalog.chapters.first().second.size == 2)
        val chapter = File(app.filesDir, "runtime/manga/downloads/${comic.sourceKey}/${comic.comicIdValue}/ch-1")
        chapter.listFiles().orEmpty().filter { it.extension == "jpg" }.also { assertTrue(it.isNotEmpty()) }
            .forEach { it.writeText("intentionally undecodable") }
        val decoding = CompletableDeferred<Unit>()
        val release = CompletableDeferred<Unit>()
        releaseEngineImageLoader(loader)
        loader = ImageLoader.Builder(app).components {
            add(coil.intercept.Interceptor { chain ->
                decoding.complete(Unit)
                release.await()
                chain.proceed(chain.request)
            })
        }.build()
        try {
            page("offline-manga")
            ui.waitUntil(15_000) { decoding.isCompleted }
            stableWhileHidden()
            assertTrue(spans().isEmpty())
        } finally {
            release.complete(Unit)
        }
        ui.waitUntil(15_000) { ui.onAllNodesWithText("图片读取失败", useUnmergedTree = true).fetchSemanticsNodes().isNotEmpty() }
        stableWhileHidden()
        page("idle")
        assertTrue(spans().isEmpty())
    }
}
