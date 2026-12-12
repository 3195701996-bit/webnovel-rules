package com.webnovel.mobile

import android.content.ContentValues
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.net.Uri
import android.os.Process
import android.provider.MediaStore
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.security.MessageDigest
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test

/** Same three originals through SAF, then a separate offline Android process. */
class LocalFormatColdDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val phase get() = InstrumentationRegistry.getArguments().getString("formatsCold")
    private val marker get() = File(ctx.filesDir, "formats062.json")
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var endpoint: EngineEndpoint
    private val south = "南岸测站记录：校核完成，读至这里。"

    @Before fun dedicated() {
        assumeTrue(phase in setOf("seed", "verify"))
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        check(Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderPdf151")
        endpoint = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        wait(hasTestTag("nav_shelf"))
    }

    @After fun close() {
        ui.activityRule.scenario.close()
        gateway.close()
    }

    private fun wait(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 30_000) {
            ui.onAllNodes(matcher).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onAllNodes(matcher).onFirst()
    }

    private fun root() {
        repeat(5) {
            if (ui.onAllNodesWithTag("nav_shelf").fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()) return
            pressDetailBack()
            ui.waitForIdle()
        }
        wait(hasTestTag("nav_shelf"))
    }

    private fun bytes(asset: String) = inst.context.assets.open(asset).use { it.readBytes() }
    private fun sha(value: ByteArray) = MessageDigest.getInstance("SHA-256").digest(value).joinToString("") { "%02x".format(it) }
    private fun detail(key: String) = runBlocking { gateway.httpText(endpoint.port, bookPath(key)).parsed() }
    private fun screenshot(name: String) {
        val bitmap = inst.uiAutomation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null), "format062-$name.png").outputStream().use {
            assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it))
        } } finally { bitmap.recycle() }
    }

    private fun publish(asset: String, format: String): JSONObject {
        val raw = bytes(asset)
        val digest = sha(raw)
        val key = (if (format == "pdf") "local_pdf_" else "local_") + digest
        val filename = "format062-${System.nanoTime()}.$format"
        val resolver = ctx.contentResolver
        val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, filename)
            put(MediaStore.MediaColumns.MIME_TYPE, when (format) { "txt" -> "text/plain"; "epub" -> "application/epub+zip"; else -> "application/pdf" })
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        })!!
        resolver.openOutputStream(uri)!!.use { it.write(raw) }
        resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
        val name = resolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)!!.use {
            assertTrue(it.moveToFirst()); it.getString(0)
        }
        root()
        ui.openShelfImportTools()
        wait(hasText("导入 TXT、EPUB 或 CBZ / CBR、PDF") and hasClickAction()).performScrollTo().assertIsDisplayed().performClick()
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        ui.pickDownloadsRoot()
        ui.pickDocumentNode { it.text?.toString() == name }
        wait(hasTestTag(if (format == "pdf") "pdf_controls_toggle" else "book_detail_list"))
        val info = detail(key)
        assertEquals(format, info.getString("original_format"))
        val original = File(OfflineStore.runtimeDir(ctx), "books/$key/original.$format")
        assertArrayEquals(raw, original.readBytes())
        return JSONObject().put("key", key).put("title", info.getString("name"))
            .put("asset", asset).put("format", format).put("uri", uri.toString())
    }

    private fun novel(row: JSONObject, resume: Boolean) {
        val info = detail(row.getString("key"))
        val chapters = info.getJSONArray("chapters")
        assertEquals(listOf("第一章 北岸", "第二章 南岸"), (0 until chapters.length()).map { chapters.getJSONObject(it).getString("name") })
        if (resume) ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        else {
            ui.onNodeWithTag("book_detail_list").performScrollToNode(hasText("第二章 南岸"))
            wait(hasText("第二章 南岸") and hasAnyAncestor(hasTestTag("book_detail_list"))).performClick()
        }
        wait(hasTestTag("novel_chapter_body"))
        wait(hasText(south, substring = true)).assertIsDisplayed()
        screenshot("${row.getString("format")}-${phase}")
        if (row.getString("format") == "epub") {
            val chapter = runBlocking { gateway.httpText(endpoint.port, bookPath(row.getString("key"), "/chapter/2")).parsed() }
            val images = chapter.getJSONObject("images")
            val image = images.getJSONObject(images.keys().next()).getString("file")
            val connection = Export.openLocalGet(endpoint.port, endpoint.token, bookPath(row.getString("key"), "/assets/$image"), 5000)
            val raw = try { assertEquals(200, connection.responseCode); connection.inputStream.use { it.readBytes() } } finally { connection.disconnect() }
            val bitmap = BitmapFactory.decodeByteArray(raw, 0, raw.size)!!
            try { assertEquals(80, bitmap.width); assertEquals(40, bitmap.height) } finally { bitmap.recycle() }
        }
        root()
    }

    private fun pdf(resume: Boolean) {
        wait(hasTestTag("pdf_controls_toggle")).performClick()
        wait(hasTestTag("pdf_progress"))
        if (!resume) ui.onNodeWithTag("pdf_progress").performSemanticsAction(SemanticsActions.SetProgress) { assertTrue(it(1f)) }
        wait(hasText("第 2 / 2 页 · 整页")).assertIsDisplayed()
        ui.waitUntil(10_000) {
            val pixels = ui.onNodeWithTag("pdf_page").captureToImage().toPixelMap()
            val w = minOf(pixels.width.toDouble(), pixels.height * 2.0 / 3)
            val h = w * 1.5
            val color = pixels[((pixels.width - w) / 2 + w * .25).toInt(), ((pixels.height - h) / 2 + h * .15).toInt()].toArgb()
            color == Color.parseColor("#d6cffa")
        }
        screenshot("pdf-$phase")
        root()
    }

    @Test fun originalsCatalogsAndActualReadingSurviveOfflineProcessRestart() {
        if (phase == "seed") {
            val rows = JSONArray()
            for ((asset, format) in listOf("local_formats/测站手记.txt" to "txt", "local_formats/沿岸观测图记.epub" to "epub", "pdf151/two-columns.pdf" to "pdf")) {
                val row = publish(asset, format)
                rows.put(row)
                if (format == "pdf") pdf(false) else novel(row, false)
            }
            marker.writeText(JSONObject().put("pid", Process.myPid()).put("books", rows).toString())
            println("FORMATS062 seed pid=${Process.myPid()} formats=txt,epub,pdf SAF=3")
        } else {
            check(Shell.run("settings get global airplane_mode_on").trim() == "1")
            val saved = JSONObject(marker.readText())
            assertNotEquals(saved.getInt("pid"), Process.myPid())
            val rows = saved.getJSONArray("books")
            for (i in 0 until rows.length()) {
                val row = rows.getJSONObject(i)
                val key = row.getString("key")
                val format = row.getString("format")
                assertArrayEquals(bytes(row.getString("asset")), File(OfflineStore.runtimeDir(ctx), "books/$key/original.$format").readBytes())
                root()
                ui.openCachedNovel(row.getString("title"))
                if (format == "pdf") pdf(true) else novel(row, true)
            }
            println("FORMATS062 cold pid=${Process.myPid()} formats=txt,epub,pdf TXT/EPUB=chapter2 PDF=page2 originals=unchanged")
        }
    }
}
