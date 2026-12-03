package com.webnovel.mobile

import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import kotlinx.coroutines.CompletableDeferred
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

/** Exercise the production dialog with isolated responses. No service, SAF, or library writes. */
class EpubPreviewCheckUiTest {
    @get:Rule val rule = createComposeRule()
    private val revision = "a".repeat(64)
    private val original = "https://example.invalid/章?id=4&v=%2B"
    private val chapter = """{"source_index":4,"export_index":2,"name":"雨夜","heading":"第2章 雨夜","chapter_url":"$original"}"""
    private val preview = """{"ok":true,"clean":true,"omit_promotions":true,"vertical":false,"revision":"$revision",
        "exported_count":2,"chapters":[{"heading":"第1章 雨夜","source_index":3},$chapter],
        "omitted_count":1,"omitted":[{"name":"推书","source_index":2}],"missing_count":1,"missing":[{"source_index":1}]}"""
    private var opened: Pair<Int, String>? = null

    private fun mount(check: suspend () -> HttpText) {
        rule.setContent {
            MaterialTheme {
                var visible by remember { mutableStateOf(true) }
                if (visible) ReaderEditionDialog(
                    bookKey = "fixture",
                    get = { path ->
                        assertEquals("/api/books/fixture/epub/preview?clean=1&omit_promotions=1&vertical=0&keep_missing=0", path)
                        HttpText(200, preview)
                    },
                    fetchEpubCover = { error("成品检查不应下载封面") },
                    checkEpub = { options, checkedRevision ->
                        assertEquals("clean=1&omit_promotions=1&vertical=0&keep_missing=0", options)
                        assertEquals(revision, checkedRevision)
                        check()
                    },
                    onClose = { visible = false },
                    onOpenChapter = { index, url -> opened = index to url },
                    onExport = { _, _ -> error("检查不能启动保存") },
                ) else Button(onClick = { visible = true }) { Text("重开导出") }
            }
        }
    }

    private fun generate() {
        rule.onNodeWithTag("reader_edition_format_epub").performScrollTo().performClick()
        rule.onNodeWithTag("reader_edition_omit").performScrollTo().performClick()
        rule.onNodeWithTag("reader_edition_confirm").performClick()
        rule.onNodeWithTag("reader_edition_check").performScrollTo().performClick()
    }

    @Test fun issueOpensSkippedChapterBySourceIndexAndUrl() {
        val issue = """{"source_index":4,"name":"雨夜","chapter_url":"$original","message":"chapter-2.xhtml 引用 lost.png"}"""
        mount { HttpText(200, """{"ok":true,"passed":false,"revision":"$revision","chapter_count":2,"issues":[$issue],"chapters":[]}""") }
        generate()
        rule.onNodeWithTag("reader_edition_confirm").assertIsNotEnabled()
        rule.onNodeWithTag("reader_edition_preview_list").performScrollToNode(hasTestTag("reader_edition_open_4"))
        rule.onNodeWithTag("reader_edition_open_4").performClick()
        rule.runOnIdle { assertEquals(4 to original, opened) }
    }

    @Test fun passedInspectionIsDiscardedWhenSwitchingToTxt() {
        val first = """{"source_index":3,"name":"雨夜","heading":"第1章 雨夜","chapter_url":"local://first"}"""
        mount { HttpText(200, """{"ok":true,"passed":true,"revision":"$revision","chapter_count":2,"issues":[],"chapters":[$first,$chapter]}""") }
        generate()
        rule.onNodeWithTag("reader_edition_confirm").assertIsEnabled()
        rule.onNodeWithTag("reader_edition_preview_list").performScrollToNode(hasTestTag("reader_edition_open_4"))
        rule.onNodeWithTag("reader_edition_preview_list").performScrollToNode(hasTestTag("reader_edition_format_txt"))
        rule.onNodeWithTag("reader_edition_format_txt").performClick()
        rule.onNodeWithTag("reader_edition_check").assertDoesNotExist()
        rule.onNodeWithTag("reader_edition_open_4").assertDoesNotExist()
        rule.onNodeWithText("生成预览").assertExists()
    }

    @Test fun cancelPendingCheckAndRejectChangedRevisionAfterReopen() {
        val pending = CompletableDeferred<HttpText>()
        val cancelled = CompletableDeferred<Unit>()
        var calls = 0
        mount {
            calls++
            if (calls == 1) {
                try { pending.await() } finally { cancelled.complete(Unit) }
            } else HttpText(409, """{"error":"检查期间书籍已变化，请重新预览"}""")
        }
        generate()
        rule.onNodeWithTag("reader_edition_check").assertIsNotEnabled()
        rule.onNodeWithTag("reader_edition_confirm").assertIsNotEnabled()
        rule.onNodeWithTag("reader_edition_cancel").performClick()
        rule.runOnIdle { assertTrue(cancelled.isCompleted) }
        rule.onNodeWithText("重开导出").performClick()
        generate()
        rule.onNodeWithText("生成预览").assertExists()
        rule.onNodeWithText("保存阅读版").assertDoesNotExist()
        rule.runOnIdle { assertEquals(2, calls) }
    }
}
