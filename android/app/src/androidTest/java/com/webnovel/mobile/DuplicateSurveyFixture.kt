package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.net.Uri
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.File
import java.security.MessageDigest
import java.util.Locale
import java.util.UUID

/** Field notebooks and survey plates in the embedded engine's private library. */
internal class DuplicateSurveyFixture(private val context: Context) {
    val id = UUID.randomUUID().toString()
    val title = "河口测量簿-${id.take(8)}"
    val atlas = "潮尺图版-${id.take(8)}"
    val filename = "$title.txt"
    val notes = "第一章 岸线复测\n测区 $id，东岸基准标高 1.32 米。\n".toByteArray()
    val revisedNotes = notes.toString(Charsets.UTF_8).replace("1.32", "1.33").toByteArray()
    val importKey = "local_${digest(notes)}"
    val westKey = "west_$id"
    val eastKey = "east_$id"
    val revisedKey = "revised_$id"
    val archiveKey = "archive_$id"

    val west = PlateEdition("mangadex", id, "west-line", "西滩断面", "西岸测绘队")
    val east = PlateEdition("xkcd", id, "east-line", "东堤断面", "东岸测绘队")
    data class PlateEdition(val source: String, val comic: String, val chapter: String, val name: String, val author: String)

    private val runtime = File(context.filesDir, "runtime")
    private val directories = mutableListOf<File>()
    private val jpeg by lazy { drawTideGauge() }
    // Changing one byte of the JPEG comment preserves both decoded pixels and file length.
    val plate by lazy { annotatedPlate('A') }
    val revisedPlate by lazy { annotatedPlate('B') }

    private fun directory(relative: String): File = File(runtime, relative).also {
        check(it.mkdirs()) { "Fixture already exists: $it" }
        directories += it
    }

    suspend fun seedNotebooks(ep: EngineEndpoint) {
        val temporary = File.createTempFile("tide-survey-", ".txt", context.cacheDir)
        try {
            temporary.writeBytes(notes)
            val imported = uploadDocument(context, ep, Uri.fromFile(temporary),
                "/api/books/import?filename=${Uri.encode(filename)}")
            check(imported.getBoolean("created") && imported.getString("key") == importKey)
            directories += File(runtime, "books/$importKey")
        } finally {
            temporary.delete()
        }
        compiled(westKey, "西岸记录员", notes)
        compiled(eastKey, "东岸记录员", notes)
        compiled(revisedKey, "修订记录员", revisedNotes)
    }

    fun addArchiveCopy() = compiled(archiveKey, "档案记录员", notes)

    private fun compiled(key: String, author: String, bytes: ByteArray) {
        val dir = directory("books/$key")
        val url = "https://survey.invalid/$key/section-1"
        val book = JSONObject().put("name", title).put("author", author)
            .put("source_uid", key.substringBefore('_')).put("book_url", url.substringBeforeLast('/'))
        val chapter = JSONObject().put("url", url).put("name", "第一章 岸线复测")
        val state = JSONObject().put("book", book).put("chapters", JSONArray().put(chapter))
            .put("completed", JSONArray().put(url)).put("failed", JSONObject())
        File(dir, SelfTestBook.cacheKeyOf(url) + ".cache").writeBytes(bytes)
        File(dir, "book.txt").writeBytes(bytes)
        File(dir, "_state.json").writeText(state.toString())
    }

    fun seedPlates() {
        // 41 genuine locations cross the per-event limit. The B revision occurs twice in ONE edition.
        writePlates(west, List(40) { plate })
        writePlates(east, listOf(revisedPlate, plate, revisedPlate))
    }

    private fun writePlates(edition: PlateEdition, pages: List<ByteArray>) {
        val dir = directory("manga/downloads/${edition.source}/${edition.comic}")
        val chapter = File(dir, edition.chapter)
        check(chapter.mkdir())
        pages.forEachIndexed { index, bytes ->
            File(chapter, String.format(Locale.ROOT, "%04d.jpg", index)).writeBytes(bytes)
        }
        val row = JSONObject().put("id", edition.chapter).put("name", edition.name)
            .put("download_page_count", pages.size)
        File(dir, "_info.json").writeText(JSONObject().put("source", edition.source)
            .put("comic_id", edition.comic).put("title", atlas).put("author", edition.author)
            .put("chapters", JSONArray().put(row)).toString())
    }

    private fun drawTideGauge(): ByteArray {
        val bitmap = Bitmap.createBitmap(180, 120, Bitmap.Config.ARGB_8888)
        try {
            val canvas = Canvas(bitmap)
            val paint = Paint()
            canvas.drawColor(Color.WHITE)
            paint.color = Color.RED
            canvas.drawRect(12f, 8f, 65f, 112f, paint)
            paint.color = Color.BLUE
            canvas.drawRect(115f, 8f, 168f, 112f, paint)
            paint.color = Color.BLACK
            for (y in 10..110 step 10) canvas.drawLine(65f, y.toFloat(), 90f, y.toFloat(), paint)
            return ByteArrayOutputStream().use {
                check(bitmap.compress(Bitmap.CompressFormat.JPEG, 95, it))
                it.toByteArray()
            }
        } finally {
            bitmap.recycle()
        }
    }

    private fun annotatedPlate(revision: Char): ByteArray {
        val comment = "Estuary tide gauge $id field copy $revision".toByteArray(Charsets.US_ASCII)
        val buffer = ByteArrayOutputStream()
        DataOutputStream(buffer).use {
            it.write(jpeg, 0, 2)
            it.writeShort(0xfffe) // Standard JPEG COM segment, immediately after SOI.
            it.writeShort(comment.size + 2)
            it.write(comment)
            it.write(jpeg, 2, jpeg.size - 2)
        }
        return buffer.toByteArray()
    }

    /** Comparing paths, bytes and mtimes also catches a regenerated file with identical contents. */
    fun snapshot(): Map<File, Pair<String, Long>> = directories.flatMap { dir ->
        dir.walkTopDown().filter { it.isFile }.toList()
    }.associateWith { digest(it.readBytes()) to it.lastModified() }

    fun close() {
        for (dir in directories) check(dir.deleteRecursively()) { "Fixture cleanup failed: $dir" }
    }

    companion object {
        fun digest(bytes: ByteArray): String = MessageDigest.getInstance("SHA-256").digest(bytes)
            .joinToString("") { "%02x".format(it) }
    }
}
