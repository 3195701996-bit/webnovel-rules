package com.webnovel.mobile

import android.graphics.BitmapFactory
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.security.MessageDigest
import java.util.UUID

/** Offline counterpart to the live-source upgrade test. Only run through the dedicated AVD harness. */
@RunWith(AndroidJUnit4::class)
class OfflineEditionUpgradeTest {
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val runtime get() = OfflineStore.runtimeDir(ctx)
    private val runId get() = requireNotNull(InstrumentationRegistry.getArguments().getString("upgradeRunId"))
    private val evidence get() = File(ctx.filesDir, "offline-upgrade-$runId.json")
    private val comicId get() = UUID.nameUUIDFromBytes(runId.toByteArray()).toString()
    private val comic get() = SelfTestComic(comicId = comicId)
    private val novel get() = SelfTestBook(key = "upgrade_local_" + comicId)

    @Before fun dedicatedDevice() {
        assumeTrue(InstrumentationRegistry.getArguments().getString("upgradeHarness") == "1")
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        check(Regex("[0-9TZ-]+").matches(runId))
    }

    private suspend fun endpoint(gateway: EngineGateway): Int {
        val ready = gateway.connect()
        assertTrue("引擎应该启动", ready is EngineState.Ready)
        return requireNotNull(gateway.currentEndpoint()).port
    }

    private fun fixtureFiles(): List<File> {
        val book = File(runtime, "books/" + novel.bookKey)
        val manga = File(runtime, "manga/downloads/mangadex/" + comicId)
        return (book.walkTopDown() + manga.walkTopDown()).filter { it.isFile &&
            (it.name in listOf("_state.json", "_info.json") || it.extension in listOf("cache", "jpg")) }.toList()
    }

    private fun hashes(): JSONObject {
        val values = JSONObject()
        for (file in fixtureFiles()) {
            val hash = MessageDigest.getInstance("SHA-256").digest(file.readBytes())
            values.put(file.relativeTo(runtime).path, hash.joinToString("") { "%02x".format(it) })
        }
        return values
    }

    private suspend fun assertPaused(gateway: EngineGateway, port: Int) {
        val response = gateway.httpText(port,"/api/manga/download/status?source=mangadex&cid=$comicId")
        assertTrue(response.ok)
        val task = JSONObject(response.body)
        assertTrue(task.optString("status") in setOf("paused","stopped"))
        assertEquals("user_pause",task.getString("stop_kind"))
        assertEquals(SelfTestComic.CH3_ID, task.getJSONArray("chapters").getString(0))
    }

    private suspend fun queueAndPause(gateway: EngineGateway, port: Int) {
        // Keep the old engine's real worker queued while exercising its ordinary
        // start/pause endpoints, independently of whether an external source is up.
        val module = Python.getInstance().getModule("engine.manga.download_manager")
        val parallel = requireNotNull(module.get("MAX_PARALLEL")).toInt()
        module.put("MAX_PARALLEL",0)
        try {
            val start = JSONObject().put("title",SelfTestComic.TITLE)
                .put("chapters",JSONArray().put(SelfTestComic.CH3_ID))
            assertTrue(gateway.httpPost(port,"/api/manga/mangadex/$comicId/download",start.toString()).ok)
            assertTrue(gateway.httpPost(port,"/api/manga/download/pause?source=mangadex&cid=$comicId","{}").ok)
            assertPaused(gateway,port)
        } finally {
            module.put("MAX_PARALLEL",parallel)
        }
    }

    @Test fun phase1_setupState() = runBlocking {
        val gateway = EngineGateway(ctx)
        val port = endpoint(gateway)
        check(!novel.exists() && !comic.exists())
        novel.create()
        comic.create()
        assertTrue(gateway.httpPost(port, novel.progressUrl, JSONObject().put("idx",1).put("pct",63)
            .put("name", SelfTestBook.CHAPTER1_NAME).toString()).ok)
        val identity = JSONObject().put("source", "mangadex").put("comic_id",comicId).put("title",SelfTestComic.TITLE)
        assertTrue(gateway.httpPost(port,"/api/manga/favorites",identity.toString()).ok)
        for (index in listOf(0,2)) {
            val entry = JSONObject(identity.toString()).put("idx",index).put("chapter_id","ch-" + (index+1))
                .put("chapter_label", if (index == 0) SelfTestComic.CH1_NAME else SelfTestComic.CH3_NAME).put("pos","1")
            assertTrue(gateway.httpPost(port,"/api/manga/history",entry.toString()).ok)
        }
        queueAndPause(gateway,port)
        val before = hashes()
        check(before.keys().asSequence().count { it.endsWith(".jpg") } >= 2)
        evidence.writeText(before.toString())
        println("UPGRADE_EVIDENCE 阶段 1 完成：离线书库、三章漫画、跳读记录、小说进度与媒体摘要已建立")
    }

    @Test fun phase2_verifyAfterUpgrade() = runBlocking {
        val gateway = EngineGateway(ctx)
        val port = endpoint(gateway)
        val before = JSONObject(evidence.readText())
        val after = hashes()
        assertEquals(before.keys().asSequence().toSet(),after.keys().asSequence().toSet())
        for (name in before.keys()) assertEquals(name,before.getString(name),after.getString(name))
        fixtureFiles().filter { it.extension=="jpg" }.forEach { assertNotNull(BitmapFactory.decodeFile(it.path)) }
        val chapter = JSONObject(gateway.httpText(port, novel.chapter1Url).body)
        assertTrue(chapter.getBoolean("downloaded") && chapter.getString("content").contains(SelfTestBook.CHAPTER1_BODY_1))
        assertEquals(63,JSONObject(gateway.httpText(port,novel.progressUrl).body).getInt("pct"))
        assertTrue(comic.libraryEntryCount()==1)
        val manga = File(runtime,"manga")
        assertTrue(JSONObject(File(manga,"_favorites.json").readText()).has("mangadex:$comicId"))
        val read = JSONObject(File(manga,"_history.json").readText()).getJSONObject("mangadex:$comicId")
        val ids = read.getJSONArray("read_chapter_ids")
        assertEquals(setOf("ch-1","ch-3"), (0 until ids.length()).map { ids.getString(it) }.toSet())
        assertEquals("ch-3",read.getString("chapter_id"))
        assertTrue(gateway.httpText(port,comic.detailUrl).ok)
        val preview = gateway.httpText(port,"/api/transfer/preview?kind=manga&source=mangadex&key=$comicId")
        assertTrue(preview.ok)
        assertEquals(3,JSONObject(preview.body).getInt("chapters"))
        assertPaused(gateway,port)
        cleanup()
        println("UPGRADE_EVIDENCE 阶段 2 通过并清理完成：媒体、正文、续读、跳读、收藏和用户暂停的任务经同签名覆盖升级保留")
    }

    private fun cleanup() {
        if (Python.isStarted()) Python.getInstance().getModule("server.manga_api")
            .get("_manga_dl")?.callAttr("delete","mangadex:$comicId")
        novel.cleanupFixtureOnly()
        comic.cleanupFixtureOnly()
        if (evidence.exists()) check(evidence.delete())
    }

    @Test fun cleanupAfterFailure() {
        cleanup()
        println("UPGRADE_EVIDENCE 离线夹具已清理")
    }
}
