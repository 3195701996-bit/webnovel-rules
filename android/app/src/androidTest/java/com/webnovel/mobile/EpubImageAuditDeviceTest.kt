package com.webnovel.mobile

import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.*
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID

class EpubImageAuditDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    @Test fun offlineReportOpensOnlyTheChapterWithTheChart() {
        val inst = InstrumentationRegistry.getInstrumentation()
        val ctx = inst.targetContext
        val key = "accessibility156-" + UUID.randomUUID()
        val library = File(OfflineStore.runtimeDir(ctx), "books/$key")
        check(!library.exists())
        val gateway = EngineGateway(ctx)
        try {
            val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
            val py = Python.getInstance()
            val fixture = py.getModule("types").callAttr("ModuleType", "harbor156")
            val code = inst.context.assets.open("epub_accessibility/harbor.py").bufferedReader().use { it.readText() }
            py.getModule("builtins").callAttr("exec", code, fixture.get("__dict__"))
            fixture.callAttr("seed", library.absolutePath)
            ui.setContent {
                MaterialTheme {
                    var selected by remember { mutableStateOf<Pair<Int, String>?>(null) }
                    val location = selected
                    if (location == null) {
                        BookDetailScreen(gateway, ep, key, {}, { index, _, url -> selected = index to url },
                            localCatalog = true)
                    } else {
                        NovelReaderScreen(gateway, ep, key, location.first, 0, {}, startUrl = location.second,
                            localCatalog = true)
                    }
                }
            }
            ui.novelTool(hasTestTag("reader_edition_button")).performClick()
            val list = ui.onNodeWithTag("reader_edition_preview_list")
            fun tap(matcher: SemanticsMatcher) {
                list.performScrollToNode(matcher)
                ui.onNode(matcher).performClick()
            }
            tap(hasTestTag("reader_edition_format_epub"))
            ui.onNodeWithTag("reader_edition_confirm").performClick()
            ui.waitUntil(20000) {
                ui.onAllNodesWithText("保存阅读版").fetchSemanticsNodes().isNotEmpty()
            }
            tap(hasTestTag("reader_edition_check"))
            ui.waitUntil(30000) {
                runCatching { list.performScrollToNode(hasText("查看告警（1）")) }.isSuccess
            }
            tap(hasText("查看告警（1）"))
            tap(hasTestTag("reader_edition_audit_open_1"))
            ui.waitUntil(30000) {
                ui.onAllNodes(hasText("须核对潮位图的文字说明。", substring = true))
                    .fetchSemanticsNodes().isNotEmpty()
            }
            assertTrue(File(library, "_state.json").isFile)
        } finally {
            ui.activityRule.scenario.close()
            gateway.close()
            library.deleteRecursively()
        }
    }
}
