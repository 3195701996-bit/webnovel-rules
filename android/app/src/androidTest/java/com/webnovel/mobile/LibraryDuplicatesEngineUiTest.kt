package com.webnovel.mobile

import android.net.Uri
import android.view.KeyEvent
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/** #075: MainActivity → Settings → Storage → whole-library comparison, using the embedded engine. */
@RunWith(AndroidJUnit4::class)
class LibraryDuplicatesEngineUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private lateinit var engine: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var survey: DuplicateSurveyFixture
    private val locations get() = ui.onNodeWithTag("library_duplicates_locations")

    @Before fun connect() {
        val ctx = ui.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1") {
            "Run whole-library comparison on the isolated QA emulator"
        }
        engine = EngineGateway(ctx)
        val state = runBlocking { engine.connect() }
        check(state is EngineState.Ready) { "Embedded engine failed to connect: $state" }
        ep = state.endpoint
        survey = DuplicateSurveyFixture(ctx)
    }

    @After fun cleanup() {
        try {
            ui.activityRule.scenario.close()
        } finally {
            if (::engine.isInitialized) engine.close()
            if (::survey.isInitialized) survey.close()
        }
    }

    private fun find(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(45_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(matcher)
    }

    private fun openComparison() {
        find(hasText("设置") and hasClickAction()).performClick()
        find(hasText("存储管理") and hasClickAction()).performScrollTo().performClick()
        val entry = hasTestTag("library_duplicates_entry")
        find(hasTestTag("storage_list")).performScrollToNode(entry)
        ui.onNode(entry).assert(hasText("全库文件核对")).performClick()
        find(hasTestTag("library_duplicates_pages")).assertIsSelected()
    }

    private fun done() {
        find(hasTestTag("library_duplicates_retry"))
        locations.performScrollToIndex(0)
        val status = hasTestTag("library_duplicates_status")
        locations.performScrollToNode(status)
        ui.onNode(status).assert(hasText("发现", substring = true))
    }

    /** Other tests may have left unrelated works on the QA shelf. Discover the group by its contents. */
    private fun selectGroup(title: String, count: Int) {
        done()
        while (true) {
            locations.performScrollToIndex(2) // first occurrence, below the scan options and status
            if (ui.onAllNodes(hasText(title) and hasAnyAncestor(hasTestTag("library_duplicates_locations")))
                    .fetchSemanticsNodes().isNotEmpty()) break
            ui.onNodeWithTag("library_duplicates_next").assertIsEnabled().performClick()
        }
        groupSize(count)
    }

    private fun groupSize(count: Int) {
        ui.onNodeWithText("组 · $count 处", substring = true).assertIsDisplayed()
    }

    private fun occurrenceAction(line: String, edition: String, action: String): SemanticsNodeInteraction {
        // The location's action must belong to the same card as BOTH the position and edition labels.
        val row = hasAnyDescendant(hasText(line)) and hasAnyDescendant(hasText(edition)) and
            hasAnyAncestor(hasTestTag("library_duplicates_locations"))
        val button = hasText(action) and hasClickAction() and hasAnyAncestor(row)
        locations.performScrollToNode(button)
        return ui.onNode(button).assertIsDisplayed()
    }

    private fun backToStorage() {
        ui.onNodeWithTag("library_duplicates_close").performClick()
        find(hasTestTag("storage_list")).performScrollToNode(hasTestTag("library_duplicates_entry"))
        ui.onNodeWithTag("library_duplicates_entry").assertIsDisplayed()
    }

    /** Inspect actual wire events independently of the production report parser and the UI. */
    private fun scan(kind: String, exact: ByteArray, near: ByteArray, files: Int, excluded: ByteArray? = null): List<JSONObject> {
        assertEquals("Controls must survive size bucketing", exact.size, near.size)
        assertEquals("Controls must differ by exactly one byte", 1, exact.indices.count { exact[it] != near[it] })
        val events = mutableListOf<JSONObject>()
        val code = runBlocking {
            engine.streamEvents(ep.port, "/api/library/duplicates?kind=$kind") { events.add(it) }
        }
        assertEquals(200, code)
        assertFalse("Empty SSE response", events.isEmpty())
        assertTrue("Unexpected error event: ${events.filter { it.optString("event") == "error" }}",
            events.none { it.getString("event") == "error" })
        assertTrue(events.any { it.getString("event") == "inventory" && it.getInt("files") >= 0 })
        assertTrue(events.any { it.getString("event") == "compare" && it.getInt("checked") in 0..it.getInt("total") })
        val done = events.last()
        assertEquals("done", done.getString("event"))
        assertTrue(done.getInt("files") >= files)
        assertTrue(done.getInt("hashed") in files..done.getInt("files"))
        assertTrue(done.getInt("skipped") >= 0)

        val matches = events.filter { it.getString("event") == "match" }
        val byDigest = matches.groupBy { it.getString("digest") }
        assertEquals(done.getInt("groups"), byDigest.size)
        excluded?.let { assertFalse("Results leaked across scan modes", DuplicateSurveyFixture.digest(it) in byDigest) }
        assertTrue(matches.all { it.getJSONArray("locations").length() in 1..40 })
        assertFalse("Near-equal file or repetition within one work was reported",
            byDigest.containsKey(DuplicateSurveyFixture.digest(near)))
        return byDigest.getValue(DuplicateSurveyFixture.digest(exact)).flatMap { event ->
            val rows = event.getJSONArray("locations")
            (0 until rows.length()).map { rows.getJSONObject(it) }
        }
    }

    @Test fun crossEditionPagesPreserveEveryChunkAndPreviewTheSelectedLocation() {
        survey.seedPlates()
        val before = survey.snapshot()
        val rows = scan("pages", survey.plate, survey.revisedPlate, 43)
        val expected = (1..40).map { survey.west to it } + (survey.east to 2)
        assertEquals(expected.size, rows.size)
        assertEquals(expected.map { (ed, page) -> listOf(ed.source, ed.chapter, ed.name, page.toString()) }.toSet(),
            rows.map { listOf(it.getString("source"), it.getString("chapter"), it.getString("name"), it.getInt("page").toString()) }.toSet())
        assertEquals(rows.size, rows.map { it.getString("image") }.distinct().size)
        for (row in rows) {
            assertEquals("manga", row.getString("kind"))
            assertEquals(survey.atlas, row.getString("title"))
            assertEquals(survey.id, row.getString("comic"))
            val image = Uri.parse(row.getString("image"))
            assertTrue("Preview must use a local relative image URL: $image",
                image.isRelative && image.authority == null && image.path.orEmpty().startsWith("/"))
        }

        openComparison()
        selectGroup(survey.atlas, 41)
        for ((edition, page) in listOf(survey.west to 40, survey.east to 2)) {
            val line = "${edition.name} · 第 $page 页（章节 ID ${edition.chapter}）"
            val identity = "来源 ${edition.source} · 漫画 ID ${edition.comic}"
            occurrenceAction(line, identity, "预览此页").performClick()
            find(hasText(line) and hasAnyAncestor(isDialog())).assertIsDisplayed()
            assertGaugeRendered()
            ui.onNodeWithText("关闭预览").performClick()
            occurrenceAction(line, identity, "打开作品").performClick()
            val detail = find(hasTestTag("manga_detail_list"))
            detail.performScrollToNode(hasText(edition.name))
            find(hasText(edition.name) and hasAnyAncestor(hasTestTag("manga_detail_list")))
                .assertIsDisplayed()
            InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(KeyEvent.KEYCODE_BACK)
            find(hasTestTag("library_duplicates_close"))
            groupSize(41)
        }
        ui.onNodeWithTag("library_duplicates_retry").performClick()
        selectGroup(survey.atlas, 41)
        backToStorage()
        assertEquals("Comparison or preview modified fixture files", before, survey.snapshot())
    }

    private fun assertGaugeRendered() {
        val image = find(hasTestTag("library_duplicates_image"))
        ui.waitUntil(20_000) {
            // The gauge has a red staff to the left of a blue staff. Search the middle scanline
            // so this also works when Coil letterboxes the plate on tall or wide emulators.
            val pixels = image.captureToImage().toPixelMap()
            var red = 0
            var blueAfterRed = 0
            for (x in 0 until pixels.width step 3) {
                val color = pixels[x, pixels.height / 2]
                if (color.red > .8f && color.green < .25f && color.blue < .25f) red++
                if (red >= 4 && color.blue > .8f && color.green < .25f && color.red < .25f) blueAfterRed++
            }
            blueAfterRed >= 4
        }
    }

    @Test fun wholeFilesDistinguishImportedAndCompiledEditionsAndReinventoryOnRetry() {
        runBlocking { survey.seedNotebooks(ep) }
        survey.seedPlates()
        val before = survey.snapshot()
        val rows = scan("originals", survey.notes, survey.revisedNotes, 4, excluded = survey.plate)
        assertEquals(3, rows.size)
        assertEquals(setOf(survey.importKey, survey.westKey, survey.eastKey), rows.map { it.getString("key") }.toSet())
        for (row in rows) {
            assertEquals("novel", row.getString("kind"))
            assertEquals(survey.title, row.getString("title"))
            if (row.getString("key") == survey.importKey) {
                assertEquals(survey.filename, row.getString("filename"))
            } else {
                assertEquals("compiled", row.getString("file_role"))
                assertEquals("book.txt", row.getString("filename"))
            }
        }
        openComparison()
        selectGroup(survey.atlas, 41)
        locations.performScrollToIndex(0)
        ui.onNodeWithTag("library_duplicates_originals").assert(hasText("整书文件")).performClick()
        selectGroup(survey.title, 3)
        val original = "导入原件 · ${survey.filename}"
        val compiled = "已生成 TXT · book.txt"
        for ((key, author) in listOf(survey.importKey to "佚名", survey.eastKey to "东岸记录员", survey.westKey to "西岸记录员")) {
            val position = if (key == survey.importKey) original else compiled
            occurrenceAction(position, "小说 ID $key", "打开作品").performClick()
            find(hasTestTag("book_detail_list"))
            find(hasText(author, substring = true) and hasAnyAncestor(hasTestTag("book_detail_list"))).assertIsDisplayed()
            InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(KeyEvent.KEYCODE_BACK)
            find(hasTestTag("library_duplicates_close"))
            groupSize(3)
        }
        assertEquals(before, survey.snapshot())

        // Only this fixture changes. An actual rescan must discover a fourth edition.
        survey.addArchiveCopy()
        val expanded = survey.snapshot()
        ui.onNodeWithTag("library_duplicates_retry").performClick()
        selectGroup(survey.title, 4)
        occurrenceAction(compiled, "小说 ID ${survey.archiveKey}", "打开作品").assertIsDisplayed()
        backToStorage()
        assertEquals("Rescan regenerated or removed a file", expanded, survey.snapshot())
    }
}
