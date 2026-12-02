package com.webnovel.mobile

import android.accessibilityservice.AccessibilityServiceInfo
import android.app.UiAutomation
import android.net.Uri
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.platform.app.InstrumentationRegistry
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.CRC32
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class PublicationNavigationEngineUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()

    @Test fun importedEpubPageAndBodymatterLandmarkReturnToPriorParagraph() {
        val ctx = rule.activity.applicationContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        val original = File.createTempFile("publication-nav-", ".epub", ctx.cacheDir)
        var createdBook: SelfTestBook? = null
        try {
            val title = NavigationEpub.write(original)
            val digest = MessageDigest.getInstance("SHA-256").digest(original.readBytes())
                .joinToString("") { "%02x".format(it) }
            val imported = runBlocking {
                val endpoint = (gateway.connect() as EngineState.Ready).endpoint
                uploadDocument(ctx, endpoint, Uri.fromFile(original), "/api/books/import?filename=navigation.epub")
            }
            assertTrue("本次导入应创建独立书籍", imported.getBoolean("created"))
            val key = imported.getString("key")
            assertEquals("只清理本次生成文件对应的书", "local_$digest", key)
            createdBook = SelfTestBook(key)

            rule.activityRule.scenario.recreate()
            rule.openCachedNovel(title)
            rule.novelInfoNode(hasText("开始阅读")).performClick()

            val origin = NavigationEpub.preface(18)
            waitForBody(NavigationEpub.preface(1))
            val body = rule.onNodeWithTag("novel_chapter_body")
            body.performScrollToIndex(18) // Item 0 is the chapter heading.
            val readingEdge = top(origin)
            body.performSemanticsAction(SemanticsActions.ScrollBy) { it(0f, with(rule.density) { 5f * density }) }
            val clippedOrigin = top(origin)
            assertTrue("返程起点应是部分可见的段落", clippedOrigin < readingEdge - 2f)

            fun roundTrip(section: String, entry: String, target: String) {
                click("目录")
                click(section)
                click(entry)
                waitForBody(target)
                assertEquals("目的段落应在阅读边缘", readingEdge, top(target), 1.5f)
                if (section == "纸书页码") {
                    body.performScrollToIndex(25)
                    waitForBody(NavigationEpub.observation(25))
                    waitForBody(NavigationEpub.observation(28))
                    val before = top(NavigationEpub.observation(25))
                    assertAnnouncement(NavigationEpub.observation(28), "观测结果，纸书第 42 页，第 28 段")
                    assertEquals(before, top(NavigationEpub.observation(25)), .1f)
                }
                click("返回原阅读位置")
                waitForBody(origin)
                assertEquals("应恢复跳转前的段落及偏移", clippedOrigin, top(origin), 1.5f)
                rule.onNodeWithText("返回原阅读位置").assertDoesNotExist()
            }
            roundTrip("纸书页码", "42", NavigationEpub.observation(27))
            roundTrip("书内导航", "正文起点", NavigationEpub.BODY_TITLE)
            rule.onNodeWithContentDescription("返回").performClick()
            waitFor(hasText("继续阅读 第 1 章"))
        } finally {
            try {
                rule.activityRule.scenario.close()
            } finally {
                gateway.close()
                original.delete()
                createdBook?.let {
                    it.cleanupFixtureOnly()
                    assertFalse("本次导入的书应已清除", it.exists())
                    assertEquals(0, it.progressEntryCount())
                }
            }
        }
    }

    private fun assertAnnouncement(paragraph: String, expected: String) {
        val automation = InstrumentationRegistry.getInstrumentation().getUiAutomation(UiAutomation.FLAG_DONT_SUPPRESS_ACCESSIBILITY_SERVICES)
        val previous = automation.serviceInfo
        automation.serviceInfo = automation.serviceInfo.apply {
            flags = flags or AccessibilityServiceInfo.FLAG_REQUEST_TOUCH_EXPLORATION_MODE
        }
        fun find(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
            if (node == null) return null
            if (node.text?.toString() == paragraph) return node
            return (0 until node.childCount).firstNotNullOfOrNull { find(node.getChild(it)) }
        }
        fun target() = find(automation.rootInActiveWindow)
        try {
            rule.waitUntil("正文段落可被读屏器聚焦", 8000) { target() != null }
            assertTrue("系统动作: " + target()?.actionList, target()?.actionList?.any { it.label == "播报当前位置" } == true)
            val node = checkNotNull(target())
            rule.waitUntil("系统启用触摸探索并聚焦所选段落", 8000) {
                target()?.let { it.isAccessibilityFocused || it.performAction(AccessibilityNodeInfo.ACTION_ACCESSIBILITY_FOCUS) } == true
            }
            val action = node.actionList.single { it.label == "播报当前位置" }
            val event = automation.executeAndWaitForEvent({ assertTrue(node.performAction(action.id)) }, {
                it.eventType == AccessibilityEvent.TYPE_ANNOUNCEMENT && expected in it.text.map(CharSequence::toString)
            }, 12000)
            assertTrue(event.text.contains(expected))
            assertTrue(target()?.isAccessibilityFocused == true)
        } finally { automation.serviceInfo = previous }
    }

    private fun waitFor(matcher: SemanticsMatcher) {
        rule.waitUntil(30_000) { rule.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
    }

    private fun click(text: String) {
        waitFor(hasText(text))
        rule.onNodeWithText(text).performClick()
    }

    private fun rendered(text: String) = hasText(text) and hasAnyAncestor(hasTestTag("novel_chapter_body"))

    private fun waitForBody(text: String) {
        waitFor(rendered(text))
        rule.onNode(rendered(text)).assertIsDisplayed()
    }

    private fun top(text: String) = rule.onNode(rendered(text)).getUnclippedBoundsInRoot().top.value
}

