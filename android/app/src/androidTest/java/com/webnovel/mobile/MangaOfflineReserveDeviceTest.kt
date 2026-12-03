package com.webnovel.mobile

import android.content.Context
import android.net.ConnectivityManager
import android.os.Process
import android.os.SystemClock
import android.util.Base64
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import coil.ImageLoader
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.UUID
import java.util.concurrent.CopyOnWriteArrayList

/** Run the two restart phases through android/tools/verify_manga_offline_reserve.sh. */
@RunWith(AndroidJUnit4::class)
class MangaOfflineReserveDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val context get() = ui.activity.applicationContext
    private val assets = InstrumentationRegistry.getInstrumentation().context.assets
    private val checkpoint get() = File(context.filesDir, "reserve140-checkpoint.json")
    private lateinit var book: String
    private val base get() = "/api/manga/baozi/$book"
    private val policy get() = "$base/offline-reserve"
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var loader: ImageLoader
    private lateinit var fixture: PyObject
    private val advances = CopyOnWriteArrayList<Pair<JSONObject, HttpText>>()
    private val decoded = CopyOnWriteArrayList<String>()
    private data class View(val chapter: Int = 0, val local: Boolean = false, val privateMode: Boolean = false)
    private var view by mutableStateOf(View())
    private fun id(n: Int) = (n * 97).toString()
    private fun readAsset(path: String) = assets.open(path).use { it.readBytes() }
    private fun plate(name: String) = readAsset("favorite_auto_download/$name.png")
    private fun get(path: String) = runBlocking { gateway.httpText(ep.port, path).parsed() }
    private fun post(path: String, data: JSONObject = JSONObject()) =
        runBlocking { gateway.httpPost(ep.port, path, data.toString()).parsed() }
    private fun JSONObject.ids(field: String) = getJSONArray(field).let { a -> List(a.length(), a::getString) }
    private fun evidence() = JSONObject(fixture.callAttr("evidence").toString())
    private fun firstPage(n: Int) = File(fixture.callAttr("first_page_path", id(n)).toString())

    private fun start(reopen: Boolean, hold: Boolean = false) {
        check(context.packageName.endsWith(".inboxqa"))
        check(Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderReserve140")
        book = if (reopen) JSONObject(checkpoint.readText()).getString("book") else "survey-" + UUID.randomUUID()
        context.getSharedPreferences("reader_prefs", Context.MODE_PRIVATE).edit()
            .putBoolean("manga_paged", true).putBoolean("manga_wide_spreads", false).commit()
        gateway = object : EngineGateway(context) {
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                val result = super.httpPost(port, path, json, auth)
                if (path == "$policy/advance") advances.add(JSONObject(requireNotNull(json)) to result)
                return result
            }
        }
        val engine = runBlocking { gateway.connect() }
        check(engine is EngineState.Ready) { engine.toString() }
        ep = engine.endpoint
        loader = engineImageLoader(context, ep)
        val py = Python.getInstance()
        val module = py.getModule("types").callAttr("ModuleType", "reserve_estuary")
        for (path in listOf("favorite_auto_download/estuary_fixture.py", "offline_reserve/estuary_reserve.py")) {
            py.getModule("builtins").callAttr("exec", readAsset(path).toString(Charsets.UTF_8), module["__dict__"])
        }
        val pages = JSONObject()
        listOf("soundings", "benchmark", "handover").forEach { pages.put(it, Base64.encodeToString(plate(it), Base64.NO_WRAP)) }
        fixture = module.callAttr("ReserveEstuary", book, pages.toString(), context.getSystemService(ConnectivityManager::class.java), hold)
    }

    private fun await(label: String, seconds: Int = 30, condition: () -> Boolean) {
        val deadline = SystemClock.elapsedRealtime() + seconds * 1000L
        while (!condition()) {
            check(SystemClock.elapsedRealtime() < deadline) {
                "$label · ${get(policy)} · ${evidence()} · ${advances.map { it.second.code }}\n" +
                    ui.onAllNodes(isRoot(), useUnmergedTree = true).printToString(8)
            }
            ui.mainClock.advanceTimeByFrame()
            ui.waitForIdle()
            SystemClock.sleep(80)
        }
    }

    private fun mount(initial: View = View()) {
        view = initial
        ui.setContent {
            val route = view
            MaterialTheme {
                key(route) {
                    CompositionLocalProvider(LocalPrivateReading provides route.privateMode) {
                        if (route.chapter == 0) {
                            MangaDetailScreen(gateway, ep, "baozi", book, loader, {},
                                { _, _, _, _, chapter, _ -> view = View(chapter.toInt() / 97) }, {})
                        } else {
                            MangaReaderScreen(gateway, ep, "baozi", book, route.chapter - 1, 1, loader, {},
                                startChapterId = id(route.chapter), requireChapterId = true, localCatalog = route.local,
                                onVisibleDecodedChapter = { decoded.add(it) })
                        }
                    }
                }
            }
        }
    }

    private fun visit(route: View) {
        ui.runOnIdle { decoded.clear(); view = route }
        await("第 ${route.chapter} 话可见") { id(route.chapter) in decoded }
    }

    private fun controls() {
        if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) {
            ui.onNodeWithTag("manga_pager").performTouchInput { click(center) }
        }
        ui.onNodeWithTag("reader_progress_label").assertExists()
    }

    private fun turnToLast() {
        // The last plate's dark green ink only occurs on the actual third image.
        for (page in 1..2) {
            ui.onNodeWithTag("manga_pager").performTouchInput { click(Offset(width * .85f, centerY)) }
            await("显示第 ${page + 1} 页") { ui.onNodeWithContentDescription("第 ${page + 1} 页").isDisplayed() }
        }
        await("末页已解码并显示绿色签认图版") {
            val bmp = ui.onNodeWithTag("manga_pager").captureToImage().asAndroidBitmap()
            var green = 0
            for (y in 0 until bmp.height step 8) for (x in 0 until bmp.width step 8) {
                if ((bmp.getPixel(x, y) and 0xffffff) == 0x3a603c) green++
            }
            green > 30
        }
    }

    private fun openEnabledReaderDialog() {
        controls()
        ui.onNodeWithTag("manga_reserve_entry").performScrollTo().performClick()
        await("备读设置开关出现") { ui.onAllNodesWithTag("manga_reserve_switch", useUnmergedTree = true).fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag("manga_reserve_switch", useUnmergedTree = true).assertIsOff().performClick()
        await("启用设置落盘") { get(policy).getBoolean("enabled") }
        ui.onNodeWithText("保存位置 · 这台手机").assertExists()
    }

    private fun openChapter20() {
        await("从完整目录打开第 20 话") {
            runCatching {
                ui.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("detail_chapter:${id(20)}"))
                ui.onNodeWithTag("detail_chapter:${id(20)}").performClick()
            }.isSuccess
        }
    }

    private fun prepareChapter20() {
        val catalog = requireNotNull(EngineData.mangaDetail(get(base).toString()))
        assertEquals((1..24).map(::id), catalog.readingChapters.map { it.id })
        post("$base/download", JSONObject().put("chapters", JSONArray().put(id(20))).put("title", catalog.title))
        await("第 20 话完成正式下载") { get("/api/manga/download/status?source=baozi&cid=$book").optString("status") == "done" }
        fixture.callAttr("join_worker")
        val pages = get("$base/chapter/${id(20)}/urls?prefetch=0").getJSONArray("images")
        assertEquals(3, pages.length())
        assertTrue((0 until pages.length()).all { pages.getJSONObject(it).getBoolean("local") })
    }

    @Test fun startOnlineAndInterruptChapter22() {
        start(reopen = false, hold = true)
        check(!NetState.header(context).startsWith("offline"))
        prepareChapter20()
        mount()
        ui.openMangaDetailTools()
        ui.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("manga_reserve_entry"))
        ui.onNodeWithTag("manga_reserve_entry").performClick()
        await("备读设置开关出现") { ui.onAllNodesWithTag("manga_reserve_switch", useUnmergedTree = true).fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag("manga_reserve_switch", useUnmergedTree = true).assertIsOff()
        ui.onNodeWithText("完成").performClick()
        ui.waitUntil(10000) { ui.onAllNodesWithTag("manga_reserve_switch").fetchSemanticsNodes().isEmpty() }
        ui.onNodeWithContentDescription("返回").performClick()
        openChapter20()
        await("完整缓存的第 20 话显示") { id(20) in decoded }
        assertTrue(advances.isEmpty())
        openEnabledReaderDialog()
        ui.onNodeWithText("完成").performClick()
        await("第 21 话完整、第 22 话仅写入首页") {
            get(policy).ids("complete") == listOf(id(21)) && firstPage(22).isFile
        }
        val requested = listOf(id(21), id(22))
        assertEquals(requested, get(policy).ids("requested"))
        assertTrue(advances.any { (body, result) -> body.getString("chapter_id") == id(20) &&
            body.ids("next_ids") == requested && result.parsed().getString("state") == "queued" })
        Shell.run("cmd connectivity airplane-mode enable")
        Shell.run("svc wifi disable")
        await("设备无线连接中断") { NetState.header(context) == "offline_confirmed" }
        await("第 22 话后续页遇到真实断网") { evidence().ids("offline_attempts").any { "/${id(22)}/" in it } }
        fixture.callAttr("join_worker")
        val first = firstPage(22)
        assertArrayEquals(plate("soundings"), first.readBytes())
        assertEquals(listOf("${id(22)}/soundings"), evidence().ids("transfers").filter { it.startsWith("${id(22)}/") })
        checkpoint.writeText(JSONObject().put("pid", Process.myPid()).put("book", book).put("mtime", first.lastModified()).toString())
    }

    @Test fun reopenReadOfflineAndFillOnlyMissingPages() {
        start(reopen = true)
        val saved = JSONObject(checkpoint.readText())
        assertNotEquals(saved.getInt("pid"), Process.myPid())
        assertEquals("offline_confirmed", NetState.header(context))
        assertEquals(listOf(id(21)), get(policy).ids("complete"))
        mount(View(21, local = true))
        await("本地入口离线显示第 21 话") { id(21) in decoded }
        turnToLast()
        visit(View(21, privateMode = true))
        controls()
        ui.onNodeWithTag("manga_reserve_entry").assertDoesNotExist()
        assertTrue(advances.isEmpty())
        assertEquals(listOf(id(21), id(22)), get(policy).ids("requested"))
        visit(View(21))
        val next = listOf(id(22), id(23))
        await("完整目录第 21 话离线记录后两话") {
            advances.any { (body, response) -> body.ids("next_ids") == next && response.parsed().getString("state") == "offline" }
        }
        turnToLast()
        assertTrue(evidence().ids("transfers").isEmpty())
        Shell.run("cmd connectivity airplane-mode disable")
        Shell.run("svc wifi enable")
        await("留在本页恢复联网并备好第 22、23 话", 60) {
            val state = get(policy)
            state.getString("state") == "ready" && state.ids("complete") == next
        }
        fixture.callAttr("join_worker")
        val expected = listOf("${id(22)}/benchmark", "${id(22)}/handover",
            "${id(23)}/soundings", "${id(23)}/benchmark", "${id(23)}/handover")
        assertEquals(expected.sorted(), evidence().ids("transfers").sorted())
        assertEquals(saved.getLong("mtime"), firstPage(22).lastModified())
        assertArrayEquals(plate("soundings"), firstPage(22).readBytes())
        for (n in 22..23) {
            visit(View(n, local = true))
            turnToLast()
        }
        assertEquals(next, get(policy).ids("requested"))
        assertTrue(advances.all { it.first.getString("chapter_id") == id(21) })
    }

    @Test fun changedCatalogRefusesOldSelectionAndReopensUpdatedDetail() {
        start(reopen = false)
        prepareChapter20()
        mount(View(20))
        await("阅读器显示旧目录第 20 话") { id(20) in decoded }
        openEnabledReaderDialog()
        fixture.callAttr("publish", 1)
        val check = "/api/manga/favorites/check-updates"
        assertEquals(1, post("$check/baozi/$book").getInt("started"))
        await("追更检查持久化移除第 21 话的新目录") { !get("$check/status").getBoolean("running") }
        assertFalse(requireNotNull(EngineData.mangaDetail(get(base).toString())).readingChapters.any { it.id == id(21) })
        ui.onNodeWithText("完成").performClick()
        await("实际目录冲突") { advances.any { it.second.code == 409 } }
        assertTrue(get(policy).ids("requested").isEmpty())
        controls()
        ui.onNodeWithTag("manga_reserve_entry").performScrollTo().performClick()
        ui.onNodeWithText("目录已变化，请重新打开完整目录。").assertExists()
        ui.onNodeWithText("完成").performClick()
        ui.runOnIdle { view = View() }
        openChapter20()
        await("重新进入后按新目录备好第 22、23 话") { get(policy).ids("complete") == listOf(id(22), id(23)) }
        fixture.callAttr("join_worker")
    }

    private fun interruptionRun(): String {
        val run = InstrumentationRegistry.getArguments().getString("reserve_interrupt_run")
        org.junit.Assume.assumeTrue("由备读设备验收脚本启动", !run.isNullOrBlank())
        return requireNotNull(run)
    }

    @Test fun terminateWithMiddlePageInFlight() {
        val run = interruptionRun()
        start(reopen = false)
        fixture.callAttr("hold_middle")
        prepareChapter20()
        mount(View(20))
        await("第 20 话显示") { id(20) in decoded }
        openEnabledReaderDialog()
        ui.onNodeWithText("完成").performClick()
        val first = firstPage(22)
        val last = File(first.parentFile, "0002.png")
        val middle = File(first.parentFile, "0001.png")
        await("仅第 22 话中页在途") { first.isFile && last.isFile && !middle.exists() &&
            get(policy).ids("complete") == listOf(id(21)) }
        Shell.run("cmd connectivity airplane-mode enable")
        Shell.run("svc wifi disable")
        await("已断网、下载线程仍在处理第 22 话") {
            NetState.header(context) == "offline_confirmed" &&
                get("/api/manga/download/status?source=baozi&cid=$book").optString("status") == "running"
        }
        assertArrayEquals(plate("soundings"), first.readBytes())
        assertArrayEquals(plate("handover"), last.readBytes())
        checkpoint.writeText(JSONObject().put("book", book).put("pid", Process.myPid()).put("run", run)
            .put("first", first.lastModified()).put("last", last.lastModified()).toString())
        Process.killProcess(Process.myPid())
    }

    @Test fun recoverSingleMissingPageAndCloseSwitch() {
        val run = interruptionRun()
        start(reopen = true)
        val saved = JSONObject(checkpoint.readText())
        assertEquals(run, saved.getString("run"))
        assertNotEquals(saved.getInt("pid"), Process.myPid())
        assertEquals("offline_confirmed", NetState.header(context))
        assertEquals(listOf(id(21)), get(policy).ids("complete"))
        mount(View(21, local = true))
        await("新进程离线读第 21 话") { id(21) in decoded }
        turnToLast()
        visit(View(20))
        await("更新后的进程等待网络") { advances.any { it.second.parsed().getString("state") == "offline" } }
        Shell.run("cmd connectivity airplane-mode disable")
        Shell.run("svc wifi enable")
        await("仅补齐第 22 话中页", 60) { get(policy).ids("complete") == listOf(id(21), id(22)) }
        fixture.callAttr("join_worker")
        val first = firstPage(22)
        val last = File(first.parentFile, "0002.png")
        assertEquals(listOf("${id(22)}/benchmark"), evidence().ids("transfers"))
        assertEquals(saved.getLong("first"), first.lastModified())
        assertEquals(saved.getLong("last"), last.lastModified())
        assertArrayEquals(plate("soundings"), first.readBytes())
        assertArrayEquals(plate("benchmark"), File(first.parentFile, "0001.png").readBytes())
        assertArrayEquals(plate("handover"), last.readBytes())

        controls()
        ui.onNodeWithTag("manga_reserve_entry").performScrollTo().performClick()
        val toggle = ui.onNodeWithTag("manga_reserve_switch", useUnmergedTree = true)
        await("读回已启用的开关") { runCatching { toggle.assertIsOn() }.isSuccess }
        toggle.performClick()
        await("关闭后状态已落盘") { get(policy).getString("state") == "disabled" }
        toggle.assertIsOff()
        ui.onNodeWithText("完成").performClick()
        val sent = advances.size
        visit(View(21))
        turnToLast()
        assertEquals(sent, advances.size)
        assertTrue(get(policy).ids("requested").isEmpty())
        assertEquals(listOf("${id(22)}/benchmark"), evidence().ids("transfers"))
        assertFalse(firstPage(23).exists())
        checkpoint.writeText(saved.put("closed_pid", Process.myPid()).toString())
    }

    @Test fun closedSwitchSurvivesRestartWithReadablePages() {
        val run = interruptionRun()
        start(reopen = true)
        val saved = JSONObject(checkpoint.readText())
        assertEquals(run, saved.getString("run"))
        assertNotEquals(saved.getInt("closed_pid"), Process.myPid())
        assertFalse(get(policy).getBoolean("enabled"))
        Shell.run("cmd connectivity airplane-mode enable")
        Shell.run("svc wifi disable")
        await("离线复读") { NetState.header(context) == "offline_confirmed" }
        mount(View(22))
        await("关闭开关后再次启动仍能读第 22 话") { id(22) in decoded }
        turnToLast()
        assertTrue(advances.isEmpty())
        assertTrue(evidence().ids("transfers").isEmpty())
        assertFalse(firstPage(23).exists())
    }

    private fun prepareBudgetSample() {
        start(reopen = false)
        prepareChapter20()
        post("$base/download", JSONObject().put("chapters", JSONArray().put(id(21))))
        await("第 21 话种子下载完成") {
            get("/api/manga/download/status?source=baozi&cid=$book").optString("status") == "done"
        }
        fixture.callAttr("join_worker")
        val middle = File(firstPage(21).parentFile, "0001.png")
        assertTrue(middle.renameTo(File(context.cacheDir, "$book-original-middle.png")))
        fixture.callAttr("budget_origin")
    }

    @Test fun ordinaryWindowByteComparison() {
        prepareBudgetSample()
        val before = evidence().ids("transfers").size
        post(policy, JSONObject().put("enabled", true))
        post("$policy/advance", JSONObject().put("chapter_id", id(20)).put("next_ids", JSONArray().put(id(21)).put(id(22))))
        await("普通后两话完整") { get(policy).ids("complete") == listOf(id(21), id(22)) }
        fixture.callAttr("join_worker")
        val transfers = evidence().ids("transfers").drop(before)
        assertEquals(listOf("${id(21)}/benchmark", "${id(22)}/soundings", "${id(22)}/benchmark", "${id(22)}/handover").sorted(), transfers.sorted())
        assertEquals(25040, transfers.sumOf { plate(it.substringAfter('/')).size })
    }

    @Test fun reserveWithByteLimitAndReadAllCompleteOffline() {
        prepareBudgetSample()
        val before = evidence().ids("transfers").size
        val originals = listOf(20, 21).flatMap { n ->
            firstPage(n).parentFile!!.listFiles()!!.filter { it.extension == "png" }
        }.associateWith { it.lastModified() to it.readBytes() }
        val total = listOf("soundings","benchmark","handover").sumOf { plate(it).size }
        val middle = plate("benchmark").size
        val path = "$policy/budget?first=20&last=22"
        mount()
        ui.openMangaDetailTools()
        ui.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("manga_reserve_entry"))
        ui.onNodeWithTag("manga_reserve_entry").performClick()
        await("目录预算入口") { ui.onAllNodesWithText("按字节预算备读").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithText("按字节预算备读").performScrollTo().performClick()
        fun edit(key: String, value: String) = ui.onNodeWithTag("budget_$key").performScrollTo().performTextReplacement(value)
        fun checkAndStart(cap: Int, floor: Long, target: String) {
            edit("cap", cap.toString()); edit("floor", floor.toString())
            ui.onNodeWithText("按此预算开始").assertIsNotEnabled()
            ui.onNodeWithText("核对范围与空间").performScrollTo().performClick()
            await("预览已核对") { runCatching { ui.onNodeWithText("按此预算开始").assertIsEnabled() }.isSuccess }
            ui.onNodeWithText("按此预算开始").performClick()
            await("预算结果 $target", 45) {
                runCatching { ui.onNodeWithTag("budget_report").assert(hasText(target, substring=true))
                    ui.onNodeWithText("按此预算开始").assertIsEnabled() }.isSuccess
            }
            fixture.callAttr("join_worker")
        }
        await("载入预算") { ui.onAllNodesWithTag("budget_report").fetchSemanticsNodes().isNotEmpty() }
        edit("first","20"); edit("last","22")
        assertEquals(2 * total - middle, get(path).getInt("occupied_bytes"))
        assertEquals(middle, get(path).getInt("known_missing_bytes"))
        assertEquals(1, get(path).getInt("unknown_chapters"))
        checkAndStart(3*total+1, 9007199254740991L, "已达磁盘保留量")
        assertEquals(before, evidence().ids("transfers").size)
        checkAndStart(2*total+777, 0, "已达所选范围的字节预算")
        val partial = get(path)
        assertEquals(partial.toString(), middle+777, partial.getInt("transferred_bytes"))
        assertEquals(listOf(id(20), id(21)), partial.ids("complete"))
        assertFalse(firstPage(22).exists())
        checkAndStart(3*total+1, 0, "连续可读 3 话")
        assertEquals(total, get(path).getInt("transferred_bytes"))
        assertEquals(3*total, get(path).getInt("occupied_bytes"))
        assertEquals(listOf("${id(21)}/benchmark", "${id(22)}/soundings", "${id(22)}/soundings",
            "${id(22)}/benchmark", "${id(22)}/handover"), evidence().ids("transfers").drop(before))
        originals.forEach { (file, old) -> assertEquals(old.first,file.lastModified()); assertArrayEquals(old.second,file.readBytes()) }
        val offline = evidence().ids("transfers")
        Shell.run("cmd connectivity airplane-mode enable")
        Shell.run("svc wifi disable")
        try {
            await("断网确认") { NetState.header(context) == "offline_confirmed" }
            for (n in 20..22) {
                visit(View(n, local = true))
                await("本地实际显示第 ${n} 话") { id(n) in decoded }
                turnToLast()
            }
            assertEquals(offline, evidence().ids("transfers"))
        } finally {
            Shell.run("cmd connectivity airplane-mode disable")
            Shell.run("svc wifi enable")
        }
    }

    @After fun close() {
        ui.activityRule.scenario.close()
        if (::fixture.isInitialized) fixture.callAttr("close")
        if (::loader.isInitialized) releaseEngineImageLoader(loader)
        if (::gateway.isInitialized) gateway.close()
    }
}
