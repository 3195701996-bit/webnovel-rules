package com.webnovel.mobile

import android.content.ContentValues
import android.graphics.Bitmap
import android.net.Uri
import android.provider.MediaStore
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import java.io.File

class ReadestExchangeUiTest {
    companion object {
        @JvmStatic @BeforeClass fun dedicatedLibrary() {
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".exchangeqa"))
            assumeTrue(Shell.run("getprop ro.boot.qemu.avd_name").trim() == "Reader155Exchange")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val quotes = listOf("brass gauge beside the pier.\nTwo surveyors signed",
        "blue line on the piling.\nThe relief crew repeated")
    private val colors = listOf(AnnotationColor.Yellow, AnnotationColor.Blue)

    private fun wait(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 30_000) {
            ui.onAllNodes(matcher).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onAllNodes(matcher).onFirst()
    }
    private fun click(text: String) = wait(hasText(text) and hasClickAction() and isEnabled()).performClick()

    private fun downloads() {
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        ui.pickDownloadsRoot()
    }

    @Test fun exchangeViaSystemPickerThenJumpToExactColoredSpans() {
        val target = ui.activity.applicationContext
        val assets = InstrumentationRegistry.getInstrumentation().context.assets
        val epub = File(target.cacheDir, "estuary.epub")
        assets.open("exchange155/estuary.epub").use { epub.writeBytes(it.readBytes()) }
        val returned = checkNotNull(target.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.Downloads.DISPLAY_NAME, "Readest-return-155.json")
            put(MediaStore.Downloads.MIME_TYPE, "application/json")
        }))
        val name = target.contentResolver.query(returned, arrayOf(MediaStore.Downloads.DISPLAY_NAME), null, null, null)!!.use {
            it.moveToFirst(); it.getString(0)
        }
        assets.open("exchange155/android-readest-return.json").use { input ->
            target.contentResolver.openOutputStream(returned)!!.use { output -> input.copyTo(output) }
        }
        val gateway = EngineGateway(target)
        try {
            val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            val key = (runBlocking { importNamedDocument(target, ep, Uri.fromFile(epub), epub.name) } as Dest.Detail).key
            val api = AnnotationApi(gateway, ep.port, key)
            val chapters = (1..2).map { runBlocking {
                EngineData.chapter(gateway.httpText(ep.port, bookPath(key, "/chapter/$it")).body)!!
            } }
            runBlocking {
                api.list().forEach { api.delete(it) }
                chapters.forEachIndexed { i, chapter ->
                    val text = AnnotationText(chapter)
                    val offset = text.text.indexOf(quotes[i])
                    api.create(chapter, text.selection(offset, offset + quotes[i].length)!!,
                        colors[i], "Private payroll observation")
                }
            }
            ui.activityRule.scenario.recreate()
            val shelf = hasText("书架")
            // The reader reopens the active book on a subsequent cold launch.
            wait(shelf or hasTestTag("novel_chapter_body"))
            if (ui.onAllNodes(shelf).fetchSemanticsNodes().isEmpty()) {
                Shell.run("input keyevent KEYCODE_BACK")
                wait(shelf)
            }
            ui.openCachedNovel("Estuary exchange")
            ui.novelTool(hasTestTag("detail_note_export")).performClick()
            click("Readest 批注交换")
            wait(hasText("附上我的想法") and hasClickAction()).assertIsOff()
            quotes.forEach { click(it) }
            Shell.run("rm -f /sdcard/Download/readest-annotations.json")
            click("导出所选划线 JSON")
            downloads()
            ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("save", "保存") }
            wait(hasText("已保存 Readest 划线文件", substring = true))
            val raw = Shell.run("cat /sdcard/Download/readest-annotations.json")
            assertFalse(raw.contains("Private payroll observation"))
            val outbound = JSONObject(raw).getJSONArray("annotations")
            assertEquals(2, outbound.length())
            val external = JSONObject(assets.open("exchange155/android-readest-return.json").bufferedReader().use { it.readText() })
                .getJSONArray("annotations")
            for (i in 0..1) for (field in listOf("text", "color", "cfi", "note"))
                assertEquals(field, external.getJSONObject(i).getString(field), outbound.getJSONObject(i).getString(field))
            fun pickReturn() {
                click("导入 Readest JSON")
                downloads()
                ui.pickDocumentNode { it.text?.toString() == name }
            }
            pickReturn()
            quotes.forEach { wait(hasText("已有相同划线", substring = true) and hasText(it, substring = true)) }
            runBlocking { api.list().forEach { assertEquals("Private payroll observation", it.note); api.delete(it) } }
            pickReturn()
            quotes.forEach { wait(hasText("原位置已核对", substring = true) and hasText(it, substring = true)) }
            click("确认导入已定位划线")
            wait(hasText("已导入 2 条划线"))
            click("返回笔记")
            click("返回")
            ui.closeNovelTools()
            ui.novelInfoNode((hasText("开始阅读") or hasText("继续阅读", substring = true)) and hasClickAction()).performClick()
            for (i in 0..1) {
                click("书签/查找")
                click("本书笔记")
                wait(hasText(quotes[i]))
                ui.onAllNodesWithText("回到原文")[i].performClick()
                for (part in quotes[i].split('\n')) {
                    val rendered = wait(hasText(part, substring = true) and hasAnyAncestor(hasTestTag("novel_chapter_body")))
                    ui.waitUntil("Imported highlight: $part", 15_000) {
                        val line = rendered.fetchSemanticsNode().config[SemanticsProperties.Text].single()
                        line.spanStyles.any { it.item.background == colors[i].ink && line.text.substring(it.start, it.end) == part }
                    }
                }
            }
            assertEquals(quotes, runBlocking { api.list().map { it.range.quote } })
            val screenshot = InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()
            File(target.cacheDir, "readest-highlight.png").outputStream().use {
                assertTrue(screenshot.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
            screenshot.recycle()
        } finally {
            gateway.close()
            target.contentResolver.delete(returned, null, null)
        }
    }
}
