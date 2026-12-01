package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.net.Uri
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.chaquo.python.Python
import java.io.File
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
import java.util.zip.ZipOutputStream
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.json.JSONArray
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class NovelAnnotationArchiveTest {
    private fun writeZip(file: File, records: Map<String, String>) {
        val entries = JSONArray()
        ZipOutputStream(file.outputStream()).use { out ->
            for ((name, text) in records) {
                val bytes = text.toByteArray()
                val hash = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
                entries.put(JSONObject().put("path", name).put("size", bytes.size).put("sha256", hash))
                out.putNextEntry(ZipEntry(name))
                out.write(bytes)
                out.closeEntry()
            }
            out.putNextEntry(ZipEntry("manifest.json"))
            out.write(JSONObject().put("format", 1).put("entries", entries).toString().toByteArray())
            out.closeEntry()
        }
    }

    @Test fun configurationZipRoundTripsBusinessRowsBeforeBookReturns() = runBlocking {
        val app = ApplicationProvider.getApplicationContext<Context>()
        val temp = java.nio.file.Files.createTempDirectory(app.cacheDir.toPath(), "annotation-test").toFile()
        val ctx = object : ContextWrapper(app) {
            override fun getFilesDir() = File(temp, "files").apply { mkdirs() }
            override fun getCacheDir() = File(temp, "cache").apply { mkdirs() }
        }
        try {
            val root = Backup.dataDir(ctx)
            val key = "synthetic-edition"
            val book = File(root, "books/$key").apply { mkdirs() }
            val url = "urn:offline:one"
            val title = "水文"
            val quote = "é🙂\n𠀀"
            val note = "私人的批注"
            val catalog = JSONObject("""{"book":{"name":"测量","source_uid":"test","book_url":"urn:test"},"chapters":[{"url":"$url","name":"$title"}]}""")
            File(book, "_state.json").writeText(catalog.toString())
            if (!Python.isStarted()) Python.start(com.chaquo.python.android.AndroidPlatform(app))
            val py = Python.getInstance()
            val marks = py.getModule("engine.novel_annotations")
            val json = py.getModule("json")
            val state = json.callAttr("loads", catalog.toString())
            val path = py.getModule("pathlib").callAttr("Path", book.absolutePath)
            val cache = py.getModule("engine.app_utils").callAttr("cache_key_of", url).toString() + ".cache"
            File(book, cache).writeText(quote)
            val revision = py.getModule("engine.novel_locations").callAttr("digest", "$title\u0000$quote").toString()
            val saved = marks.callAttr("create", path, state, url, revision,
                json.callAttr("loads", """{"paragraph":0,"offset":0}"""),
                json.callAttr("loads", """{"paragraph":1,"offset":1}"""), quote, "blue", note)
            fun rows() = json.callAttr("dumps", marks.callAttr("list_items", path, state, null)).toString()
            val expected = rows()
            val edition = marks.callAttr("edition_id", key, state).toString()
            val entry = "novel_annotations/$edition.json"
            val credentials = File(root, "opds_publish.sqlite3").apply { writeText("local-only-test-credential") }
            val uri = Uri.fromFile(File(temp, "reader.zip"))
            Backup.create(ctx, uri, "test")
            ZipFile(File(temp, "reader.zip")).use { zip ->
                assertNotNull(zip.getEntry(entry))
                assertNull(zip.getEntry("books/$key/_annotations.sqlite3"))
                assertNull(zip.getEntry("opds_publish.sqlite3"))
                val record = JSONObject(zip.getInputStream(zip.getEntry(entry)).bufferedReader().use { it.readText() })
                val item = record.getJSONArray("items").getJSONObject(0)
                assertEquals(quote, item.getString("quote"))
                assertEquals(note, item.getString("note"))
                assertEquals(JSONObject(json.callAttr("dumps", saved).toString()).getString("id"), item.getString("id"))
            }
            assertTrue(book.deleteRecursively())
            Backup.restore(ctx, uri)
            Backup.restore(ctx, uri)
            assertFalse(book.exists())
            assertTrue(File(root, entry).isFile)
            assertTrue(book.mkdirs())
            File(book, "_state.json").writeText(catalog.toString())
            File(book, cache).writeText(quote)
            py.getModule("engine.annotation_archive").callAttr("adopt", path, state)
            assertEquals(expected, rows())
            assertFalse(File(root, entry).exists())
            assertEquals("local-only-test-credential", credentials.readText())

            val progress = File(root, "book_progress.json").apply { writeText("""{"local":1}""") }
            val bad = File(temp, "invalid.zip")
            val next = mapOf(progress.name to """{"import":2}""")
            for (invalid in listOf(entry to """{"items":[]}""", "books/$key/_annotations.sqlite3" to "raw",
                "opds_publish.sqlite3" to "foreign credential")) {
                writeZip(bad, next + invalid)
                assertTrue(runCatching { Backup.restore(ctx, Uri.fromFile(bad)) }.isFailure)
                assertEquals("""{"local":1}""", progress.readText())
                assertEquals(expected, rows())
                assertFalse(File(root, entry).exists())
                assertEquals("local-only-test-credential", credentials.readText())
            }
            writeZip(bad, next)  // v1 configuration-only ZIP predating annotations
            assertEquals(1, Backup.restore(ctx, Uri.fromFile(bad)).restored)
            assertEquals(next.getValue(progress.name), progress.readText())
            assertEquals(expected, rows())
        } finally {
            temp.deleteRecursively()
        }
        Unit
    }
}
