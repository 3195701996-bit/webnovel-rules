package com.webnovel.mobile

import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.Assume.assumeTrue

/** Opt-in measurement on an emulator or a separately installed QA package. */
class MangaInboxScaleTest {
    @Test fun measureShelfAndReadGaps() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName == "com.webnovel.mobile.inboxqa" ||
            Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val activity = androidx.test.core.app.ActivityScenario.launch(MainActivity::class.java)
        activity.onActivity { it.window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
        val runLog = java.io.File(ctx.cacheDir, "inbox-scale-result.txt")
        runLog.writeText("Started\n")
        val gateway = EngineGateway(ctx)
        val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        MangaFavoriteStartupCheck.claim(ep.instanceId)
        val builtins = Python.getInstance().getModule("builtins")
        val ns = builtins.callAttr("dict")
        fun exec(code: String) { builtins.callAttr("exec", code.trimIndent(), ns) }
        exec("""
            import tempfile, json
            from pathlib import Path
            from server import manga_api as api, state, manga_inbox
            tmp = tempfile.TemporaryDirectory()
            root = Path(tmp.name)
            old = []
            def relocate(module, name, suffix):
                old.append((module, name, getattr(module, name)))
                setattr(module, name, str(root / suffix))
            relocate(api, "MANGA_FAV_FILE", "favorites.json")
            relocate(api, "MANGA_HISTORY_FILE", "history.json")
            for module in (api, state):
                relocate(module, "MANGA_DOWNLOADS_DIR", "downloads")
                relocate(module, "MANGA_CACHE_DIR", "cache")
            relocate(state, "MANGA_STATE_DIR", "state")
            fav, hist = {}, {}
            chapters = [dict(id=str(i), name='第%d话'%i, group='') for i in range(1,101)]
            def populate(n):
                for i in range(len(fav), n):
                    cid = 'bench%d'%i
                    key = 'mangadex:'+cid
                    token = str(i)
                    fav[key] = dict(title='连载%d'%i, inbox_subscription=token)
                    hist[key] = dict(read_chapter_ids=[str(j) for j in range(1,96) if j != 14])
                    snap = manga_inbox.snapshot_path(api.MANGA_FAV_FILE,'mangadex',cid,token)
                    snap.parent.mkdir(exist_ok=True,parents=True)
                    snap.write_text(json.dumps(dict(subscription=token, chapters=chapters, added={'100':['new',15]})))
                    if i < 59:
                        work = Path(api.MANGA_DOWNLOADS_DIR)/'mangadex'/cid
                        unit = work/'14'
                        unit.mkdir(parents=True)
                        (work/'_info.json').write_text(json.dumps(dict(chapters=[
                            dict(id='14',name='第14话',download_page_count=3)])))
                        for page in (0,2):
                            (unit/('%04d.jpg'%page)).write_bytes(bytes([255,216,255])+b'p'*1400)
                Path(api.MANGA_FAV_FILE).write_text(json.dumps(fav))
                Path(api.MANGA_HISTORY_FILE).write_text(json.dumps(hist))
        """)
        try {
            for (books in listOf(59, 1000)) {
                exec("populate($books)")
                runLog.appendText("Prepared $books books\n")
                val durations = ArrayList<Double>()
                repeat(21) {
                    val start = System.nanoTime()
                    val response = runBlocking { gateway.httpText(ep.port, "/api/manga/inbox?kind=gap") }
                    val data = JSONObject(response.body)
                    durations.add((System.nanoTime() - start) / 1e6)
                    if (it == 0) runLog.appendText("First request ${durations.last()} ms\n")
                    assertEquals(200, response.code)
                    assertEquals(books, data.getInt("total"))
                    assertEquals(books, data.getJSONObject("counts").getInt("main"))
                    assertEquals(59, data.getJSONObject("counts").getInt("repair"))
                    assertEquals(30, data.getJSONArray("items").length())
                    assertEquals("14", data.getJSONArray("items").getJSONObject(0).getString("chapter_id"))
                }
                val warm = durations.drop(1).sorted()
                val metrics = "books=$books firstMs=${durations.first()} " +
                    "medianMs=${(warm[9] + warm[10]) / 2} p95Ms=${warm[18]}"
                runLog.appendText(metrics + "\n")
                InstrumentationRegistry.getInstrumentation().sendStatus(2, android.os.Bundle().apply {
                    putString("stream", "\n$metrics\n")
                })
            }
        } finally {
            exec("for module, name, value in reversed(old): setattr(module, name, value)")
            exec("tmp.cleanup()")
            MangaFavoriteStartupCheck.release(ep.instanceId)
            activity.close()
        }
    }
}
