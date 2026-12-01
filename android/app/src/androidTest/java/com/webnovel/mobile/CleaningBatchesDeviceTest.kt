package com.webnovel.mobile

import android.os.Process
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import java.io.File
import java.security.MessageDigest

/** Each phase starts in its own process on the dedicated emulator, sharing only the synthetic library. */
class CleaningBatchesDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun fixtureOnly() {
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".clean079qa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderClean079")
        }
    }
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val key = "batch-079"
    private val title = "灯船测量笔记"
    private val dir get() = File(ctx.filesDir, "runtime/books/$key")
    private val base = "/api/books/$key/reclean"
    private val url = listOf("https://fixture.invalid/soundings/one", "https://fixture.invalid/soundings/two")
    private fun cache(i: Int) = File(dir, TextPurifyUiTest.cacheKeyOf(url[i]) + ".cache")
    private fun saved(stage: String, i: Int) = File(ctx.cacheDir, "$stage-$i")
    private lateinit var engine: EngineGateway
    private lateinit var ep: EngineEndpoint
    @Before fun connect() {
        engine = EngineGateway(ctx)
        ep = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
    }
    @After fun disconnect() = engine.close()
    private fun fetch(path: String): JSONObject {
        val r = runBlocking { engine.httpText(ep.port, path) }
        assertTrue(r.body, r.ok)
        return JSONObject(r.body)
    }
    private fun history() = fetch("$base/batches").getJSONArray("items")
    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun tap(label: String) = node(hasText(label) and hasClickAction() and isEnabled()).performClick()
    private fun inList(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) {
            runCatching { ui.onNodeWithTag("clean_batch_list").performScrollToNode(m) }.isSuccess
        }
        return node(m)
    }
    private fun apply(replace: String, count: Int) {
        val rules = fetch("$base/rules")
        val body = JSONObject().put("revision", rules.get("revision")).put("version",1)
            .put("rules", JSONArray().put(JSONObject().put("kind","literal").put("find","旧称").put("replace",replace)))
        assertTrue(runBlocking { engine.httpPost(ep.port, "$base/rules", body.toString()) }.ok)
        ui.novelTool(hasTestTag("reclean_button")).performClick()
        node(hasTestTag("reclean_confirm") and isEnabled()).performClick()
        ui.waitUntil(25_000) { history().length() == count && cache(1).readText().contains(replace) }
    }
    private fun checks(stage: String) = url.indices.forEach { i -> assertArrayEquals(saved(stage,i).readBytes(), cache(i).readBytes()) }
    private fun snapshot(stage: String) = url.indices.forEach { i -> saved(stage,i).writeBytes(cache(i).readBytes()) }
    private fun hash(file: File) = MessageDigest.getInstance("SHA-256").digest(file.readBytes()).joinToString("") { "%02x".format(it) }

    @Test fun createTwoBatchesThroughCleaningPreview() {
        check(dir.mkdirs())
        val chapters = JSONArray()
        url.forEachIndexed { i, u ->
            val name = "第${i+1}章 · 水深"
            chapters.put(JSONObject().put("name",name).put("url",u))
            cache(i).writeText("$name\r\n\r\n旧称是灯塔旁的泊位🌊。\r\n潮汐绕过岩岸。\r\n另一处旧称也记在图上。\r\n")
        }
        File(dir,"_state.json").writeText(JSONObject().put("book", JSONObject().put("name",title)
            .put("author","合成航海员").put("book_url","https://fixture.invalid/soundings"))
            .put("chapters",chapters).put("completed",JSONArray(url)).put("failed",JSONObject())
            .put("updated_at","2026-01-01T00:00:00").toString())
        assertEquals(0, history().length())
        snapshot("original")
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        apply("甲称", 1); snapshot("middle")
        apply("乙称", 2); snapshot("new")
        val ids = history()
        assertTrue(ids.getJSONObject(0).getString("id") != ids.getJSONObject(1).getString("id"))
        File(ctx.cacheDir, "batches").writeText(ids.toString())
        File(ctx.cacheDir, "pid").writeText(Process.myPid().toString())
    }

    private fun openBatch(id: String) = inList(hasTestTag("clean_batch_$id")).performClick()
    private fun selectWhole() {
        inList(hasText("预览整批回退") and hasClickAction()).performClick()
        node(hasText("核对批次回退"))
    }
    private fun markTag(id: Int) = inList(hasTestTag("clean_batch_diff_$id"))

    @Test fun restartComparePartialRollbackAndRetry() {
        assertNotEquals(File(ctx.cacheDir,"pid").readText(), Process.myPid().toString())
        val ids = JSONArray(File(ctx.cacheDir,"batches").readText())
        val latest = ids.getJSONObject(0).getString("id")
        val older = ids.getJSONObject(1).getString("id")
        assertEquals(latest, history().getJSONObject(0).getString("id"))
        assertEquals(older, history().getJSONObject(1).getString("id"))
        checks("new")
        ui.openCachedNovel(title)
        ui.novelTool(hasTestTag("reclean_history")).performClick()
        openBatch(older)
        markTag(1).performClick()
        inList(hasText("旧称", substring = true))
        inList(hasText("甲称", substring = true))
        tap("返回本批次"); tap("返回历次清洗"); openBatch(latest)
        val items = fetch("$base/batches/$latest").getJSONArray("items")
        for (i in url.indices) {
            assertEquals(hash(saved("middle",i)),items.getJSONObject(i).getString("before_sha256"))
            assertEquals(hash(cache(i)),items.getJSONObject(i).getString("after_sha256"))
        }
        inList(hasTestTag("clean_batch_pick_2")).performClick()
        tap("预览所选 1 章")
        markTag(2).performClick()
        inList(hasText("乙称", substring = true))
        inList(hasText("下一处差异") and hasClickAction()).performClick()
        inList(hasText("另一处乙称", substring = true))
        ui.activityRule.scenario.recreate()
        inList(hasText("另一处乙称", substring = true))
        tap("返回回退预览")
        tap("返回本批次")
        checks("new")
        markTag(1).performClick()
        inList(hasText("甲称", substring = true))
        inList(hasText("乙称", substring = true))
        tap("返回本批次")
        selectWhole()
        val independent = "并发修订：请保留灯塔管理员的补记。\r\n"
        cache(1).writeText(independent)
        tap("确认回退 2 章")
        inList(hasText("本次回退 1 章，1 章仍需核对", substring = true))
        assertArrayEquals(saved("middle",0).readBytes(), cache(0).readBytes())
        assertEquals(independent, cache(1).readText())
        val partial = fetch("$base/batches/$latest").getJSONArray("items")
        assertEquals("already_before",partial.getJSONObject(0).getString("status"))
        assertEquals("conflict",partial.getJSONObject(1).getString("status"))
        assertTrue(partial.getJSONObject(1).getString("error").isNotEmpty())
        cache(1).writeBytes(saved("new",1).readBytes())
        inList(hasText("刷新核对") and hasClickAction()).performClick()
        node(hasTestTag("clean_batch_restore") and isEnabled()).performClick()
        tap("确认回退 1 章")
        ui.waitUntil(15_000) { cache(1).readBytes().contentEquals(saved("middle",1).readBytes()) }
        checks("middle")
        tap("返回历次清洗"); openBatch(older)
        selectWhole()
        val output = File(dir, "book.txt")
        check(output.delete() && output.mkdir())
        tap("确认回退 2 章")
        inList(hasText("本次回退 2 章", substring = true))
        checks("original")
        assertTrue(fetch("$base/batches/$older").getBoolean("export_pending"))
        File(ctx.cacheDir, "pid").writeText(Process.myPid().toString())
    }

    @Test fun rebuildPendingExportAfterRestart() {
        assertNotEquals(File(ctx.cacheDir, "pid").readText(), Process.myPid().toString())
        val older = JSONArray(File(ctx.cacheDir, "batches").readText()).getJSONObject(1).getString("id")
        checks("original")
        assertTrue(fetch("$base/batches/$older").getBoolean("export_pending"))
        ui.openCachedNovel(title)
        ui.novelTool(hasTestTag("reclean_history")).performClick()
        openBatch(older)
        inList(hasText("全文导出待重建", substring = true))
        val output = File(dir, "book.txt")
        check(output.isDirectory && output.delete())
        val modified = url.indices.map { cache(it).lastModified() }
        inList(hasText("核对并重建全文导出") and hasClickAction()).performClick()
        tap("确认重建全文导出")
        inList(hasText("全文导出已重建", substring = true))
        assertFalse(fetch("$base/batches/$older").getBoolean("export_pending"))
        assertEquals(modified, url.indices.map { cache(it).lastModified() })
        checks("original")
        val txt = runBlocking { engine.httpText(ep.port, "/api/books/$key/txt") }
        assertTrue(txt.body, txt.ok && "旧称" in txt.body && "乙称" !in txt.body)
        assertEquals(2, history().length())
        for (i in url.indices) assertTrue(txt.body.contains("第${i + 1}章 · 水深"))
        val originals = fetch("$base/recovery").getJSONArray("items")
        val archives = List(originals.length(), originals::getJSONObject)
        assertEquals(4, archives.size)
        for (i in url.indices) {
            assertTrue(archives.any { it.optBoolean("already_original") &&
                it.optString("label").contains("第${i+1}项") })
        }
    }
}
