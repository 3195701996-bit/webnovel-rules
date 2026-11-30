package com.webnovel.mobile

import android.content.Context
import android.content.ContextWrapper
import android.graphics.Bitmap
import android.net.Uri
import android.system.Os
import android.util.Base64
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipFile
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
import org.junit.runner.RunWith

/** #024. Both the runtime and the backup staging area belong to this test alone. */
@RunWith(AndroidJUnit4::class)
class MangaPersonalMetadataBackupRestoreTest {
    private lateinit var root: File
    private lateinit var ctx: Context
    private val runtime get() = Backup.dataDir(ctx)
    private val archive get() = File(root, "backup.zip")
    private val progress = "book_progress.json"
    private val personalDir = "manga/_personal_metadata"
    private val key = "资料😀"
    private val source = "copymanga"
    // Produced by server.manga_metadata.record_path("copymanga_web", "资料😀").
    private val path = "$personalDir/e2a1b8dc4baedcb3653b1f199d8c95377f845742ccf83433d3f0f878ddd58a78.json"

    @Before fun isolate() {
        val app = ApplicationProvider.getApplicationContext<Context>()
        root = File(app.cacheDir, "personal-backup-" + UUID.randomUUID())
        val files = File(root, "files").apply { check(mkdirs()) }
        val cache = File(root, "cache").apply { check(mkdirs()) }
        ctx = object : ContextWrapper(app) {
            override fun getFilesDir() = files
            override fun getCacheDir() = cache
        }
    }

    @After fun clean() { root.deleteRecursively() }

    private fun store(name: String, bytes: ByteArray): File = File(runtime, name).apply {
        parentFile!!.mkdirs()
        writeBytes(bytes)
    }

    private fun sha(bytes: ByteArray) =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    private fun record(id: String = key, cover: ByteArray = byteArrayOf()) =
        JSONObject().put("source", source).put("comic_id", id).put("revision", 9007199254740991L)
            .put("title", "个人名📙").put("description", "第一行\n第二行\t附记")
            .put("cover_b64", Base64.encodeToString(cover, Base64.NO_WRAP))

    @Suppress("DEPRECATION")
    private fun picture(format: Bitmap.CompressFormat): ByteArray {
        val bitmap = Bitmap.createBitmap(7, 9, Bitmap.Config.ARGB_8888)
        try {
            bitmap.eraseColor(0xff3b6585.toInt())
            return ByteArrayOutputStream().use {
                check(bitmap.compress(format, 90, it))
                it.toByteArray()
            }
        } finally { bitmap.recycle() }
    }

    private fun create() = runBlocking { Backup.create(ctx, Uri.fromFile(archive), "024-test") }
    private fun restore() = runBlocking { Backup.restore(ctx, Uri.fromFile(archive)) }

    private fun declare(name: String, bytes: ByteArray) =
        JSONObject().put("path", name).put("sha256", sha(bytes)).put("size", bytes.size)

