package com.webnovel.mobile

import android.graphics.Bitmap
import androidx.compose.ui.graphics.toPixelMap
import android.content.ContextWrapper
import androidx.activity.compose.setContent
import androidx.compose.material3.Button
import androidx.compose.material3.Text
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import androidx.test.ext.junit.runners.AndroidJUnit4
import coil.ImageLoader
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.security.MessageDigest
import java.util.UUID

@RunWith(AndroidJUnit4::class)
class OfflineMangaNextUnreadUiTest {
    @get:Rule val rule = createEmptyComposeRule()
    private lateinit var host: MainActivity
    private lateinit var files: File
    private lateinit var history: File
    private lateinit var loader: ImageLoader
    private val savedHistory = """{
        "copymanga:series":{"idx":99,"read_chapter_ids":["e1"]},
        "copymanga_web:series":{"pos":"Volume 2 P8"},
        "other:series":{"read_chapter_ids":["e2"]},
        "copymanga:other":{"read_chapters":[{"id":"e3"}]}
    }"""

    @Before fun createFiles() {
        val pkg = InstrumentationRegistry.getInstrumentation().targetContext.packageName
        require(pkg == "com.webnovel.mobile.inboxqa" ||
            Shell.run("getprop ro.kernel.qemu").trim() == "1") { "真机仅运行于独立测试包" }
        Shell.run("am start -W -n $pkg/com.webnovel.mobile.MainActivity")
        rule.waitUntil(10_000) {
            rule.runOnUiThread {
                val resumed = ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
                resumed.filterIsInstance<MainActivity>().firstOrNull()?.also { host = it } != null
            }
        }
        files = File(host.cacheDir, "offline-unread-${UUID.randomUUID()}")
        val manga = File(files, "runtime/manga")
        val dir = File(manga, "downloads/copymanga/series").apply { mkdirs() }
        val rows = listOf("e3" to "第3话", "v2" to "第二卷", "e1" to "第1话",
            "v1" to "第一卷", "e2" to "第2话", "e4" to "第4话")
        val chapters = JSONArray()
        for ((index, row) in rows.withIndex()) {
            val (id, name) = row
            chapters.put(JSONObject().put("id", id).put("name", name))
            val filename = if (id == "e2") "0.jpg" else "0000.jpg"
            if (id != "e4") File(dir, id).apply { mkdirs() }.resolve(filename)
                .writeBytes(SelfTestComic.makeJpeg(index))
        }
        File(dir, "_info.json").writeText(JSONObject().put("chapters", chapters).toString())
        history = File(manga, "_history.json")
        loader = ImageLoader.Builder(host).build()
    }

    @After fun cleanup() {
        if (::host.isInitialized) rule.runOnUiThread { host.finishAndRemoveTask() }
        if (::loader.isInitialized) loader.shutdown()
        if (::files.isInitialized) files.deleteRecursively()
    }

    private fun openReader(initialTitle: String = "第一卷 · 1/5", chapterId: String? = null, page: Int = 1, privateMode: Boolean = false) {
        rule.runOnUiThread {
            val activity = host
            val isolated = object : ContextWrapper(activity) {
                override fun getFilesDir(): File = files
            }
            activity.setContent {
                var open by remember { mutableStateOf(true) }
                val holder = rememberSaveableStateHolder()
                CompositionLocalProvider(LocalContext provides isolated, LocalPrivateReading provides privateMode) {
                    if (open) holder.SaveableStateProvider("offline-series") {
                        OfflineMangaReaderScreen("copymanga", "series", loader, chapterId, page) { open = false }
                    } else Button(onClick = { open = true }) { Text("重新打开") }
                }
            }
        }
        at(initialTitle)
    }

