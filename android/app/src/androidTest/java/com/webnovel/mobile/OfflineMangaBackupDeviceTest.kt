package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.net.Uri
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.io.File
import java.util.UUID
import java.util.zip.ZipFile
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class OfflineMangaBackupDeviceTest {
    @Test fun offlineReadsTravelInStandardHistoryAndInvalidateOlderRestoreReviews() = runBlocking {
        val app = ApplicationProvider.getApplicationContext<Context>()
        val root = File(app.cacheDir, "offline-backup-" + UUID.randomUUID())
        fun library(name: String): Context = object : ContextWrapper(app) {
            override fun getFilesDir() = File(root, "$name/files").apply { mkdirs() }
            override fun getCacheDir() = File(root, "$name/cache").apply { mkdirs() }
        }
        val source = library("source")
        val target = library("target")
        fun observe(ctx: Context, chapter: Int, page: Int) {
            val row = JSONObject().put("chapter_id", chapter.toString())
                .put("chapter_label", "第${chapter}话").put("pos", "第${chapter}话 P$page")
            OfflineMangaReads.record(Backup.dataDir(ctx), "copymanga_web", "book", chapter - 1, row)
        }
        val history = "manga/_history.json"
        fun record(ctx: Context) = JSONObject(File(Backup.dataDir(ctx), history).readText())
            .getJSONObject("copymanga:book")
        try {
            val read = (1..13).toSet() + (19..30).toSet()
            read.forEach { observe(source, it, 1) }
            observe(source, 12, 7)
            val zip = File(root, "config.zip")
            val uri = Uri.fromFile(zip)
            Backup.create(source, uri, "4.0-test")
            ZipFile(zip).use { archive ->
                val row = JSONObject(archive.getInputStream(archive.getEntry(history)).bufferedReader()
                    .use { it.readText() }).getJSONObject("copymanga:book")
                val ids = row.getJSONArray("read_chapter_ids")
                assertEquals(read, (0 until ids.length()).map { ids.getInt(it) }.toSet())
                assertEquals("第12话 P7", row.getString("pos"))
                assertFalse(archive.entries().asSequence().any { "_offline_reads" in it.name })
            }
            val revision = Backup.review(target, uri).getString("revision")
            observe(target, 31, 3)
            WidgetDiskReading.save(Backup.dataDir(target), "copymanga:book", true,
                JSONObject().put("pos", "第31话 P3"))
            fun snapshot() = Backup.dataDir(target).walkTopDown().filter { it.isFile }
                .associate { it.relativeTo(Backup.dataDir(target)).path to it.readBytes().toList() }
            val original = snapshot()
            val stale = runCatching { Backup.restoreReviewed(target, uri, revision) { _, _, _ -> } }
            assertTrue("An offline read must invalidate a previous review", stale.isFailure)
            assertEquals(original, snapshot())
            val review = Backup.review(target, uri)
            val rows = review.getJSONArray("rows")
            val change = (0 until rows.length()).map(rows::getJSONObject).single { it.getString("path") == history }
            assertTrue(change.getString("before").contains("第31话 P3"))
            assertTrue(change.getString("after").contains("第12话 P7"))
            assertTrue(change.getString("before").contains("独有已读 第31话"))
            assertTrue(change.getString("after").contains("等 25 话"))
            val checked = review.getString("revision")
            assertTrue(Backup.trial(target, uri, checked).toString().contains("第12话 P7"))
            assertEquals(original, snapshot())
            assertNotNull(WidgetDiskReading.latest(Backup.dataDir(target)))
            Backup.restoreReviewed(target, uri, checked) { _, _, _ -> }
            assertNull(WidgetDiskReading.latest(Backup.dataDir(target)))
            assertEquals(record(source).toString(), record(target).toString())
            assertTrue(File(Backup.dataDir(target), "manga/_offline_reads").list().orEmpty().isEmpty())
        } finally {
            root.deleteRecursively()
        }
        Unit
    }
}