internal object NavigationEpub {
    const val BODY_TITLE = "观测结果"
    fun preface(i: Int) = "前言记录 $i，现场样本按日期归档。"
    fun observation(i: Int) = "观测记录 $i，潮位已记入样本表。"

    fun write(file: File): String {
        val id = UUID.randomUUID()
        val title = "潮位调查手记-${id.toString().take(8)}"
        fun xhtml(heading: String, content: String) = """<html xmlns="http://www.w3.org/1999/xhtml"
            xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh" lang="zh">
            <head><title>$heading</title></head><body>$content</body></html>"""
        ZipOutputStream(file.outputStream()).use { zip ->
            fun entry(name: String, content: String) {
                val bytes = content.toByteArray(Charsets.UTF_8)
                val member = ZipEntry(name)
                if (name == "mimetype") {
                    member.method = ZipEntry.STORED
                    member.size = bytes.size.toLong()
                    member.crc = CRC32().apply { update(bytes) }.value
                }
                zip.putNextEntry(member)
                zip.write(bytes)
                zip.closeEntry()
            }
            entry("mimetype", "application/epub+zip")
            entry("META-INF/container.xml", """<container version="1.0"
                xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
                <rootfile full-path="book.opf" media-type="application/oebps-package+xml"/>
                </rootfiles></container>""")
            entry("book.opf", """<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
                <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
                <dc:identifier id="uid">urn:uuid:$id</dc:identifier><dc:title>$title</dc:title>
                <dc:language>zh</dc:language><meta property="dcterms:modified">2026-11-30T00:00:00Z</meta>
                </metadata><manifest>
                <item id="nav" href="nav.xhtml" properties="nav" media-type="application/xhtml+xml"/>
                <item id="intro" href="intro.xhtml" media-type="application/xhtml+xml"/>
                <item id="body" href="body.xhtml" media-type="application/xhtml+xml"/>
                </manifest><spine><itemref idref="intro"/><itemref idref="body"/></spine></package>""")
            entry("nav.xhtml", xhtml("导航", """<nav epub:type="toc"><h1>目录</h1><ol>
                <li><a href="intro.xhtml">前言</a></li><li><a href="body.xhtml">$BODY_TITLE</a></li></ol></nav>
                <nav epub:type="page-list"><h2>纸书页码</h2><ol>
                <li><a href="body.xhtml#p41">41</a></li><li><a href="body.xhtml#p42">42</a></li></ol></nav>
                <nav epub:type="landmarks"><h2>地标</h2><ol>
                <li><a epub:type="bodymatter" href="body.xhtml">正文起点</a></li></ol></nav>"""))
            val intro = (1..50).joinToString("") { "<p>${preface(it)}</p>" }
            entry("intro.xhtml", xhtml("前言", """<section epub:type="preface"><h1>前言</h1>$intro</section>"""))
            val observations = (1..50).joinToString("") {
                val label = when (it) { 25 -> "41"; 27 -> "42"; else -> null }
                val marker = label?.let { page -> """<span id="p$page" epub:type="pagebreak" role="doc-pagebreak" aria-label="$page"/>""" }.orEmpty()
                "<p>$marker${observation(it)}</p>"
            }
            entry("body.xhtml", xhtml(BODY_TITLE,
                """<section epub:type="bodymatter"><h1>$BODY_TITLE</h1>$observations</section>"""))
        }
        return title
    }
}