    private fun at(label: String) {
        rule.waitUntil(10_000) {
            rule.onAllNodesWithText(label).fetchSemanticsNodes().isNotEmpty() ||
                rule.onAllNodesWithTag("offline_manga_pages").fetchSemanticsNodes().isNotEmpty()
        }
        if (rule.onAllNodesWithText(label).fetchSemanticsNodes().isEmpty() &&
            rule.onAllNodesWithTag("offline_manga_pages").fetchSemanticsNodes().isNotEmpty()) {
            rule.tapReaderCenterAndShowControls()
        }
        try {
            rule.waitUntil(10_000) { rule.onAllNodesWithText(label).fetchSemanticsNodes().isNotEmpty() }
        } catch (timeout: ComposeTimeoutException) {
            throw AssertionError("未显示「$label」\n${rule.onRoot().printToString()}", timeout)
        }
        rule.onNodeWithText(label).assertIsDisplayed()
    }

    private fun SemanticsNodeInteraction.tap() =
        assertIsDisplayed().assertIsEnabled().performTouchInput { click(center) }

    private fun unread(): SemanticsNodeInteraction {
        rule.openMangaReaderTools()
        return rule.onNodeWithTag("offline_manga_next_unread").performScrollTo()
    }

    private fun chapterButton(label: String): SemanticsNodeInteraction {
        val panel = hasTestTag("manga_reader_tools_panel")
        return if (rule.onAllNodes(panel).fetchSemanticsNodes().isNotEmpty())
            rule.onNode(hasText(label) and hasAnyAncestor(panel))
        else rule.onNodeWithText(label)
    }

    private fun nextUnread() {
        rule.openMangaReaderTools()
        val enabled = hasTestTag("offline_manga_next_unread") and isEnabled()
        try {
            rule.waitUntil(10_000) { rule.onAllNodes(enabled).fetchSemanticsNodes().isNotEmpty() }
        } catch (timeout: ComposeTimeoutException) {
            val roots = rule.onAllNodes(isRoot())
            val tree = roots.fetchSemanticsNodes().indices.joinToString("\n") { roots[it].printToString() }
            throw AssertionError("未读导航未就绪\n$tree", timeout)
        }
        rule.onNode(enabled).performScrollTo().tap()
    }

    private fun sha256(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).toList()

    private fun snapshot() = files.walkTopDown().filter { it.isFile && it.parentFile?.name != "_offline_reads" }.associate {
        it.relativeTo(files).path to sha256(it.readBytes())
    }

    private fun assertReadingFiles(original: Map<String, List<Byte>>, chapterId: String, label: String,
                                   navigatedAt: Long) {
        val path = "runtime/recent_widget_position.json"
        val file = File(files, path)
        rule.waitUntil("等待小组件游标切到 $label", 10_000) {
            file.isFile && JSONObject(file.readText()).let { cursor ->
                cursor.getJSONObject("record").optString("chapter_id") == chapterId &&
                    cursor.getDouble("ts") >= navigatedAt / 1000.0
            }
        }
        val bytes = file.readBytes()
        val cursor = JSONObject(bytes.decodeToString())
        val record = cursor.getJSONObject("record")
        assertEquals(setOf("key", "record", "manga", "ts"), cursor.keys().asSequence().toSet())
        assertEquals("copymanga:series", cursor.getString("key"))
        assertEquals(true, cursor.get("manga"))
        assertTrue(cursor.getDouble("ts") in (navigatedAt / 1000.0)..(System.currentTimeMillis() / 1000.0))
        assertEquals(setOf("chapter_id", "chapter_label", "pos"), record.keys().asSequence().toSet())
        assertEquals(chapterId, record.getString("chapter_id"))
        assertEquals(label, record.getString("chapter_label"))
        assertEquals("$label P1", record.getString("pos"))
        val expected = original + (path to sha256(bytes))
        val actual = snapshot()
        assertEquals("离线目录中的文件", expected.keys, actual.keys)
        for ((name, digest) in expected) assertEquals("文件内容 $name", digest, actual.getValue(name))
    }