    private fun pack(files: Map<String, ByteArray>, declarations: List<JSONObject> =
        files.map { (name, bytes) -> declare(name, bytes) }) {
        val manifest = JSONObject().put("format", 1).put("entries", JSONArray(declarations))
        ZipOutputStream(archive.outputStream().buffered()).use { zip ->
            for ((name, bytes) in files + (Backup.MANIFEST to manifest.toString().toByteArray())) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(bytes)
                zip.closeEntry()
            }
        }
    }

    @Test @Suppress("DEPRECATION")
    fun roundTripThreeCoverFormatsAndClearedRecordWithoutChapterMedia() {
        val records = linkedMapOf<String, ByteArray>()
        val formats = listOf(Bitmap.CompressFormat.PNG, Bitmap.CompressFormat.JPEG, Bitmap.CompressFormat.WEBP, null)
        for ((index, format) in formats.withIndex()) {
            val id = if (index == 0) key else "test-$index"
            val hash = sha("""["$source","$id"]""".toByteArray())
            val name = "$personalDir/$hash.json"
            if (index == 0) assertEquals(path, name)
            val row = record(id, format?.let(::picture) ?: byteArrayOf())
            if (format == null) row.put("title", "").put("description", "")
            val bytes = (row.toString(2) + "\n").toByteArray()
            records[name] = bytes
            store(name, bytes)
        }
        val neighbor = path.substringAfterLast('/')
        val excluded = listOf("$personalDir/cover.png", "$path.tmp", "$personalDir/sub/$neighbor",
            "manga/downloads/$neighbor", "manga/_cache/$neighbor")
        excluded.forEach { store(it, "fixture".toByteArray()) }
        val report = create()
        ZipFile(archive).use { zip ->
            val manifest = zip.getInputStream(zip.getEntry(Backup.MANIFEST)).bufferedReader().use {
                JSONObject(it.readText())
            }
            assertEquals(1, manifest.getInt("format"))
            val scope = manifest.getJSONObject("scope")
            assertTrue(scope.getJSONArray("includes").toString().contains("个人显示名"))
            assertTrue(scope.getString("note").contains("64 MiB"))
            val entries = manifest.getJSONArray("entries")
            assertEquals(report.files, entries.length())
            val rows = (0 until entries.length()).map(entries::getJSONObject).associateBy { it.getString("path") }
            for ((name, bytes) in records) {
                assertEquals(bytes.size, rows.getValue(name).getInt("size"))
                assertEquals(sha(bytes), rows.getValue(name).getString("sha256"))
                assertArrayEquals(bytes, zip.getInputStream(zip.getEntry(name)).use { it.readBytes() })
                assertTrue(File(runtime, name).delete())
            }
            excluded.forEach { assertTrue(it, zip.getEntry(it) == null && it !in rows) }
        }
        assertEquals(report.files, restore().restored)
        records.forEach { (name, bytes) -> assertArrayEquals(bytes, File(runtime, name).readBytes()) }
    }

    @Test fun oldV1BackupPreservesExistingPersonalMetadataOnRepeatedRestore() {
        val bytes = record().toString().toByteArray()
        val current = store(path, bytes)
        val savedProgress = """{"fixture":2}""".toByteArray()
        pack(mapOf(progress to savedProgress))
        repeat(2) {
            assertEquals(1, restore().restored)
            assertArrayEquals(bytes, current.readBytes())
            assertArrayEquals(savedProgress, File(runtime, progress).readBytes())
        }
    }

    @Test @Suppress("DEPRECATION")
    fun invalidArchiveNeverOverwritesEitherMetadataOrOtherConfiguration() {
        val original = record().put("revision", 2).toString().toByteArray()
        val current = store(path, original)
        val priorProgress = """{"fixture":1}""".toByteArray()
        val currentProgress = store(progress, priorProgress)
        val savedProgress = """{"fixture":2}""".toByteArray()
        val base = mapOf(progress to savedProgress)
        val row = record().toString()
        val png = picture(Bitmap.CompressFormat.PNG)
        // Damage a chunk checksum while leaving the PNG signature and IEND intact.
        val jpeg = picture(Bitmap.CompressFormat.JPEG)
        val webp = picture(Bitmap.CompressFormat.WEBP)
        val thumbnailMarker = byteArrayOf(-1, 0xe1.toByte(), 0, 4, -1, 0xd9.toByte())
        val incompleteJpeg = jpeg.copyOf(2) + thumbnailMarker + jpeg.copyOfRange(2, jpeg.size - 2)
        val corruptPng = png.clone().apply { this[29] = (this[29].toInt() xor 1).toByte() }
        fun rejected() {
            val error = runCatching { restore() }.exceptionOrNull()
            assertTrue("Expected archive rejection, got $error", error is IOException)
            assertArrayEquals(original, current.readBytes())
            assertArrayEquals(priorProgress, currentProgress.readBytes())
            assertFalse(runtime.listFiles().orEmpty().any { it.name.startsWith(".restore-") })
        }
        for (bad in listOf(
            record("different").toString(), record().put("revision", true).toString(),
            record().put("revision", 0).toString(), record().put("cover_b64", "####").toString(),
            record(cover = "GIF89a".toByteArray()).toString(), record(cover = corruptPng).toString(),
            record(cover = incompleteJpeg).toString(), record(cover = webp.copyOf(webp.size - 8)).toString(),
            record(cover = png.copyOf(png.size - 8)).toString(), "$row trailing", row.replace("个人名", "\\q"),
        ).map(String::toByteArray) + listOf(row.toByteArray() + 0xff.toByte())) {
            pack(base + (path to bad))
            rejected()
        }
        val bytes = row.toByteArray()
        val files = base + (path to bytes)
        val progressEntry = declare(progress, savedProgress)
        val metadata = declare(path, bytes)
        for (invalid in listOf(
            declare(path, byteArrayOf()), declare(path, bytes).put("sha256", "0".repeat(64)),
            declare(path, bytes).apply { remove("sha256") }, declare(path, bytes).apply { remove("size") },
        )) {
            pack(files, listOf(progressEntry, invalid))
            rejected()
        }
        pack(base, listOf(progressEntry, metadata))
        rejected()
        pack(files, listOf(progressEntry))
        rejected()
        pack(base + ("$personalDir/sub/" + path.substringAfterLast('/') to bytes))
        rejected()
    }

    @Test fun hashNamedSymlinkStaysOutsideBackupAndRestore() {
        val bytes = record().toString().toByteArray()
        val outside = File(root, "outside-runtime").apply { writeText("keep") }
        val link = File(runtime, path)
        link.parentFile!!.mkdirs()
        Os.symlink(outside.path, link.path)
        try {
            store(progress, "{}".toByteArray())
            create()
            ZipFile(archive).use { assertTrue(it.getEntry(path) == null) }
            pack(mapOf(progress to """{"fixture":2}""".toByteArray(), path to bytes))
            assertTrue(runCatching { restore() }.exceptionOrNull() is IOException)
            assertEquals("keep", outside.readText())
            assertEquals("{}", File(runtime, progress).readText())
        } finally { check(link.delete()) }
    }

    @Test fun metadataAndManifestShareTheExisting64MiBExportBudget() {
        val bytes = record().put("description", "资".repeat(8000)).toString().toByteArray()
        val sources = File(runtime, "sources")
        BundledSources.ensure(ctx, sources)
        // Leave exactly enough space for the personal record but none for the manifest.
        var remaining = 64L * 1024 * 1024 - sources.listFiles().orEmpty().sumOf { it.length() } - bytes.size
        val spaces = ByteArray(8192) { 32 }
        repeat(4) { i ->
            val size = remaining / (4 - i)
            remaining -= size
            File(sources, "budget-$i.json").outputStream().buffered().use { out ->
                out.write("{}".toByteArray())
                var padding = size - 2
                while (padding > 0) {
                    val count = minOf(padding, spaces.size.toLong()).toInt()
                    out.write(spaces, 0, count)
                    padding -= count
                }
            }
        }
        create()
        val before = sha(archive.readBytes())
        store(path, bytes)
        val error = runCatching { create() }.exceptionOrNull()
        assertTrue("Expected global byte limit, got $error", error is IOException && "64 MiB" in error.message.orEmpty())
        assertEquals(before, sha(archive.readBytes()))
    }

    @Test fun invalidLocalRecordLeavesPreviousBackupIntact() {
        val previous = "previous backup".toByteArray()
        archive.writeBytes(previous)
        store(path, record("different").toString().toByteArray())
        assertTrue(runCatching { create() }.exceptionOrNull() is IOException)
        assertArrayEquals(previous, archive.readBytes())
        assertTrue(ctx.cacheDir.listFiles().orEmpty().isEmpty())
    }
}
