package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.net.Uri
import androidx.test.core.app.ApplicationProvider
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class SourceGroupBackupRestoreTest {
    private lateinit var root: File
    private lateinit var context: Context
    private lateinit var groups: File
    private lateinit var progress: File

    @Before fun isolateRestoreDirectory() {
        val app = ApplicationProvider.getApplicationContext<Context>()
        root = File(app.cacheDir, "group-restore-" + UUID.randomUUID())
        context = object : ContextWrapper(app) {
            override fun getFilesDir() = root
        }
        val runtime = Backup.dataDir(context)
        check(runtime.mkdirs())
        groups = File(runtime, "source_groups.json").apply { writeText("{}") }
        progress = File(runtime, "book_progress.json").apply { writeText("""{"local":1}""") }
    }

    @After fun removeTemporaryFiles() { root.deleteRecursively() }

    private fun archive(groupBytes: ByteArray?, declareGroups: Boolean = true): Uri {
        val archive = File(root, "test.zip")
        val entries = JSONArray()
        ZipOutputStream(archive.outputStream()).use { zip ->
            fun add(path: String, bytes: ByteArray) {
                zip.putNextEntry(ZipEntry(path))
                zip.write(bytes)
                zip.closeEntry()
            }
            fun declare(path: String, bytes: ByteArray) {
                val hash = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
                entries.put(JSONObject().put("path", path).put("size", bytes.size).put("sha256", hash))
            }
            val other = """{"restored":2}""".toByteArray()
            declare(progress.name, other)
            add(progress.name, other)
            if (declareGroups) declare(groups.name, groupBytes ?: byteArrayOf())
            if (groupBytes != null) add(groups.name, groupBytes)
            val manifest = JSONObject().put("format", Backup.FORMAT).put("entries", entries)
            add(Backup.MANIFEST, manifest.toString().toByteArray())
        }
        return Uri.fromFile(archive)
    }

    @Test fun mixedRevisionsAndNumericNamesRoundTripByteForByte() {
        val payload = """{"old":{"name":"旧","revision":2,"members":[{"kind":"novel","key":"gone","name":12.5}]},
            "new":{"name":"新","revision":"00abcdef12344000a123456789abcdef","members":[]}}""".toByteArray()
        val result = runBlocking { Backup.restore(context, archive(payload)) }
        assertEquals(2, result.restored)
        assertArrayEquals(payload, groups.readBytes())
        assertEquals("""{"restored":2}""", progress.readText())
    }

    @Test fun incompatiblePayloadOrMissingDeclaredFileLeavesAllOriginalsIntact() {
        val cases = listOf(
            """{"g":{"name":"bad","revision":"1","members":[]}}""".toByteArray(),
            """{"g":{"name":"bad","revision":1,"members":[{"kind":"novel","key":"k","name":false}]}}""".toByteArray(),
            """{"g":{"name":"bad","revision":true,"members":[]}}""".toByteArray(),
            """{"g":{"name":"bad","revision":1.5,"members":[]}}""".toByteArray(),
            """{"g":{"name":"bad\q","revision":1,"members":[]}}""".toByteArray(),
            """{"g":{"name":"bad","revision":1,"members":[],"extra":TRUE}}""".toByteArray(),
            "[]".toByteArray(), "{} trailing".toByteArray(), "{'bad':{}}".toByteArray(),
            "{}".toByteArray() + 0xff.toByte(), null,
        )
        for (payload in cases) {
            val failure = runCatching { runBlocking { Backup.restore(context, archive(payload)) } }.exceptionOrNull()
            assertTrue("Expected source_groups.json rejection, got $failure",
                failure is IOException && failure.message.orEmpty().contains(groups.name))
            assertEquals("{}", groups.readText())
            assertEquals("""{"local":1}""", progress.readText())
            assertFalse(Backup.dataDir(context).listFiles().orEmpty().any { it.name.startsWith(".restore-") })
        }
    }

    @Test fun olderArchiveWithoutGroupEntryPreservesExistingGroups() {
        val result = runBlocking { Backup.restore(context, archive(null, declareGroups = false)) }
        assertEquals(1, result.restored)
        assertEquals("{}", groups.readText())
        assertEquals("""{"restored":2}""", progress.readText())
    }
}