    @Test fun switchingBetweenSameNamedEditionsDisplaysTheirOwnPixels() {
        val root = File(files, "runtime/manga/downloads")
        File(root, "copymanga/series").deleteRecursively()
        fun edition(alias: String, id: String, group: String, color: Int) {
            val book = File(root, "$alias/series")
            val dir = File(book, id).apply { mkdirs() }
            val row = JSONObject().put("id", id).put("name", "第41话").put("group", group)
            File(book, "_info.json").writeText(JSONObject().put("chapters", JSONArray().put(row)).toString())
            val bitmap = Bitmap.createBitmap(128, 128, Bitmap.Config.ARGB_8888)
            bitmap.eraseColor(color)
            File(dir, "0000.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
            bitmap.recycle()
        }
        edition("copymanga", "a", "初版", android.graphics.Color.RED)
        edition("copymanga_web", "b", "修订版", android.graphics.Color.BLUE)
        fun checkColor(red: Boolean) {
            rule.waitUntil(10_000) {
                val pixels = rule.onNodeWithContentDescription("0000.png").captureToImage().toPixelMap()
                val color = pixels[pixels.width / 2, pixels.height / 2]
                if (red) color.red > 0.9f && color.blue < 0.1f else color.blue > 0.9f && color.red < 0.1f
            }
        }
        openReader("第41话 · 1/2")
        checkColor(true)
        nextUnread()
        at("第41话 · 2/2")
        checkColor(false)
        unread().assertIsNotEnabled()
    }

    @Test fun legacyCursorReopensRecoveredVolumeAtSecondPage() {
        val dir = File(files, "runtime/manga/downloads/copymanga/series")
        val media = File(dir, "opaque-id").apply { mkdirs() }
        val cache = File(files, "runtime/manga/_cache/copymanga/series").apply { mkdirs() }
        File(cache, "_info_full.json").writeText("""{"data":{"volumes":[{"id":"opaque-id","name":"上册","download_page_count":2}]}}""")
        for ((i, color) in listOf(android.graphics.Color.RED, android.graphics.Color.GREEN).withIndex()) {
            val bitmap = Bitmap.createBitmap(240, 900, Bitmap.Config.ARGB_8888)
            bitmap.eraseColor(color)
            File(media, "000$i.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
            bitmap.recycle()
        }
        val pos = MangaShortcutPosition.from(JSONObject().put("pos", "上册 P2"))
        val result = offlineManga(File(files, "runtime"), "copymanga", "series", pos)
        val dest = (result as ShortcutResult.Open).dest as Dest.OfflineManga
        assertEquals("opaque-id", dest.chapterId)
        assertEquals(2, dest.page)
        openReader("上册 · 3/6", dest.chapterId, dest.page)
        rule.waitUntil(10_000) {
            val pixels = rule.onNodeWithContentDescription("0001.png").captureToImage().toPixelMap()
            val center = pixels[pixels.width / 2, pixels.height / 2]
            center.green > 0.9f && center.red < 0.1f
        }
    }

    private fun openDiskDetail(source: String = "copymanga") {
        rule.runOnUiThread {
            val activity = host
            val isolated = object : ContextWrapper(activity) { override fun getFilesDir(): File = files }
            activity.setContent {
                var reader by remember { mutableStateOf<Dest.OfflineManga?>(null) }
                CompositionLocalProvider(LocalContext provides isolated) {
                    val entry = reader
                    if (entry == null) DiskMangaAccentDetail(source, "series", {}, {}, {}, {}) { id, page ->
                        reader = Dest.OfflineManga(source, "series", id, page)
                    } else OfflineMangaReaderScreen(entry.source, entry.comicId, loader, entry.chapterId, entry.page) {
                        reader = null
                    }
                }
            }
        }
    }

    @Test fun chooseSameNumberedChapterByTranslationGroupFromDisk() {
        val dir = File(files, "runtime/manga/downloads/mangadex/series")
        val chapters = JSONArray()
        for ((id, group, color) in listOf(Triple("a", "海洋组", android.graphics.Color.RED),
            Triple("b", "山川组", android.graphics.Color.BLUE))) {
            val groups = JSONArray().put(JSONObject().put("id", id).put("name", group))
            chapters.put(JSONObject().put("id", id).put("name", "第41话")
                .put("release", JSONObject().put("language", "zh").put("groups", groups)))
            val media = File(dir, id).apply { mkdirs() }
            val image = Bitmap.createBitmap(128, 128, Bitmap.Config.ARGB_8888)
            image.eraseColor(color)
            File(media, "0000.png").outputStream().use { image.compress(Bitmap.CompressFormat.PNG, 100, it) }
            image.recycle()
        }
        File(dir, "_info.json").writeText(JSONObject().put("chapters", chapters).toString())
        openDiskDetail("mangadex")
        at("已下载 2 话 · 2 张图")
        for ((group, index) in listOf("山川组" to 2, "海洋组" to 1)) {
            val label = "第41话\n简体中文 · $group"
            rule.onNodeWithTag("disk_manga_catalog").performScrollToNode(hasText(label))
            rule.onNodeWithText(label).tap()
            at("第41话 · $index/2")
            rule.waitUntil(10_000) {
                val image = rule.onNodeWithContentDescription("0000.png").captureToImage().toPixelMap()
                val center = image[image.width / 2, image.height / 2]
                if (index == 2) center.blue > 0.9f && center.red < 0.1f
                else center.red > 0.9f && center.blue < 0.1f
            }
            rule.onNodeWithContentDescription("返回").tap()
            at("已下载 2 话 · 2 张图")
        }
    }

    @Test fun diskDetailResumesSavedPageAndLetsReaderPickAnotherChapter() {
        val dir = File(files, "runtime/manga/downloads/copymanga/series")
        File(dir, "e2/0001.jpg").writeBytes(SelfTestComic.makeJpeg(7))
        history.writeText("""{"copymanga_web:series":{"pos":"第2话 P2","ts":1}}""")
        openDiskDetail()
        at("继续阅读 第2话 · 第 2 页")
        rule.onNodeWithTag("manga_read_primary").tap()
        at("第2话 · 4/5")
        rule.onNodeWithContentDescription("0001.jpg").assertIsDisplayed()
        rule.onNodeWithContentDescription("返回").tap()
        val chapter = hasTestTag("disk_manga_chapter:e3")
        rule.onNodeWithTag("disk_manga_catalog").performScrollToNode(chapter)
        rule.onNode(chapter).tap()
        at("第3话 · 5/5")
        rule.onNodeWithContentDescription("0000.jpg").assertIsDisplayed()
        val widget = File(files, "runtime/recent_widget_position.json")
        rule.waitUntil(10_000) {
            widget.isFile && JSONObject(widget.readText()).getJSONObject("record").optString("chapter_id") == "e3"
        }
        rule.onNodeWithContentDescription("返回").tap()
        at("继续阅读 第3话 · 第 1 页")
        assertEquals("""{"copymanga_web:series":{"pos":"第2话 P2","ts":1}}""", history.readText())
    }

    @Test fun removedSavedPageLeavesOtherDownloadedChaptersSelectable() {
        history.writeText("""{"copymanga:series":{"chapter_id":"e4","pos":"第4话 P1","ts":200}}""")
        val root = File(files, "runtime")
        WidgetDiskReading.save(root, "copymanga:another-book", true,
            JSONObject().put("chapter_id", "v1").put("pos", "第一卷 P1"))
        openDiskDetail()
        at("原阅读位置不可用，请从目录选章")
        rule.onNodeWithTag("manga_read_primary").assertIsNotEnabled()
        val available = hasTestTag("disk_manga_chapter:e2")
        rule.onNodeWithTag("disk_manga_catalog").performScrollToNode(available)
        rule.onNodeWithTag("disk_manga_chapter:e4").assertDoesNotExist()
        rule.onNode(available).tap()
        at("第2话 · 4/5")
        rule.onNodeWithContentDescription("0.jpg").assertIsDisplayed()
    }

    @Test fun largeIncompleteManifestOpensLastChapterFromDiskDetail() {
        val runtime = File(files, "runtime")
        val book = File(runtime, "manga/downloads/copymanga/series")
        book.deleteRecursively()
        val full = JSONArray()
        val jpg = SelfTestComic.makeJpeg(9)
        val args = androidx.test.platform.app.InstrumentationRegistry.getArguments()
        val total = args.getString("scaleChapters")?.toInt() ?: 5_000
        val repeats = args.getString("scaleWarmSamples")?.toInt() ?: 1
        require(total in 1..10_000 && repeats in 1..100)
        for (n in 1..total) {
            val id = "unit-$n"
            full.put(JSONObject().put("id", id).put("name", "第${n}话").put("download_page_count", 1))
            File(book, id).apply { mkdirs() }.resolve("0000.jpg").writeBytes(jpg)
        }
        File(book, "_info.json").writeText("""{"chapters":[{"id":"unit-1","name":"第1话"}]}""")
        File(runtime, "manga/_cache/copymanga/series").apply { mkdirs() }.resolve("_info_full.json")
            .writeText(JSONObject().put("data", JSONObject().put("chapters", full)).toString())
        val times = android.os.Bundle()
        fun now() = android.os.SystemClock.elapsedRealtime()
        val start = now()
        openDiskDetail()
        at("已下载 $total 话 · $total 张图")
        times.putLong("detail_cold_ms", now() - start)
        val pageMs = mutableListOf<Long>()
        val returnMs = mutableListOf<Long>()
        var sampledPss = android.os.Debug.getPss()
        repeat(repeats) {
            rule.onNodeWithTag("disk_manga_catalog").performScrollToIndex(total)
            val open = now()
            rule.onNodeWithTag("disk_manga_chapter:unit-$total").tap()
            at("第${total}话 · $total/$total")
            rule.waitUntil(10_000) {
                val pixels = rule.onNodeWithContentDescription("0000.jpg").captureToImage().toPixelMap()
                val c = pixels[pixels.width / 2, pixels.height / 4]
                c.red > c.blue + 0.04f
            }
            pageMs.add(now() - open)
            val back = now()
            rule.onNodeWithContentDescription("返回").tap()
            at("已下载 $total 话 · $total 张图")
            returnMs.add(now() - back)
            sampledPss = maxOf(sampledPss, android.os.Debug.getPss())
        }
        times.putString("last_page_ms", pageMs.joinToString(","))
        times.putString("detail_return_ms", returnMs.joinToString(","))
        times.putLong("sampled_pss_kib", sampledPss)
        times.putString("sample_jpeg_sha256", sha256(jpg).joinToString("") { "%02x".format(it) })
        androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().sendStatus(0, times)
    }

    @Test fun controllerChapterStepAndMenuPreserveOfflineHistory() {
        history.writeText(savedHistory)
        val saved = history.readText()
        openReader()
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_B) // hide touch controls
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_R1, repeats = 3)
        at("第二卷 · 2/5")
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_B) // hide the title check
        rule.waitUntil { rule.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty() }
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_A) // reveal and focus directory
        rule.waitUntil { rule.onAllNodes(hasText("目录") and isFocused()).fetchSemanticsNodes().isNotEmpty() }
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_A)
        at("本地目录")
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_B) // close directory
        rule.waitUntil { rule.onAllNodesWithText("本地目录").fetchSemanticsNodes().isEmpty() }
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_B) // hide controls
        rule.waitUntil { rule.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty() }
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_B) // leave reading
        at("重新打开")
        assertEquals(saved, history.readText())
    }

    @Test fun fileHistoryAcceptsKnownIdsAndUniqueLegacyLabelsWithoutInferringIndexRanges() {
        val runtime = File(files, "runtime")
        val catalog = OfflineStore.mangaFileCatalog(runtime, "copymanga", "series")
        fun reads() = OfflineStore.mangaFileReadIds(runtime, "copymanga", "series", catalog)
        assertEquals(emptySet<String>(), reads())
        history.writeText("""{"copymanga:series":{"idx":900,"chapter_id":"v2","chapter_label":"第1话",
            "read_chapter_ids":["e1","e4"],"read_chapters":[{"id":"retired","label":"第三话"}]},
            "copymanga_web:series":{"idx":80,"chapter_id":null,"pos":"第一卷 P8"}}""")
        assertEquals(setOf("v1", "v2", "e1", "e3"), reads())
        history.writeText("""{"copymanga:series":{"read_chapter_ids":"e3"}}""")
        assertTrue(runCatching { reads() }.isFailure)
        history.writeText("""{"copymanga:series":{"idx":300}}""")
        assertEquals(emptySet<String>(), reads())
    }

    @Test fun privateReaderKeepsDecodedPagesOutOfReadHistory() {
        openReader(privateMode = true)
        rule.waitUntil(10_000) {
            val pixels = rule.onNodeWithContentDescription("0000.jpg").captureToImage().toPixelMap()
            val c = pixels[pixels.width / 2, pixels.height / 4]
            c.red > c.blue + 0.04f
        }
        rule.onNodeWithContentDescription("返回").tap()
        at("重新打开")
        assertFalse(File(files, "runtime/manga/_offline_reads").exists())
        assertFalse(File(files, "runtime/recent_widget_position.json").exists())
    }

    @Test fun failedImageDoesNotConsumeAnUnreadChapter() {
        val broken = File(files, "runtime/manga/downloads/copymanga/series/v1/0000.jpg")
        broken.writeBytes(byteArrayOf(0xff.toByte(), 0xd8.toByte()) + ByteArray(48))
        openReader()
        at("图片读取失败")
        assertTrue(OfflineMangaReads.pending(File(files, "runtime"), "copymanga", "series").isEmpty())
        chapterButton("下一话").tap()
        at("第二卷 · 2/5")
        rule.waitUntil(10_000) {
            OfflineMangaReads.pending(File(files, "runtime"), "copymanga", "series")
                .map { it.getString("chapter_id") }.toSet() == setOf("v2")
        }
    }

    @Test fun persistsOnlyVisitedChaptersAcrossReaderSessions() {
        history.writeText(savedHistory)
        val original = snapshot()
        openReader()
        rule.onNodeWithTag("manga_primary_toolbar").assertIsDisplayed()
        nextUnread()
        at("第2话 · 4/5")
        rule.onNodeWithContentDescription("0.jpg").assertIsDisplayed()
        chapterButton("下一话").tap()
        at("第3话 · 5/5")
        unread().assertIsNotEnabled()
        val backAt = System.currentTimeMillis()
        chapterButton("上一话").tap()
        at("第2话 · 4/5")
        unread().assertIsNotEnabled().assertTextContains("后续无未读")
        assertReadingFiles(original, "e2", "第2话", backAt)
        rule.onNodeWithText("完成").tap()
        rule.onNodeWithContentDescription("返回").tap()
        at("重新打开")
        // Closing tools briefly reveals the decoded page and may update its
        // saved timestamp. Identity, read set and original files must survive.
        assertReadingFiles(original, "e2", "第2话", backAt)
        rule.onNodeWithText("重新打开").tap()
        at("第一卷 · 1/5")
        unread().assertIsNotEnabled()
        val root = File(files, "runtime")
        val catalog = OfflineStore.mangaFileCatalog(root, "copymanga", "series")
        assertEquals(setOf("e1", "e2", "e3", "v1", "v2"),
            OfflineStore.mangaFileReadIds(root, "copymanga", "series", catalog))
        assertEquals(savedHistory, history.readText())
    }

    @Test fun corruptHistoryKeepsAdjacentNavigationAndCanBeRetriedInPlace() {
        history.writeText(savedHistory + " broken")
        val damaged = snapshot()
        openReader()
        at("本地阅读历史无法读取，仍可逐话阅读。")
        unread().assertIsNotEnabled()
        val nextAt = System.currentTimeMillis()
        chapterButton("下一话").tap()
        at("第二卷 · 2/5")
        assertReadingFiles(damaged, "v2", "第二卷", nextAt)
        history.writeText(savedHistory)
        val repaired = damaged + (history.relativeTo(files).path to sha256(savedHistory.toByteArray()))
        rule.onNodeWithText("重试读取历史").tap()
        val unreadAt = System.currentTimeMillis()
        nextUnread()
        at("第2话 · 4/5")
        assertReadingFiles(repaired, "e2", "第2话", unreadAt)
    }
}
