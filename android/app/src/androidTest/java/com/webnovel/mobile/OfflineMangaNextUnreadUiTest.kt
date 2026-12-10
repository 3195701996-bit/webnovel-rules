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
import androidx.compose.ui.test.junit4.createAndroidComposeRule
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
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()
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
        assertEquals("仅限模拟器", "1", Shell.run("getprop ro.kernel.qemu").trim())
        files = File(rule.activity.cacheDir, "offline-unread-${UUID.randomUUID()}")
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
        loader = ImageLoader.Builder(rule.activity).build()
    }

    @After fun cleanup() {
        if (::loader.isInitialized) loader.shutdown()
        if (::files.isInitialized) files.deleteRecursively()
    }

    private fun openReader(initialTitle: String = "第一卷 · 1/5") {
        rule.activityRule.scenario.onActivity { activity ->
            val isolated = object : ContextWrapper(activity) {
                override fun getFilesDir(): File = files
            }
            activity.setContent {
                var open by remember { mutableStateOf(true) }
                val holder = rememberSaveableStateHolder()
                CompositionLocalProvider(LocalContext provides isolated) {
                    if (open) holder.SaveableStateProvider("offline-series") {
                        OfflineMangaReaderScreen("copymanga", "series", loader) { open = false }
                    } else Button(onClick = { open = true }) { Text("重新打开") }
                }
            }
        }
        at(initialTitle)
    }

    private fun at(label: String) {
        try {
            rule.waitUntil(10_000) { rule.onAllNodesWithText(label).fetchSemanticsNodes().isNotEmpty() }
        } catch (timeout: ComposeTimeoutException) {
            throw AssertionError("未显示「$label」\n${rule.onRoot().printToString()}", timeout)
        }
        rule.onNodeWithText(label).assertIsDisplayed()
    }

    private fun SemanticsNodeInteraction.tap() =
        assertIsDisplayed().assertIsEnabled().performTouchInput { click(center) }

    private fun nextUnread() {
        val enabled = hasTestTag("offline_manga_next_unread") and isEnabled()
        rule.waitUntil(10_000) { rule.onAllNodes(enabled).fetchSemanticsNodes().isNotEmpty() }
        rule.onNode(enabled).tap()
    }

    private fun sha256(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).toList()

    private fun snapshot() = files.walkTopDown().filter { it.isFile }.associate {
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
        rule.onNodeWithTag("offline_manga_next_unread").assertIsNotEnabled()
    }

    @Test fun controllerChapterStepAndMenuPreserveOfflineHistory() {
        history.writeText(savedHistory)
        val saved = history.readText()
        openReader()
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_R1, repeats = 3)
        at("第二卷 · 2/5")
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_A)
        at("开始自动滚动")
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_B)
        at("第二卷 · 2/5")
        ControllerInput.press(android.view.KeyEvent.KEYCODE_BUTTON_B)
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

    @Test fun mergesStoredAndSessionReadsUpdatingOnlyWidgetCursor() {
        history.writeText(savedHistory)
        val original = snapshot()
        openReader()
        rule.onNodeWithText("桌面小组件保留续读位置", substring = true).assertIsDisplayed()
        nextUnread()
        at("第2话 · 4/5")
        rule.onNodeWithContentDescription("0.jpg").assertIsDisplayed()
        rule.onNodeWithText("下一话").tap()
        at("第3话 · 5/5")
        rule.onNodeWithTag("offline_manga_next_unread").assertIsNotEnabled()
        val backAt = System.currentTimeMillis()
        rule.onNodeWithText("上一话").tap()
        at("第2话 · 4/5")
        rule.onNodeWithTag("offline_manga_next_unread").assertIsNotEnabled().assertTextContains("后续无未读")
        assertReadingFiles(original, "e2", "第2话", backAt)
        val beforeExit = snapshot()
        rule.onNodeWithContentDescription("返回").tap()
        at("重新打开")
        assertEquals(beforeExit, snapshot())
        rule.onNodeWithText("重新打开").tap()
        at("第一卷 · 1/5")
        nextUnread()
        at("第2话 · 4/5")
        val nextAt = System.currentTimeMillis()
        nextUnread()
        at("第3话 · 5/5")
        assertReadingFiles(original, "e3", "第3话", nextAt)
    }

    @Test fun corruptHistoryKeepsAdjacentNavigationAndCanBeRetriedInPlace() {
        history.writeText(savedHistory + " broken")
        val damaged = snapshot()
        openReader()
        at("本地阅读历史无法读取，仍可逐话阅读。")
        rule.onNodeWithTag("offline_manga_next_unread").assertIsNotEnabled()
        val nextAt = System.currentTimeMillis()
        rule.onNodeWithText("下一话").tap()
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
