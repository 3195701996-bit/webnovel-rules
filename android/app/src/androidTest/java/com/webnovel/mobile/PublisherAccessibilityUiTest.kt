package com.webnovel.mobile

import android.net.Uri
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class PublisherAccessibilityUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    @Test fun importedDeclarationIsVisibleBeforeReading() = checkImportedDetail(
        """<meta property="schema:accessibilitySummary">复杂图表另有文字描述。</meta>
           <meta property="schema:accessibilityFeature">extendedDescriptions</meta>""",
        listOf("复杂图表另有文字描述。", "声明特性：详细描述", "本机尚未验证这些声明。"),
    )

    @Test fun importedBookWithoutDeclarationsShowsMissingInformation() =
        checkImportedDetail("", listOf("未提供信息"))

    private fun checkImportedDetail(metadata: String, expected: List<String>) = runBlocking {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val context = rule.activity.applicationContext
        val gateway = EngineGateway(context)
        val original = File.createTempFile("a11y-", ".epub", context.cacheDir)
        var imported: File? = null
        try {
            ZipOutputStream(original.outputStream()).use { zip ->
                fun entry(name: String, text: String) {
                    zip.putNextEntry(ZipEntry(name))
                    zip.write(text.toByteArray())
                    zip.closeEntry()
                }
                entry("META-INF/container.xml", """<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>""")
                entry("book.opf", """<package xmlns="http://www.idpf.org/2007/opf" version="3.0">
                    <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>${original.name}</dc:title>$metadata</metadata>
                    <manifest><item id="c" href="c.xhtml" media-type="application/xhtml+xml"/></manifest>
                    <spine><itemref idref="c"/></spine></package>""")
                entry("c.xhtml", "<html><body><p>正文</p></body></html>")
            }
            val endpoint = (gateway.connect() as EngineState.Ready).endpoint
            val result = uploadDocument(context, endpoint, Uri.fromFile(original), "/api/books/import?filename=a11y.epub")
            assertTrue(result.getBoolean("created"))
            val key = result.getString("key")
            imported = File(context.filesDir, "runtime/books/$key")
            rule.activityRule.scenario.onActivity { activity -> activity.setContent {
                MaterialTheme { BookDetailScreen(gateway, endpoint, key, {}, { _, _, _ -> error("测试无需开书") }) }
            } }
            val heading = "无障碍信息（出版者声明）"
            rule.waitUntil(30_000) { rule.onAllNodesWithText(heading).fetchSemanticsNodes().isNotEmpty() }
            for (text in listOf(heading) + expected) rule.onNodeWithText(text).assertIsDisplayed()
            if (metadata.isBlank()) rule.onNodeWithText("本机尚未验证这些声明。").assertDoesNotExist()
            else rule.onNodeWithText("未提供信息").assertDoesNotExist()
        } finally {
            gateway.close()
            original.delete()
            imported?.deleteRecursively()
        }
    }
}
