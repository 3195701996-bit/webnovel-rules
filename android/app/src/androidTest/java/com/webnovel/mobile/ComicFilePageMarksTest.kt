package com.webnovel.mobile

import android.content.ContentValues
import android.provider.MediaStore
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

@RunWith(AndroidJUnit4::class)
class ComicFilePageMarksTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    @Test
    fun importedNamedPageOpensAcrossChapters() {
        val ctx = rule.activity.applicationContext
        assertTrue("需要隔离的模拟器", ctx.packageName.endsWith(".inboxqa") &&
            ProcessBuilder("getprop", "ro.kernel.qemu").start().inputStream.bufferedReader().use { it.readText().trim() } == "1")
        val gateway = EngineGateway(ctx)
        assertTrue(runBlocking { gateway.connect() } is EngineState.Ready)
        val endpoint = requireNotNull(gateway.currentEndpoint())
        val root = File(ctx.filesDir, "runtime/manga")
        val history = File(root, "_history.json")
        val previous = history.takeIf { it.exists() }?.readBytes()
        val uri = requireNotNull(ctx.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI,
            ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, "qa-comicmarks-${System.nanoTime()}.cbz")
                put(MediaStore.MediaColumns.MIME_TYPE, "application/zip")
            }))
        var cid: String? = null
        fun hasText(value: String) = rule.onAllNodesWithText(value).fetchSemanticsNodes().isNotEmpty()
        fun clickText(value: String) {
            rule.waitUntil(30_000) { hasText(value) }
            rule.onNodeWithText(value).performClick()
        }
        try {
            ZipOutputStream(requireNotNull(ctx.contentResolver.openOutputStream(uri))).use { zip ->
                fun add(name: String, bytes: ByteArray) {
                    zip.putNextEntry(ZipEntry(name))
                    zip.write(bytes)
                    zip.closeEntry()
                }
                add("10/1.jpg", SelfTestComic.makeJpeg(3))
                add("2/1.jpg", SelfTestComic.makeJpeg(1))
                add("ComicInfo.xml", """<ComicInfo><Title>页标测试</Title><Manga>YesAndRightToLeft</Manga><Pages><Page Image="1" Bookmark="附录"/></Pages></ComicInfo>""".toByteArray())
            }
            val dest = runBlocking { importDocument(ctx, endpoint, uri) } as Dest.MangaDetail
            cid = dest.comicId
            val key = "local_cbz:$cid"
            val directory = File(root, "downloads/local_cbz/$cid")
            val info = JSONObject(File(directory, "_info.json").readText())
            val lastChapter = info.getJSONArray("chapters").getJSONObject(1).getString("id")
            rule.openCachedShelf()
            val tag = "manga_cached:$key"
            rule.waitUntil(30_000) { rule.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty() }
            rule.onNodeWithTag(tag).performClick()
            clickText("开始阅读")
            rule.tapReaderCenterAndShowControls()
            clickText("目录")
            clickText("页书签")
            rule.waitUntil(30_000) { hasText("文件页标 · 附录") }
            assertFalse(hasText("移除"))
            clickText("从这里阅读")
            rule.waitUntil(30_000) {
                runCatching { JSONObject(history.readText()).getJSONObject(key).getString("chapter_id") == lastChapter }.getOrDefault(false)
            }
            rule.tapReaderCenterAndShowControls()
            assertTrue(rule.onAllNodesWithText("1/1页", substring=true).fetchSemanticsNodes().isNotEmpty())
        } finally {
            ctx.contentResolver.delete(uri, null, null)
            cid?.let {
                runBlocking {
                    gateway.httpDelete(endpoint.port, "/api/manga/favorites/local_cbz/$it")
                    gateway.httpDelete(endpoint.port, "/api/manga/library/local_cbz/$it")
                }
                File(root, "downloads/local_cbz/$it").deleteRecursively()
            }
            runBlocking { gateway.stopEngine() }
            if (previous == null) history.delete() else history.writeBytes(previous)
        }
    }
}
