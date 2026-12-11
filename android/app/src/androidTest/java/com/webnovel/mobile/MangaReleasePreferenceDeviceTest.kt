package com.webnovel.mobile

import android.content.Context
import android.net.Uri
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
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.job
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

@RunWith(AndroidJUnit4::class)
class MangaReleasePreferenceDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val assets = InstrumentationRegistry.getInstrumentation().context.assets
    private val context get() = ui.activity.applicationContext
    private val record get() = File(context.filesDir, "atlas144-restart.json")
    private lateinit var book: String
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var loader: ImageLoader
    private lateinit var atlas: PyObject
    private val checkReturned = CompletableDeferred<Unit>()
    private val deliverCheck = CompletableDeferred<Unit>()
    private val oldCheckFinished = CompletableDeferred<Unit>()
    @Volatile private var holdCheck = false
    @Volatile private var holdDownload = false
    private val downloadReady = CompletableDeferred<Unit>()
    private val deliverDownload = CompletableDeferred<Unit>()
    private val checkedRevisions = CopyOnWriteArrayList<String>()
    private val submissions = CopyOnWriteArrayList<JSONObject>()
    private val downloadResponses = CopyOnWriteArrayList<HttpText>()
    private val observed = CopyOnWriteArrayList<String>()
    private val root get() = "/api/manga/mangadex/$book"
    private val pref get() = "$root/release-preference"
    private val fav = "/api/manga/favorites"
    private var reader by mutableStateOf("")
    private fun get(path: String) = runBlocking { gateway.httpText(ep.port, path).parsed() }
    private fun post(path: String, json: JSONObject = JSONObject()) = runBlocking { gateway.httpPost(ep.port, path, json.toString()).parsed() }
    private fun JSONArray.rows() = List(length(), ::getJSONObject)
    private fun id(key: String) = atlas.callAttr("release_id", key).toString()
    private fun evidence() = JSONObject(atlas.callAttr("evidence").toString())
    private fun start(reopen: Boolean, generation: Int = if (reopen) 2 else 0) {
        check(context.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        book = if (reopen) JSONObject(record.readText()).getString("book") else UUID.randomUUID().toString()
        context.getSharedPreferences("reader_prefs", Context.MODE_PRIVATE).edit()
            .putBoolean("manga_paged", true).putBoolean("manga_wide_spreads", false).commit()
        gateway = object : EngineGateway(context) {
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                if (path == "$root/download" && holdDownload) {
                    holdDownload = false
                    downloadReady.complete(Unit)
                    deliverDownload.await()
                }
                val result = super.httpPost(port, path, json, auth)
                if (path == "$root/download") {
                    submissions.add(JSONObject(requireNotNull(json)))
                    downloadResponses.add(result)
                }
                if (path == "$root/check-update?release_tracking=1" && result.ok) {
                    checkedRevisions.add(JSONObject(result.body).getString("release_revision"))
                    if (holdCheck) {
                        holdCheck = false
                        currentCoroutineContext().job.invokeOnCompletion { oldCheckFinished.complete(Unit) }
                        checkReturned.complete(Unit)
                        deliverCheck.await()
                    }
                }
                return result
            }
        }
        val ready = runBlocking { gateway.connect() }
        check(ready is EngineState.Ready) { ready.toString() }
        ep = ready.endpoint
        loader = engineImageLoader(context, ep)
        val py = Python.getInstance()
        val module = py.getModule("types").callAttr("ModuleType", "river_translations")
        val src = assets.open("manga_release/river_atlas.py").bufferedReader().use { it.readText() }
        py.getModule("builtins").callAttr("exec", src, module["__dict__"])
        val plates = JSONObject()
        for (name in listOf("handover", "soundings", "benchmark")) {
            val bytes = assets.open("favorite_auto_download/$name.png").use { it.readBytes() }
            plates.put(name, Base64.encodeToString(bytes, Base64.NO_WRAP))
        }
        atlas = module.callAttr("RiverAtlas", book, plates.toString(), generation)
        ui.setContent {
            MaterialTheme {
                val chapter = reader
                if (chapter.isEmpty()) MangaDetailScreen(gateway, ep, "mangadex", book, loader, {},
                    { _, _, _, _, release, _ -> reader = release }, {})
                else MangaReaderScreen(gateway, ep, "mangadex", book, 0, 1, loader, { reader = "" },
                    startChapterId = chapter, requireChapterId = true, onVisibleDecodedChapter = { observed.add(it) })
            }
        }
    }

    private fun await(label: String, test: () -> Boolean) {
        val until = SystemClock.elapsedRealtime() + 30_000
        while (!test()) {
            check(SystemClock.elapsedRealtime() < until) {
                "$label · ${evidence()}\n" + ui.onAllNodes(isRoot(), useUnmergedTree = true).printToString(5)
            }
            ui.mainClock.advanceTimeByFrame()
            ui.waitForIdle()
            SystemClock.sleep(75)
        }
    }

    private fun checkUpdates() {
        assertEquals(1, post("$fav/check-updates/mangadex/$book").getInt("started"))
        await("追更检查完成") { !get("$fav/check-updates/status").getBoolean("running") }
        assertEquals(1, get("$fav/check-updates/status").getInt("succeeded"))
    }

    private fun detailAction(matcher: SemanticsMatcher) {
        await("目录操作 $matcher") {
            runCatching {
                ui.onNodeWithTag("manga_detail_list").performScrollToNode(matcher)
                ui.onNode(matcher and hasAnyAncestor(hasTestTag("manga_detail_list"))).performClick()
            }.isSuccess
        }
    }

    private fun openSettings() {
        ui.openMangaDetailTools()
        detailAction(hasText("单书译本偏好"))
        await("读取本机译本目录") { ui.onAllNodesWithTag("release_language").fetchSemanticsNodes().isNotEmpty() }
    }

    private fun save() {
        ui.onNodeWithText("保存偏好").performClick()
        await("保存后返回详情") { ui.onAllNodesWithTag("release_language").fetchSemanticsNodes().isEmpty() }
    }

    private fun favorite() = get(fav).getJSONArray("favorites").rows().single { it.getString("comic_id") == book }
    private fun cursor() = get("$fav/notifications").getString("cursor")
    private fun verifyCheck(key: String, after: String) {
        checkUpdates()
        checkUpdates()
        val target = id(key)
        val job = "/api/manga/download/status?source=mangadex&cid=$book"
        await("选择的发布实际完成下载") { get(job).optString("status") == "done" }
        val ids = get(job).getJSONArray("chapters")
        assertEquals(listOf(target), List(ids.length(), ids::getString))
        val notes = get("$fav/notifications?after=${Uri.encode(after)}").getJSONArray("items").rows()
        assertEquals(listOf(target), notes.filter { it.getString("comic_id") == book }.map { it.getString("chapter_id") })
        val urls = get("$root/chapter/$target/urls?catalog=local&prefetch=0").getJSONArray("images").rows()
        assertEquals(2, urls.size)
        assertTrue(urls.all { it.getBoolean("local") })
    }

    private fun openEdition(key: String) {
        val target = id(key)
        if (ui.onAllNodes(hasTestTag("detail_pane_title") and hasText("更多操作")).fetchSemanticsNodes().isNotEmpty()) {
            ui.onNodeWithContentDescription("返回").performClick()
        }
        detailAction(hasTestTag("detail_chapter:$target"))
        await("实际显示发布 $key") { target in observed }
    }

    private fun controls() {
        if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) {
            ui.onNodeWithTag("manga_pager").performTouchInput { click(center) }
        }
    }

    private fun bookmarks() {
        controls()
        ui.onNodeWithText("目录").performClick()
        ui.onNodeWithText("页书签").performClick()
        await("书签列表可用") { ui.onAllNodesWithTag("manga_page_mark_list").fetchSemanticsNodes().isNotEmpty() }
    }

    private fun greenSecondPage() {
        await("备用译本第 2 页已解码") {
            if (!ui.onNodeWithContentDescription("第 2 页").isDisplayed()) return@await false
            val image = ui.onNodeWithTag("manga_pager").captureToImage().asAndroidBitmap()
            var count = 0
            for (y in 0 until image.height step 12) for (x in 0 until image.width step 12) {
                if (image.getPixel(x,y) and 0xffffff == 0x3a603c) count++
            }
            count > 25
        }
    }

    @Test fun saveStrictPreferenceAndBookmarkAnotherTranslation() {
        start(false)
        ui.openMangaDetailTools()
        val initialFeeds = evidence().getInt("feeds")
        openSettings()
        ui.onNodeWithText("本机目录还没有译本资料。").assertExists()
        assertEquals(initialFeeds, evidence().getInt("feeds"))
        atlas.callAttr("publish", 1)
        ui.onNodeWithText("刷新译本目录").performClick()
        await("主动刷新已完成") {
            evidence().getInt("feeds") > initialFeeds &&
                ui.onAllNodesWithText("本机目录还没有译本资料。").fetchSemanticsNodes().isEmpty()
        }
        ui.onNodeWithTag("release_language").performClick()
        ui.onNodeWithTag("release_language_zh").performClick()
        ui.onNodeWithTag("release_group").performClick()
        ui.onNodeWithTag("release_group_first").performClick()
        ui.onNodeWithTag("release_fallback").assertIsOff()
        save()
        val stored = get(pref).getJSONObject("preference")
        assertEquals("zh", stored.getString("language"))
        assertEquals("first", stored.getString("group_id"))
        assertFalse(stored.getBoolean("allow_fallback"))
        val other = get("/api/manga/mangadex/${UUID.randomUUID()}/release-preference")
        assertEquals("", other.getJSONObject("preference").getString("language"))

        post(fav, JSONObject().put("source","mangadex").put("comic_id",book).put("title","河口水文图志"))
        post("$fav/mangadex/$book/auto-download", JSONObject().put("enabled", true))
        checkUpdates()
        val before = cursor()
        atlas.callAttr("publish", 2)
        verifyCheck("a2", before)
        assertEquals(2, favorite().getInt("unread_count"))
        ui.onNodeWithContentDescription("返回").performClick()
        val en = hasTestTag("detail_chapter:${id("e1")}")
        ui.onNodeWithTag("manga_detail_list").performScrollToNode(en)
        ui.onNode(en).assert(hasText("未知译组", substring = true))
        openEdition("b1")
        ui.onNodeWithTag("manga_pager").performTouchInput { click(Offset(width * .85f, centerY)) }
        greenSecondPage()
        bookmarks()
        ui.onNodeWithText("收藏第 2 页").performClick()
        await("备用译本书签按发布 ID 写入") {
            get("$root/bookmarks").getJSONArray("items").rows().any { it.getString("chapter_id") == id("b1") && it.getInt("page") == 2 }
        }
        record.writeText(JSONObject().put("book",book).put("pid",Process.myPid()).toString())
    }

    @Test fun reopenAllowFallbackAndReturnToBookmarkedRelease() {
        start(true)
        assertNotEquals(JSONObject(record.readText()).getInt("pid"), Process.myPid())
        openSettings()
        ui.onNodeWithTag("release_language").assert(hasText("简体中文", substring = true))
        ui.onNodeWithTag("release_group").assert(hasText("河口译组", substring = true))
        ui.onNodeWithTag("release_fallback").assertIsOff().performClick()
        save()
        assertTrue(get(pref).getJSONObject("preference").getBoolean("allow_fallback"))
        val after = cursor()
        atlas.callAttr("publish", 3)
        verifyCheck("b4", after)
        openEdition("a1")
        bookmarks()
        ui.onNodeWithText("从这里阅读").performClick()
        await("从首选版返回书签指向的备用版") { observed.lastOrNull() == id("b1") }
        greenSecondPage()
        // The full catalog still includes the English and alternate releases between these slots.
        for (key in listOf("a2", "b3")) {
            controls()
            ui.openMangaReaderTools()
            val button = ui.onNodeWithTag("manga_next_unread")
            await("下一条未读可用") { runCatching { button.performScrollTo().assertIsEnabled() }.isSuccess }
            button.performClick()
            await("下一条未读按译本偏好打开 $key") { observed.lastOrNull() == id(key) }
        }
    }

    @Test fun preferenceChangeInvalidatesVisibleAndInFlightDownloadPreviews() {
        start(reopen = false, generation = 1)
        val list = ui.onNodeWithTag("manga_detail_list")
        fun choose(group: String) {
            openSettings()
            if (get(pref).getJSONObject("preference").getString("language").isBlank()) {
                ui.onNodeWithTag("release_language").performClick()
                ui.onNodeWithTag("release_language_zh").performClick()
            }
            ui.onNodeWithTag("release_group").performClick()
            ui.onNodeWithTag("release_group_$group").performClick()
            save()
        }
        fun preview(name: String, count: Int) {
            detailAction(hasTestTag("check_update"))
            detailAction(hasTestTag("update_preview"))
            list.performScrollToNode(hasTestTag("update_preview_items"))
            ui.onNodeWithTag("update_preview_items").assert(hasText(name, substring = true))
            val other = if (name == "河口译组") "船厂译组" else "河口译组"
            ui.onNodeWithTag("update_preview_items").assert(!hasText(other, substring = true))
            ui.onNodeWithText("下载缺失章节（$count）").assertIsEnabled()
        }
        fun noPreview(sent: Int = 0) {
            list.performScrollToNode(hasTestTag("check_update"))
            ui.onNodeWithTag("update_preview").assertDoesNotExist()
            ui.onNodeWithText("下载缺失章节（", substring = true).assertDoesNotExist()
            assertEquals(sent, submissions.size)
        }

        ui.openMangaDetailTools()
        detailAction(hasTestTag("check_update"))
        await("未设置偏好的书也有有效的初始修订号") { checkedRevisions.isNotEmpty() }
        assertEquals("", checkedRevisions.single())
        choose("first")
        atlas.callAttr("publish", 2)
        preview("河口译组", 2)
        choose("second")
        noPreview()

        holdCheck = true
        detailAction(hasTestTag("check_update"))
        await("上一版检查已返回，暂缓交给界面") { checkReturned.isCompleted }
        choose("first")
        deliverCheck.complete(Unit)
        await("旧检查的界面协程已结束") { oldCheckFinished.isCompleted }
        noPreview()

        preview("河口译组", 2)
        val changed = JSONObject().put("language", "zh").put("group_id", "second").put("allow_fallback", false)
        runBlocking { gateway.httpPut(ep.port, pref, changed.toString()).parsed() }
        detailAction(hasText("下载缺失章节（2）"))
        await("确认时发现外部修改并收起旧清单") {
            ui.onAllNodesWithTag("update_preview").fetchSemanticsNodes().isEmpty()
        }
        noPreview()
        val status = "/api/manga/download/status?source=mangadex&cid=$book"
        assertEquals("idle", get(status).getString("status"))

        preview("船厂译组", 3)
        val oldRevision = checkedRevisions.last()
        holdDownload = true
        detailAction(hasText("下载缺失章节（3）"))
        await("确认前核对已通过，下载请求尚未送到服务") { downloadReady.isCompleted }
        // Another client changes the group and then changes it back to the same value.
        runBlocking {
            gateway.httpPut(ep.port, pref, changed.put("group_id", "first").toString()).parsed()
            gateway.httpPut(ep.port, pref, changed.put("group_id", "second").toString()).parsed()
        }
        val newRevision = get("$pref?revision_only=1").getString("revision")
        assertNotEquals(oldRevision, newRevision)
        deliverDownload.complete(Unit)
        await("服务拒绝了已过期的确认请求") { downloadResponses.isNotEmpty() }
        assertEquals(oldRevision, submissions.single().getString("release_revision"))
        assertEquals(409, downloadResponses.single().code)
        assertEquals("stale_release_preference", JSONObject(downloadResponses.single().body).getString("code"))
        await("界面收起过期预览并提示重查") {
            runCatching { list.performScrollToNode(hasText("译本偏好已变化，请重新检查更新")) }.isSuccess
        }
        noPreview(sent = 1)
        assertEquals("idle", get(status).getString("status"))
        assertEquals(0, evidence().getJSONArray("images").length())

        preview("船厂译组", 3)
        assertEquals(newRevision, checkedRevisions.last())
        detailAction(hasText("下载缺失章节（3）"))
        await("重查后的三个备用发布下载完成") { get(status).optString("status") == "done" }
        val expected = listOf("b1", "b2", "b3").map(::id).toSet()
        fun ids(rows: JSONArray) = List(rows.length(), rows::getString).toSet()
        assertEquals(2, submissions.size)
        assertTrue(downloadResponses.last().ok)
        assertEquals(newRevision, submissions.last().getString("release_revision"))
        assertEquals(expected, ids(submissions.last().getJSONArray("chapters")))
        assertEquals(expected, ids(get(status).getJSONArray("chapters")))
        for (chapter in expected) {
            val pages = get("$root/chapter/$chapter/urls?catalog=local&prefetch=0").getJSONArray("images").rows()
            assertEquals(2, pages.size)
            assertTrue(pages.all { it.getBoolean("local") })
        }
        // Each preferred release is now on disk. Other groups still have missing pages.
        await("工具面板已刷新并提供本书的下载管理入口") {
            runCatching { list.performScrollToNode(hasTestTag("manage_downloaded")) }.isSuccess
        }
        detailAction(hasTestTag("check_update"))
        await("已下载所选译本，其他发布不再提示补取") {
            runCatching { list.performScrollToNode(hasText("已是最新")) }.isSuccess
        }
        ui.onNodeWithTag("update_preview").assertDoesNotExist()
        assertEquals(2, submissions.size)
    }

    @After fun close() {
        deliverCheck.complete(Unit)
        deliverDownload.complete(Unit)
        ui.activityRule.scenario.close()
        if (::atlas.isInitialized) atlas.callAttr("close")
        if (::loader.isInitialized) releaseEngineImageLoader(loader)
        if (::gateway.isInitialized) gateway.close()
    }
}
