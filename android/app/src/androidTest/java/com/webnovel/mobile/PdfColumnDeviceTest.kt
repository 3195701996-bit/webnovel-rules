package com.webnovel.mobile

import android.content.ContentValues
import android.graphics.Bitmap
import android.graphics.Color
import android.provider.MediaStore
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import java.io.File

class PdfColumnDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            val name = Shell.run("getprop ro.boot.qemu.avd_name").trim().ifEmpty {
                Shell.run("getprop ro.kernel.qemu.avd_name").trim()
            }
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".pdfqa") &&
                name in setOf("ReaderPdf151", "ReaderPdf154Api24"))
        }
    }
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val names = listOf("左上", "左下", "右上", "右下")
    private val colors = listOf("d6eaf4", "f2d8b9", "c5e8cc", "ecd0df", "d6cffa", "b6e7df", "f6e6ac", "cbd7eb")

    private fun imageOf(tag: String): androidx.compose.ui.graphics.PixelMap {
        val node = ui.onNodeWithTag(tag)
        if (android.os.Build.VERSION.SDK_INT >= 26) return node.captureToImage().toPixelMap()
        ui.waitForIdle()
        val area = node.fetchSemanticsNode().boundsInWindow
        val screen = inst.uiAutomation.takeScreenshot()
        val crop = Bitmap.createBitmap(screen, area.left.toInt(), area.top.toInt(), area.width.toInt(), area.height.toInt())
        return crop.asImageBitmap().toPixelMap()
    }

    // PixelCopy and IME resizing can expose a frame before the final page transform settles.
    private fun assertRendered(assertion: () -> Unit) {
        val deadline = android.os.SystemClock.uptimeMillis() + 5_000
        while (true) {
            try { return assertion() } catch (failure: AssertionError) {
                if (android.os.SystemClock.uptimeMillis() >= deadline) throw failure
                android.os.SystemClock.sleep(80)
            }
        }
    }

    private fun pixel(x: Double, y: Double, expected: String) = assertRendered {
        val pixels = imageOf("pdf_page")
        val w = minOf(pixels.width.toDouble(), pixels.height * 2.0 / 3)
        val h = w * 1.5
        val p = pixels[((pixels.width - w)/2 + w*x).toInt(), ((pixels.height-h)/2 + h*y).toInt()].toArgb()
        assertEquals(Color.parseColor("#$expected"), p)
    }

    private fun showTools() {
        ui.waitUntil(30_000) { ui.onAllNodesWithTag("pdf_controls_toggle").fetchSemanticsNodes().isNotEmpty() }
        if (ui.onAllNodesWithText("查找文字").fetchSemanticsNodes().isEmpty())
            ui.onNodeWithTag("pdf_controls_toggle").performClick()
    }

    private fun quadrant(n: Int) {
        showTools()
        val label = "第 ${n / 4 + 1} / 2 页 · ${names[n % 4]}"
        ui.waitUntil(label, 30_000) { ui.onAllNodesWithText(label).fetchSemanticsNodes().isNotEmpty() }
        pixel(.5, .70, colors[n])
    }

    private fun capture(name: String) {
        File(ctx.cacheDir, "pdf151-$name.png").outputStream().use {
            inst.uiAutomation.takeScreenshot().compress(Bitmap.CompressFormat.PNG, 100, it)
        }
    }

    private fun openFixture(asset: String, nameHint: String, pages: Int): String {
        assertEquals("1", Shell.run("settings get global airplane_mode_on").trim())
        val resolver = ctx.contentResolver
        val bytes = inst.context.assets.open(asset).use { it.readBytes() }
        val digest = java.security.MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
        fun importedTitle(): String = org.json.JSONObject(
            File(OfflineStore.runtimeDir(ctx), "books/local_pdf_$digest/_state.json").readText()
        ).getJSONObject("book").getString("name")
        // Each scenario starts at page one. Reimporting identical bytes deliberately
        // retains progress in production, even when the fixture has a different filename.
        ctx.getSharedPreferences("pdf_positions", 0).edit().remove("local_pdf_$digest").commit()
        if (android.os.Build.VERSION.SDK_INT < 29) {
            // Prepare a downloaded book via the production importer, then open its actual shelf card.
            val source = File(ctx.cacheDir, nameHint)
            source.writeBytes(bytes)
            try {
                kotlinx.coroutines.runBlocking {
                    val endpoint = (EngineGateway(ctx).connect() as EngineState.Ready).endpoint
                    importNamedDocument(ctx, endpoint, android.net.Uri.fromFile(source), nameHint)
                }
            } finally { source.delete() }
            ui.activityRule.scenario.recreate()
            ui.openCachedShelf()
            val title = importedTitle()
            ui.onNodeWithTag("shelf_cached_list").performScrollToNode(hasText(title))
            ui.onNodeWithText(title).performClick()
            showTools()
            ui.waitUntil(35_000) { ui.onAllNodesWithText("第 1 / $pages 页 · 整页").fetchSemanticsNodes().isNotEmpty() }
            return importedTitle() + ".pdf"
        }
        val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            val uniqueName = "${nameHint.substringBeforeLast('.')}-${System.nanoTime()}.pdf"
            put(MediaStore.MediaColumns.DISPLAY_NAME, uniqueName)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
            put(MediaStore.MediaColumns.MIME_TYPE, "application/pdf")
        }))
        resolver.openOutputStream(uri)!!.use { it.write(bytes) }
        assertEquals(1, resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null))
        val name = resolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)!!.use {
            assertTrue(it.moveToFirst()); it.getString(0)
        }
        try {
            ui.waitUntil(50_000) { ui.onAllNodesWithTag("nav_shelf").fetchSemanticsNodes().isNotEmpty() }
            ui.onNodeWithTag("nav_shelf").performClick()
            val label = "导入 TXT、EPUB 或 CBZ / CBR、PDF"
            ui.waitUntil(30_000) { ui.onAllNodesWithText(label).fetchSemanticsNodes().isNotEmpty() ||
                ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty() }
            if (ui.onAllNodesWithText(label).fetchSemanticsNodes().isEmpty()) ui.onNodeWithText("已缓存").performClick()
            ui.onNodeWithText(label).performScrollTo().performClick()
            ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots","显示根目录","显示根文件夹") }
            ui.pickDownloadsRoot()
            ui.pickDocumentNode { it.text?.toString() == name }
            showTools()
            ui.waitUntil(35_000) { ui.onAllNodesWithText("第 1 / $pages 页 · 整页").fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
            assertArrayEquals(bytes, resolver.openInputStream(uri)!!.use { it.readBytes() })
            return importedTitle() + ".pdf"
        } finally { resolver.delete(uri, null, null) }
    }

    @Test fun openFromPickerFollowColumnsInspectChartAndReopen() {
        val name = openFixture("pdf151/two-columns.pdf", "pdf151-estuary.pdf", 2)
        ui.onNodeWithText("双栏阅读").performClick()
        quadrant(0)
        ui.onNodeWithText("上一步").assertIsNotEnabled()
        for (n in 1..7) { ui.onNodeWithText("下一步").performClick(); quadrant(n) }
        ui.onNodeWithText("下一步").assertIsNotEnabled()
        for (n in 6 downTo 2) { ui.onNodeWithText("上一步").performClick(); quadrant(n) }
        ui.onNodeWithText("查看整页").performClick()
        pixel(.12, .545, "176b72"); pixel(.88, .545, "176b72")
        for ((x, y) in listOf(.25 to 295, .5 to 288, .75 to 292)) pixel(x, 1 - y/600.0, "ffd15c")
        pixel(.25, .85, colors[1]); pixel(.75, .85, colors[3])
        capture("whole")
        ui.onNodeWithText("下一步").assertIsNotEnabled()
        ui.onNodeWithText("返回原栏").performClick()
        quadrant(2)
        capture("column")
        ui.onNodeWithText("返回书架").performClick()
        ui.waitUntil(30_000) {
            ui.onAllNodesWithTag("shelf_cached_list").fetchSemanticsNodes().isNotEmpty() ||
                ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty()
        }
        if (ui.onAllNodesWithTag("shelf_cached_list").fetchSemanticsNodes().isEmpty())
            ui.onNodeWithText("已缓存").performClick()
        ui.onNodeWithTag("shelf_cached_list").performScrollToNode(hasText(name.substringBeforeLast('.')))
        ui.onNodeWithText(name.substringBeforeLast('.')).performClick()
        quadrant(2)
        ui.activityRule.scenario.recreate()
        quadrant(2)
    }

    @Test fun centerControlsAreSmallHideAfterIdleAndKeepEdgePageTurnsImmersive() {
        openFixture("pdf151/two-columns.pdf", "pdf151-immersive.pdf", 2)
        ui.onNodeWithTag("pdf_page").performTouchInput { click(center) }
        ui.onNodeWithText("查找文字").assertDoesNotExist()
        ui.onNodeWithTag("pdf_page").performTouchInput {
            click(androidx.compose.ui.geometry.Offset(width * .5f, height * .4f))
        }
        ui.onNodeWithText("查找文字").assertDoesNotExist()
        ui.onNodeWithTag("pdf_page").performTouchInput { click(center) }
        ui.onNodeWithText("查找文字").assertIsDisplayed()
        ui.onNodeWithTag("pdf_progress").assertIsDisplayed()
        ui.waitUntil("空闲后隐藏阅读工具", 6500) {
            ui.onAllNodesWithText("查找文字").fetchSemanticsNodes().isEmpty()
        }
        ui.onNodeWithTag("pdf_page").performTouchInput {
            click(androidx.compose.ui.geometry.Offset(width * .9f, height * .5f))
        }
        ui.waitUntil("第二张原页已完成绘制", 20_000) {
            runCatching { pixel(.03, .03, colors[4]) }.isSuccess
        }
        ui.onNodeWithText("查找文字").assertDoesNotExist()
        capture("immersive")
        showTools()
        ui.onNodeWithText("第 2 / 2 页 · 整页").assertIsDisplayed()
        ui.onNodeWithText("双栏阅读").performClick()
        quadrant(4)
    }

    @Test fun missingOriginalKeepsSavedCursorAndRetryButtonRestoresTheActualPage() {
        openFixture("pdf151/two-columns.pdf", "pdf151-retry.pdf", 2)
        val bytes = inst.context.assets.open("pdf151/two-columns.pdf").use { it.readBytes() }
        val sha = java.security.MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
        val key = "local_pdf_$sha"
        val file = File(OfflineStore.runtimeDir(ctx), "books/$key/original.pdf")
        val saved = File(ctx.cacheDir, "pdf151-preserved.pdf")
        val prefs = ctx.getSharedPreferences("pdf_positions", 0)
        val position = prefs.getString(key, null)
        assertTrue(position?.startsWith("1,") == true)
        assertTrue(file.renameTo(saved))
        try {
            ui.onNodeWithText("下一步").performClick()
            ui.waitUntil(20_000) { ui.onAllNodesWithText("第 2 页无法显示").fetchSemanticsNodes().isNotEmpty() }
            ui.onNodeWithTag("pdf_controls_toggle").assertDoesNotExist()
            ui.onNodeWithText("返回书架").assertIsDisplayed()
            ui.onNodeWithText("重新读取").assertIsDisplayed()
            assertEquals(position, prefs.getString(key, null))
            capture("failed")
            assertTrue(saved.renameTo(file))
            ui.onNodeWithText("重新读取").performClick()
            showTools()
            ui.waitUntil("重新读取后的第二页", 20_000) {
                runCatching { pixel(.03, .03, colors[4]) }.isSuccess
            }
            ui.onNodeWithText("第 2 / 2 页 · 整页").assertIsDisplayed()
            assertTrue(prefs.getString(key, "")!!.startsWith("2,"))
            assertArrayEquals(bytes, file.readBytes())
            ui.activityRule.scenario.recreate()
            showTools()
            ui.onNodeWithText("第 2 / 2 页 · 整页").assertIsDisplayed()
            assertArrayEquals(bytes, file.readBytes())
        } finally {
            if (saved.exists()) assertTrue(saved.renameTo(file))
        }
    }

    @Test fun seekPhysicalPageResetsColumnAndSurvivesReaderRecreation() {
        openFixture("pdf151/two-columns.pdf", "pdf151-seek.pdf", 2)
        ui.onNodeWithText("双栏阅读").performClick()
        quadrant(0)
        ui.onNodeWithTag("pdf_progress").performSemanticsAction(
            androidx.compose.ui.semantics.SemanticsActions.SetProgress
        ) { it(1f) }
        val last = "第 2 / 2 页 · 左上"
        ui.waitUntil(20_000) { ui.onAllNodesWithText(last).fetchSemanticsNodes().isNotEmpty() }
        quadrant(4)
        ui.onNodeWithTag("pdf_progress").assertIsEnabled()
        ui.activityRule.scenario.recreate()
        quadrant(4)
        ui.onNodeWithTag("pdf_progress").performTouchInput { click(androidx.compose.ui.geometry.Offset(width * .2f, height / 2f)) }
        quadrant(0)
        ui.onNodeWithTag("pdf_progress").performTouchInput {
            swipe(androidx.compose.ui.geometry.Offset(width * .2f, height / 2f),
                androidx.compose.ui.geometry.Offset(width * .8f, height / 2f), 500)
        }
        quadrant(4)
        capture("progress")
    }

    private fun search(term: String) {
        ui.onNode(hasSetTextAction()).performTextReplacement(term)
        ui.onNodeWithText("查找").performClick()
    }

    private fun original(asset: String) {
        val bytes = inst.context.assets.open("pdf154/$asset").use { it.readBytes() }
        val sha = java.security.MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
        assertArrayEquals(bytes, File(OfflineStore.runtimeDir(ctx), "books/local_pdf_$sha/original.pdf").readBytes())
    }

    private fun highlight(page: Int, bounds: List<Double>) = assertRendered {
        ui.waitUntil("原页位图", 20_000) { ui.onAllNodesWithTag("pdf_hit_page").fetchSemanticsNodes().isNotEmpty() }
        val pixels = imageOf("pdf_hit_page")
        val ratio = if (page == 1) 360.0 / 460 else 460.0 / 360
        // Measure the visible paper in this captured frame, including display/IME insets.
        fun paper(x: Int, y: Int) = pixels[x, y].toArgb() == Color.WHITE
        val left = ((0 until pixels.width).firstOrNull { paper(it, pixels.height/2) }
            ?: throw AssertionError("原页纸面尚未绘制")).toDouble()
        val right = (0 until pixels.width).last { paper(it, pixels.height/2) } + 1
        val top = (0 until pixels.height).first { paper(pixels.width/2, it) }.toDouble()
        val bottom = (0 until pixels.height).last { paper(pixels.width/2, it) } + 1
        val w = right - left
        val h = bottom - top
        assertEquals("原件纸幅", ratio, w/h, .012)
        var minX = pixels.width
        var minY = pixels.height
        var maxX = 0
        var maxY = 0
        var ink = 0
        for (y in 0 until pixels.height step 2) for (x in 0 until pixels.width step 2) {
            val rgb = pixels[x, y].toArgb()
            val r = Color.red(rgb); val g = Color.green(rgb); val b = Color.blue(rgb)
            if (r > 220 && g in 156..243 && b < 215 && r-g > 19) {
                minX = minOf(minX,x); minY = minOf(minY,y)
                maxX = maxOf(maxX,x); maxY = maxOf(maxY,y)
            }
            if (r in 81..179 && g in 41..124 && b < 35 &&
                (x-left)/w in bounds[0]+.004..bounds[2]-.004 &&
                (y-top)/h in bounds[1]+.004..bounds[3]-.004) ink++
        }
        assertTrue("文字笔画应在高亮内", ink > 3)
        listOf((minX-left)/w, (minY-top)/h, (maxX-left)/w, (maxY-top)/h).forEachIndexed { i, v ->
            assertEquals("第 $page 页边界 $i", bounds[i], v, .012)
        }
    }

    @Test fun searchPhysicalTextCopyAndReturnToColumn() {
        openFixture("pdf154/survey.pdf", "survey-search.pdf", 3)
        ui.onNodeWithText("双栏阅读").performClick()
        repeat(2) { ui.onNodeWithText("下一步").performClick() }
        val start = "第 1 / 3 页 · 右上"
        ui.onNodeWithText(start).assertIsDisplayed()
        ui.onNodeWithText("查找文字").performClick()
        search("survey mark")
        ui.waitUntil(40_000) { ui.onAllNodesWithTag("pdf_hit_3").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithText("此页不可检索", substring = true).assertTextContains("第 3 页", substring = true)
        ui.onNodeWithTag("pdf_hit_0").performClick()
        val boxes = listOf(listOf(.177,.150,.395,.180), listOf(.630,.572,.848,.602),
            listOf(.820,.177,.850,.395), listOf(.398,.630,.428,.848))
        boxes.forEachIndexed { i, box ->
            val page = i / 2 + 1
            ui.onNodeWithText("第 $page 页 · 第 ${i+1} 处").assertIsDisplayed()
            highlight(page, box)
            if (i == 2) capture("154-rotated")
            if (i < 3) ui.onNodeWithText("下一处").performClick()
        }
        ui.onNodeWithText("复制命中文字").performClick()
        ui.runOnUiThread {
            val clipboard = ctx.getSystemService(android.content.ClipboardManager::class.java)
            assertEquals("Survey mark", clipboard.primaryClip!!.getItemAt(0).text.toString())
        }
        ui.onNodeWithText("结果列表").performClick()
        search("潮位复测")
        ui.waitUntil(20_000) { ui.onAllNodesWithTag("pdf_hit_1").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag("pdf_hit_1").performClick()
        ui.onNodeWithText("潮位复测").assertIsDisplayed()
        ui.onNodeWithText("返回阅读位置").performClick()
        ui.onNodeWithText(start).assertIsDisplayed()
        ui.activityRule.scenario.recreate()
        showTools()
        ui.waitUntil(30_000) { ui.onAllNodesWithText(start).fetchSemanticsNodes().isNotEmpty() }
        original("survey.pdf")
    }

    @Test fun scannedPageReportsMissingText() {
        openFixture("pdf154/scan.pdf", "survey-scan.pdf", 1)
        ui.onNodeWithText("查找文字").performClick()
        search("Survey mark")
        ui.waitUntil(40_000) { ui.onAllNodesWithText("文档没有可检索的文字层").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithText("此页不可检索", substring = true).assertIsDisplayed()
        ui.onNodeWithTag("pdf_hit_0").assertDoesNotExist()
        original("scan.pdf")
    }
}
