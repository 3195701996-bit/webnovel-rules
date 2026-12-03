package com.webnovel.mobile

import androidx.activity.compose.setContent
import android.content.ContentValues
import android.content.Context
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.MediaStore
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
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
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import javax.xml.parsers.DocumentBuilderFactory
import org.w3c.dom.Element
import kotlin.math.abs
import kotlin.math.min

@RunWith(AndroidJUnit4::class)
@OptIn(ExperimentalTestApi::class)
class LocalCbzInferredSpreadUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val pager = "manga_pager"
    private val source = "local_cbz"
    private val runId = UUID.randomUUID().toString()
    private val title = "港池测深图册-$runId"
    private lateinit var ctx: Context
    private lateinit var originalPrefs: ReaderPrefs
    private lateinit var gateway: EngineGateway
    private lateinit var endpoint: EngineEndpoint
    private var document: Uri? = null
    private var comicId: String? = null
    private lateinit var chapter: String
    private val api get() = "/api/manga/$source/${requireNotNull(comicId)}"
    private val bookDir get() = File(ctx.filesDir, "runtime/manga/downloads/$source/${requireNotNull(comicId)}")

    private data class Scan(val left: Int, val right: Int = left, val width: Int = 240)
    private val height = 360
    private val scans = listOf(
        Scan(Color.rgb(36, 110, 72)), Scan(Color.rgb(139, 67, 40)),
        Scan(Color.rgb(32, 99, 168), Color.rgb(229, 159, 38), width = 480),
        Scan(Color.rgb(120, 65, 155)), Scan(Color.rgb(29, 148, 158)),
        Scan(Color.rgb(90, 78, 154), width = 480), Scan(Color.rgb(112, 112, 77), width = 480),
        Scan(Color.rgb(158, 70, 105)),
    )

    @Before fun connect() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1") { "请在隔离 AVD 运行" }
        ctx = ui.activity.applicationContext
        originalPrefs = ReaderPrefs.load(ctx)
        gateway = EngineGateway(ctx)
        val ready = runBlocking { gateway.connect() }
        check(ready is EngineState.Ready) { "机内引擎未就绪" }
        endpoint = ready.endpoint
        ReaderPrefs.save(ctx, originalPrefs.copy(horizontalPaging = true, wideSpreads = true))
    }

    @After fun cleanup() {
        if (!::ctx.isInitialized) return
        try {
            ui.activityRule.scenario.close()
            comicId?.let { id ->
                MangaReadCache.invalidate(source, id)
                runBlocking {
                    assertTrue(gateway.httpDelete(endpoint.port, "/api/manga/favorites/$source/$id").ok)
                    assertTrue(gateway.httpDelete(endpoint.port, "/api/manga/library/$source/$id").ok)
                }
                SelfTestComic(source, id).cleanupFixtureOnly()
            }
        } finally {
            document?.let { ctx.contentResolver.delete(it, null, null) }
            ReaderPrefs.save(ctx, originalPrefs)
            gateway.close()
        }
    }

    private fun writeScan(zip: ZipOutputStream, number: Int) {
        val scan = scans[number - 1]
        val bitmap = Bitmap.createBitmap(scan.width, height, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bitmap)
        canvas.drawColor(scan.left)
        val pen = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = scan.right }
        canvas.drawRect(scan.width / 2f, 0f, scan.width.toFloat(), height.toFloat(), pen)
        // Keep the middle transect solid for identifying each printed leaf in the rendered screenshot.
        pen.color = Color.WHITE
        pen.textSize = 16f
        canvas.drawText("Harbor survey / Plate $number", 10f, 25f, pen)
        for (i in 1..6) {
            val y = 35f + i * 12
            canvas.drawLine(10f, y, scan.width - 10f, y + number * 2, pen)
            canvas.drawText("${i * 5} m", 10f, height - 12f * i, pen)
        }
        zip.putNextEntry(ZipEntry("港池测线/$number.png"))
        check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, zip))
        zip.closeEntry()
        bitmap.recycle()
    }

    private fun get(path: String): JSONObject {
        val reply = runBlocking { gateway.httpText(endpoint.port, path) }
        check(reply.ok) { "GET $path HTTP ${reply.code}: ${reply.body.take(180)}" }
        return JSONObject(reply.body)
    }

    private fun importAtlas(withOverrides: Boolean = false, manuscript: Boolean = false) {
        val resolver = ctx.contentResolver
        val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, "harbor-survey-$runId.cbz")
            put(MediaStore.MediaColumns.MIME_TYPE, "application/zip")
        }))
        document = uri
        val total = if (withOverrides) 8 else 5
        ZipOutputStream(requireNotNull(resolver.openOutputStream(uri))).use { zip ->
            // Reverse member order so page numbers can only come from the imported catalog.
            for (n in total downTo 1) {
                if (manuscript && n == 3) {
                    zip.putNextEntry(ZipEntry("港池测线/3.png"))
                    InstrumentationRegistry.getInstrumentation().context.assets.open("scan162/bifolium.png").use { it.copyTo(zip) }
                    zip.closeEntry()
                } else writeScan(zip, n)
            }
            val overrides = if (withOverrides) """
                <Pages><Page Image="5" Type="Story" DoublePage="false"/>
                <Page Image="6" Type="Advertisement"/><Page Image="7" DoublePage="true"/></Pages>
            """.trimIndent() else ""
            zip.putNextEntry(ZipEntry("ComicInfo.xml"))
            zip.write("""<ComicInfo><Title>$title</Title><Manga>YesAndRightToLeft</Manga>$overrides</ComicInfo>""".toByteArray())
            zip.closeEntry()
        }
        val bytes = requireNotNull(resolver.openInputStream(uri)).use { it.readBytes() }
        val digest = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
        check(!File(ctx.filesDir, "runtime/manga/downloads/$source/$digest").exists())
        val dest = runBlocking { importDocument(ctx, endpoint, uri) } as Dest.MangaDetail
        assertEquals(source, dest.source)
        assertEquals(digest, dest.comicId)
        comicId = digest
        assertArrayEquals(bytes, File(bookDir, "original.cbz").readBytes())
        val chapters = get("$api?catalog=local").getJSONArray("chapters")
        assertEquals(1, chapters.length())
        chapter = chapters.getJSONObject(0).getString("id")
        assertManifest(total, if (withOverrides) listOf(2, 7) else listOf(2))
    }

    private fun assertManifest(total: Int, expected: List<Int>) {
        val urls = get("$api/chapter/$chapter/urls?catalog=local")
        assertEquals("rtl", urls.getString("page_direction"))
        assertEquals(total, urls.getInt("count"))
        val inferred = urls.getJSONArray("double_pages")
        assertEquals(expected, (0 until inferred.length()).map(inferred::getInt))
    }

    private fun rotate(landscape: Boolean) {
        val orientation = if (landscape) Configuration.ORIENTATION_LANDSCAPE else Configuration.ORIENTATION_PORTRAIT
        ui.activityRule.scenario.onActivity {
            it.requestedOrientation = if (landscape) ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
                else ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
        }
        var widthDp = 0
        ui.waitUntil(20_000) {
            ui.activityRule.scenario.onActivity {
                val config = it.resources.configuration
                widthDp = if (config.orientation == orientation) config.screenWidthDp else 0
            }
            widthDp > 0
        }
        assertTrue("阅读器按 700dp 切换单双页，当前宽度 ${widthDp}dp", (widthDp >= 700) == landscape)
    }

    private fun readFromDetail(label: String, partial: Boolean = false) {
        val detail = hasTestTag("manga_detail_list")
        ui.waitUntil("已载入图册详情", 30_000) { ui.onAllNodes(detail).fetchSemanticsNodes().size == 1 }
        val action = hasText(label, substring = partial) and hasClickAction()
        ui.onNode(detail).performScrollToNode(action)
        ui.onNode(action and hasAnyAncestor(detail)).performScrollTo().assertIsDisplayed().performClick()
    }

    private fun openDetail(landscape: Boolean) {
        ui.activityRule.scenario.recreate()
        rotate(landscape)
        selectBookFromShelf()
    }

    private fun selectBookFromShelf() {
        ui.openCachedShelf()
        ui.onNodeWithTag("shelf_tab_1").assertIsSelected()
        val catalog = EngineData.manga(get("/api/manga/library").toString())
        assertTrue("已导入图册应在本地书架索引中", catalog.any { it.source == source && it.comicId == comicId })
        val shelf = hasTestTag("shelf_cached_list")
        val card = hasTestTag("manga_cached:$source:$comicId")
        ui.onNode(shelf).assertIsDisplayed().performScrollToNode(card)
        ui.onNode(card and hasAnyAncestor(shelf)).performScrollTo().assertIsDisplayed().performClick()
        ui.waitUntil(30_000) { ui.onAllNodesWithTag("manga_detail_list").fetchSemanticsNodes().isNotEmpty() }
    }

    private fun enter() {
        openDetail(landscape = true)
        readFromDetail("开始阅读")
    }

    /** Ordered physical slots from left to right. Verify both the layout width and the decoded artwork. */
    private fun frame(vararg pages: Int) {
        ui.waitUntil("阅读器应从左至右显示 ${pages.toList()}", 25_000) {
            val root = ui.onAllNodesWithTag(pager).fetchSemanticsNodes().singleOrNull() ?: return@waitUntil false
            val bounds = root.boundsInRoot
            val slot = bounds.width / pages.size
            for ((i, page) in pages.withIndex()) {
                val image = ui.onAllNodesWithContentDescription("第 $page 页", useUnmergedTree = true)
                    .fetchSemanticsNodes().singleOrNull() ?: return@waitUntil false
                val b = image.boundsInRoot
                if (abs(b.left - (bounds.left + i * slot)) > 2f || abs(b.width - slot) > 2f) return@waitUntil false
            }
            val pixels = ui.onNodeWithTag(pager).captureToImage().toPixelMap()
            val sampled = mutableListOf<String>()
            val matches = pages.withIndex().all { (i, page) ->
                val scan = scans[page - 1]
                val cellWidth = pixels.width.toFloat() / pages.size
                val imageWidth = min(cellWidth, pixels.height.toFloat() * scan.width / height)
                val mid = (i + .5f) * cellWidth
                listOf(-.32f to scan.left, .32f to scan.right).all { (offset, expected) ->
                    val x = (mid + offset * imageWidth).toInt()
                    val y = pixels.height / 2
                    val actual = pixels[x, y].toArgb()
                    sampled.add("P$page ($x,$y)=${Integer.toHexString(actual)}")
                    listOf(0, 8, 16).all { shift ->
                        abs(((actual ushr shift) and 255) - ((expected ushr shift) and 255)) <= 5
                    }
                }
            }
            if (matches) android.util.Log.i("CbzSpreadQA", "从左至右 ${pages.toList()}，截图采样 $sampled")
            matches
        }
    }

    private fun turn(left: Boolean) {
        ui.onNodeWithTag(pager).performTouchInput {
            click(Offset(width * (if (left) .15f else .85f), height * .5f))
        }
    }

    private fun progress(page: Int) {
        ui.waitUntil("机内引擎应记录原图 P$page", 15_000) {
            val rows = get("/api/manga/history?source=$source&comic_id=$comicId").getJSONArray("history")
            val row = rows.optJSONObject(0)
            row?.optString("chapter_id") == chapter && row.optString("pos").endsWith(" P$page")
        }
    }

    @Test fun inferredPanoramaAndFollowingRtlPairKeepPhysicalPageThroughRotationAndReopen() {
        importAtlas()
        enter()
        frame(2, 1)
        turn(left = true)
        frame(3)
        progress(3)
        turn(left = true)
        frame(5, 4)
        progress(4)
        turn(left = false)
        frame(3)
        progress(3)
        ui.onNodeWithTag(pager).performTouchInput { swipeRight() }
        frame(5, 4)
        progress(4)
        rotate(false)
        frame(4)
        turn(left = true)
        frame(5)
        progress(5)
        rotate(true)
        frame(5, 4)
        ui.tapReaderCenterAndShowControls()
        ui.onNodeWithTag("reader_progress_label").assertTextContains("5/5页", substring = true)
        ui.onNodeWithText("本书页序 · 右开").assertExists()
        ui.onNodeWithContentDescription("返回").performClick()
        readFromDetail("继续阅读", partial = true)
        frame(5, 4)
        rotate(false)
        frame(5)
        progress(5)
    }

    @Test fun scanHalvesReopenBookmarkAndExportPixels() {
        val phase = InstrumentationRegistry.getArguments().getString("scanPhase")
        val checkpoint = File(ctx.cacheDir, "qa-scan-half-book")
        if (phase == "resume") {
            comicId = checkpoint.readText()
            chapter = get("$api?catalog=local").getJSONArray("chapters").getJSONObject(0).getString("id")
            checkpoint.delete()
        } else importAtlas(withOverrides = true, manuscript = true)
        val before = File(bookDir, "original.cbz").readBytes()
        val members = archiveMembers(before)
        val sha = MessageDigest.getInstance("SHA-256")
        val markPath = "$api/bookmarks"
        val mark = JSONObject().put("chapter_id", chapter).put("page", 3).put("label", "港池测线")
        assertTrue(runBlocking { gateway.httpPost(endpoint.port, markPath, mark.toString()) }.ok)
        val originalMarks = get(markPath).getJSONArray("items").toString()
        val seam = 246
        val sourceImage = android.graphics.BitmapFactory.decodeStream(members.getValue("港池测线/3.png").inputStream())
        fun matches(pixels: androidx.compose.ui.graphics.PixelMap, side: String): Boolean {
            val left = if (side == "right") seam else 0
            val width = when (side) {
                "left" -> seam
                "right" -> sourceImage.width - seam
                else -> sourceImage.width
            }
            val scale = min(pixels.width.toFloat() / width, pixels.height.toFloat() / sourceImage.height)
            val dx = (pixels.width - width * scale) / 2
            val dy = (pixels.height - sourceImage.height * scale) / 2
            var error = 0
            var samples = 0
            for (y in 4 until sourceImage.height - 4 step 17) for (x in 4 until width - 4 step 13) {
                val actual = pixels[(dx + (x + .5f) * scale).toInt(), (dy + (y + .5f) * scale).toInt()].toArgb()
                val expected = sourceImage.getPixel(left + x, y)
                for (shift in listOf(0, 8, 16)) {
                    error += abs(((actual ushr shift) and 255) - ((expected ushr shift) and 255))
                    samples++
                }
            }
            return error < samples * 14
        }
        fun editor() {
            if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) ui.tapReaderCenterAndShowControls()
            ui.onNodeWithText("扫描跨页分半").performScrollTo().performClick()
            ui.waitUntil(20_000) { ui.onAllNodesWithText("另存分半版 CBZ").fetchSemanticsNodes().size == 1 }
        }
        fun click(label: String) = ui.onNodeWithText(label).performScrollTo().performClick()
        fun half(side: String) {
            val description = if (side.isEmpty()) "第 3 页" else "第 3 页 · ${scanLabel(side)}"
            ui.waitUntil("真实手稿画面应显示 $description", 25_000) {
                if (ui.onAllNodesWithContentDescription(description, useUnmergedTree = true)
                        .fetchSemanticsNodes().isEmpty()) return@waitUntil false
                matches(ui.onNodeWithTag(pager).captureToImage().toPixelMap(), side)
            }
        }
        fun leaveScanReader() {
            if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) ui.tapReaderCenterAndShowControls()
            ui.onNodeWithContentDescription("返回").performClick()
        }
        if (phase == "resume") {
            // The normal cold launch restores the open reader tab.
            half("right")
            leaveScanReader()
        } else {
            enter()
            frame(2, 1)
            turn(left = true)
            half("")
            progress(3)
            rotate(false)
            half("")
            editor()
            ui.onNode(hasSetTextAction()).performTextReplacement(seam.toString())
            click("左开")
            click("保存分半")
            half("left")
            turn(left = true)
            half("right")
            editor()
            click("添加右半书签")
            val preview = ui.onNodeWithContentDescription("原页整图预览").performScrollTo().captureToImage().toPixelMap()
            assertTrue("整图预览应同时呈现两张手稿页", matches(preview, ""))
            ui.onNodeWithText("返回当前阅读位置").performClick()
            half("right")
            rotate(true)
            half("right")
            ui.activityRule.scenario.recreate()
            half("right")
            if (phase == "prepare") {
                checkpoint.writeText(requireNotNull(comicId))
                comicId = null // retained only for the next instrumentation process on this QA AVD
                return
            }
            leaveScanReader()
        }
        // A restored standalone reader returns to the shelf, while a reader opened from detail pops there.
        ui.waitUntil(20_000) {
            ui.onAllNodesWithTag("manga_detail_list").fetchSemanticsNodes().isNotEmpty() ||
                ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty()
        }
        if (ui.onAllNodesWithTag("manga_detail_list").fetchSemanticsNodes().isEmpty()) selectBookFromShelf()
        readFromDetail("继续阅读", partial = true)
        half("right")
        rotate(false)
        half("right")
        editor()
        click("右开")
        click("保存分半")
        half("right")
        turn(left = true)
        half("left")
        editor()
        click("到原第 3 页右半书签")
        half("right")
        editor()
        click("另存分半版 CBZ")
        ui.pickDocumentNode {
            it.className == "android.widget.ImageButton" && it.contentDescription?.toString() in
                setOf("Show roots", "显示根目录", "显示根文件夹")
        }
        ui.pickDownloadsRoot()
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" || it.text?.toString()?.lowercase() in setOf("save", "保存") }
        ui.waitUntil(30_000) { ui.onAllNodesWithText("已保存分半版 CBZ").fetchSemanticsNodes().size == 1 }
        val fd = InstrumentationRegistry.getInstrumentation().uiAutomation.executeShellCommand("cat /sdcard/Download/扫描分半版.cbz")
        val derived = ParcelFileDescriptor.AutoCloseInputStream(fd).use { archiveMembers(it.readBytes()) }
        val images = derived.keys.filter { it.endsWith(".png") }.sorted()
        assertEquals(9, images.size)
        val original = android.graphics.BitmapFactory.decodeStream(members.getValue("港池测线/3.png").inputStream())
        var i = 2
        for ((start, width) in listOf(seam to (original.width - seam), 0 to seam)) {
            val actual = android.graphics.BitmapFactory.decodeStream(derived.getValue(images[i++]).inputStream())
            assertEquals(width, actual.width)
            assertEquals(original.height, actual.height)
            for (y in 0 until actual.height) for (x in 0 until width)
                assertEquals(original.getPixel(start + x, y), actual.getPixel(x, y))
            actual.recycle()
        }
        original.recycle()
        assertArrayEquals(members.getValue("港池测线/6.png"), derived.getValue(images[6]))
        click("取消分半")
        half("")
        assertArrayEquals(sha.digest(before), sha.digest(File(bookDir, "original.cbz").readBytes()))
        assertEquals(originalMarks, get(markPath).getJSONArray("items").toString())
    }

    private fun openHalves() {
        if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) ui.tapReaderCenterAndShowControls()
        ui.onNodeWithText("拼接相邻半页").performScrollTo().performClick()
    }

    private fun captureEvidence(name: String) {
        if (InstrumentationRegistry.getArguments().getString("spreadEvidence") != "1") return
        val bmp = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
        try {
            File(ctx.cacheDir, "spread-$name.png").outputStream().use { check(bmp.compress(Bitmap.CompressFormat.PNG, 100, it)) }
        } finally { bmp.recycle() }
    }

    private fun joinedFrame(left: Int, right: Int) {
        ui.waitUntil("合页应完整呈现原第 $left、$right 页及接缝", 20_000) {
            if (ui.onAllNodesWithTag(pager).fetchSemanticsNodes().size != 1) return@waitUntil false
            val pixels = ui.onNodeWithTag(pager).captureToImage().toPixelMap()
            val width = min(pixels.width.toFloat(), pixels.height * 480f / height)
            val y = pixels.height / 2
            listOf(-.25f to left, -.02f to left, .02f to right, .25f to right).all { (x, n) ->
                pixels[(pixels.width / 2 + x * width).toInt(), y].toArgb() == scans[n - 1].left
            }
        }
    }

    @Test fun explicitHalvesPreservePhysicalOrderAndSecondPageProgress() {
        importAtlas()
        enter()
        frame(2, 1)
        turn(left = true)
        frame(3)
        turn(left = true)
        frame(5, 4)
        rotate(false)
        frame(4)
        turn(left = true)
        frame(5)
        progress(5)
        openHalves()
        ui.onNode(hasSetTextAction()).performTextReplacement("4")
        ui.onNodeWithText("前一页在左").performClick()
        ui.onNodeWithText("保存拼接").performClick()
        joinedFrame(4, 5)
        captureEvidence("phone-left")
        progress(5)
        rotate(true)
        joinedFrame(4, 5)
        openHalves()
        ui.onNodeWithText("前一页在右").performClick()
        ui.onNodeWithText("保存拼接").performClick()
        joinedFrame(5, 4)
        captureEvidence("wide-right")
        if (ui.onAllNodesWithTag("reader_progress_label").fetchSemanticsNodes().isEmpty()) ui.tapReaderCenterAndShowControls()
        ui.onNodeWithContentDescription("返回").performClick()
        readFromDetail("继续阅读", partial = true)
        joinedFrame(5, 4)
        rotate(false)
        joinedFrame(5, 4)
        openHalves()
        ui.onNodeWithText("拆开两页").performScrollTo().performClick()
        frame(5)
        progress(5)
        assertManifest(5, listOf(2))
    }

    @Test fun diskOnlyReaderJoinsAndRestoresTheSecondOriginalWithoutHttp() {
        importAtlas()
        rotate(false)
        val loader = coil.ImageLoader(ctx)
        try {
            fun diskReader() {
                ui.activityRule.scenario.onActivity { activity ->
                    activity.setContent {
                        OfflineMangaReaderScreen(source, requireNotNull(comicId), loader, chapter, 2,
                            panelEndpoint = null, onBack = {})
                    }
                }
            }
            fun cursor() {
                ui.waitUntil("文件阅读器应保留原第 2 页", 15_000) {
                    WidgetDiskReading.latest(OfflineStore.runtimeDir(ctx))?.record?.optString("pos")?.endsWith(" P2") == true
                }
            }
            fun tools() {
                ui.onNodeWithText("操作栏布局").performClick()
                ui.onNodeWithText("拼接相邻半页").performScrollTo().performClick()
            }
            diskReader()
            ui.waitUntil(20_000) { ui.onAllNodesWithText("操作栏布局").fetchSemanticsNodes().isNotEmpty() }
            cursor()
            tools()
            ui.onNode(hasSetTextAction()).performTextReplacement("1")
            ui.onNodeWithText("前一页在右").performClick()
            ui.onNodeWithText("保存拼接").performClick()
            val spread = ui.onNodeWithContentDescription("1-right.png")
            fun diskFrame() {
                ui.waitUntil(20_000) {
                    if (ui.onAllNodesWithContentDescription("1-right.png").fetchSemanticsNodes().size != 1) return@waitUntil false
                    val pixels = spread.captureToImage().toPixelMap()
                    pixels[pixels.width / 4, pixels.height / 2].toArgb() == scans[1].left &&
                        pixels[3 * pixels.width / 4, pixels.height / 2].toArgb() == scans[0].left
                }
                cursor()
            }
            diskFrame()
            ui.activityRule.scenario.recreate()
            diskReader()
            diskFrame()
            captureEvidence("disk-right")
            tools()
            ui.onNodeWithText("拆开两页").performScrollTo().performClick()
            ui.waitUntil("拆开后应看见原第 2 页", 15_000) {
                ui.onAllNodesWithContentDescription("0001.png").fetchSemanticsNodes().isNotEmpty()
            }
            cursor()
        } finally { loader.shutdown() }
    }

    @Test fun legacyOriginalRecoversPanoramaAndHonorsPageOverrides() {
        importAtlas(withOverrides = true)
        // Only this new UUID atlas is downgraded to the pre-inference manifest.
        val file = File(bookDir, "_info.json")
        val legacy = JSONObject(file.readText())
        legacy.remove("spread_version")
        legacy.getJSONArray("chapters").getJSONObject(0).put("double_pages", JSONArray().put(7))
        file.writeText(legacy.toString())
        assertManifest(8, listOf(2, 7))
        enter()
        frame(2, 1)
        turn(left = true)
        frame(3)
        turn(left = true)
        frame(5, 4)
        turn(left = true)
        frame(7, 6)
        turn(left = true)
        frame(8)
        progress(8)
    }

    private fun saveToDownloads(button: String, filename: String, success: String, chooseFolder: Boolean): ByteArray {
        ui.openMangaDetailTools()
        ui.onNodeWithText(button).assertExists()
        ui.onNodeWithText(button).performScrollTo().performClick()
        // DocumentsUI remembers the selected destination for the next save from this activity.
        if (chooseFolder) {
            ui.pickDocumentNode {
                it.className == "android.widget.ImageButton" && it.contentDescription?.toString() in
                    setOf("Show roots", "显示根目录", "显示根文件夹")
            }
            ui.pickDownloadsRoot()
        }
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
            it.text?.toString()?.lowercase() in setOf("save", "保存") }
        ui.waitUntil("保存 $filename", 30_000) {
            ui.onAllNodesWithText(success, substring = true).fetchSemanticsNodes().isNotEmpty()
        }
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val fd = automation.executeShellCommand("cat /sdcard/Download/$filename")
        return ParcelFileDescriptor.AutoCloseInputStream(fd).use { it.readBytes() }
    }

    private fun archiveMembers(bytes: ByteArray): Map<String, ByteArray> =
        ZipInputStream(bytes.inputStream()).use { zip ->
            buildMap {
                var entry = zip.nextEntry
                while (entry != null) {
                    if (!entry.isDirectory) assertNull("重复条目 ${entry.name}", put(entry.name, zip.readBytes()))
                    entry = zip.nextEntry
                }
            }
        }

    @Test fun detailSavesMarkedCbzAndUnmodifiedOriginalThroughDocumentsUi() {
        importAtlas(withOverrides = true)
        openDetail(landscape = false)
        val original = requireNotNull(ctx.contentResolver.openInputStream(requireNotNull(document))).use { it.readBytes() }
        val markedName = "$title-跨页标记版.cbz"
        val originalName = "$title.cbz"
        try {
            val marked = archiveMembers(saveToDownloads("导出跨页标记版 CBZ", markedName, "已导出跨页标记版 CBZ", chooseFolder = true))
            val input = archiveMembers(original)
            assertEquals(input.keys, marked.keys)
            for ((name, bytes) in input.filterKeys { it.endsWith(".png") }) {
                assertArrayEquals(name, bytes, marked.getValue(name))
            }
            val xml = DocumentBuilderFactory.newInstance().newDocumentBuilder()
                .parse(marked.getValue("ComicInfo.xml").inputStream())
            assertEquals("ComicInfo", xml.documentElement.tagName)
            val pages = xml.getElementsByTagName("Page")
            val tags = (0 until pages.length).map { pages.item(it) as Element }
                .associateBy { it.getAttribute("Image").toInt() }
            assertEquals(pages.length, tags.size)
            val positive = tags.filterValues { it.getAttribute("DoublePage").lowercase() in setOf("true", "1") }
            assertEquals(setOf(2, 7), positive.keys)
            assertTrue(tags.getValue(5).getAttribute("DoublePage").lowercase() in setOf("false", "0"))
            assertEquals("Advertisement", tags.getValue(6).getAttribute("Type"))
            assertArrayEquals(original, saveToDownloads("保存原 CBZ", originalName, "已导出 ", chooseFolder = false))
        } finally {
            Shell.run("rm -f /sdcard/Download/$markedName /sdcard/Download/$originalName")
        }
    }
}
