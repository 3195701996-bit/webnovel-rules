package com.webnovel.mobile

import android.net.Uri
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class NovelSpeechRolesDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val title = "声音航海日志-" + UUID.randomUUID().toString().take(8)
    private val ordinary = "Ordinary 42. The recorder carefully checks every figure before signing the log."
    private val footnote = "Footnote describing the height of the water above the old stone pier."
    private val image = "Two red boats at the harbour entrance."
    private val afterNote = "The log continues with recorded observations on the wind after low tide."

    private fun epub(file: File) {
        ZipOutputStream(file.outputStream()).use { zip ->
            fun part(name: String, bytes: ByteArray) {
                zip.putNextEntry(ZipEntry(name))
                zip.write(bytes)
                zip.closeEntry()
            }
            fun text(name: String, value: String) = part(name, value.toByteArray())
            text("mimetype","application/epub+zip")
            text("META-INF/container.xml","""<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>
                <rootfile full-path="chart.opf" media-type="application/oebps-package+xml"/></rootfiles></container>""")
            text("chart.opf","""<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
                <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>$title</dc:title><dc:identifier id="uid">$title</dc:identifier><dc:language>en</dc:language></metadata>
                <manifest><item id="ch" href="chart.xhtml" media-type="application/xhtml+xml"/><item id="fig" href="boats.jpg" media-type="image/jpeg"/></manifest>
                <spine><itemref idref="ch"/><itemref idref="fig"/></spine></package>""")
            text("chart.xhtml","""<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>Harbour notes</title></head>
                <body><h1>Harbour notes</h1><p>The log opens at sunrise.</p><p>$ordinary <span epub:type="pagebreak" id="p37">37</span>
                <span epub:type="footnote" id="n1">${(footnote + " ").repeat(6)}</span> $afterNote</p><img src="boats.jpg" alt="$image"/>
                <p>The harbour closes at sunset.</p></body></html>""")
            part("boats.jpg", SelfTestComic.makeJpeg(3,120,100))
        }
    }

    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        try {
            ui.waitUntil(m.description, 20_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        } catch (e: ComposeTimeoutException) {
            val roots = ui.onAllNodes(isRoot())
            val tree = roots.fetchSemanticsNodes().indices.joinToString("\n") { roots[it].printToString(maxDepth = 8) }
            throw AssertionError("等待 ${m.description} 超时\n$tree", e)
        }
        return ui.onAllNodes(m).onFirst()
    }
    private fun click(label: String, partial: Boolean = false) {
        val n = node(hasText(label, substring = partial) and hasClickAction() and isEnabled())
        if (ui.onAllNodes(hasText(label, substring = partial) and hasAnyAncestor(hasTestTag("speech_controls"))).fetchSemanticsNodes().isNotEmpty())
            n.performScrollTo()
        n.performClick()
    }
    private fun passage(value: String) = node(hasTestTag("speech_passage") and hasText(value, substring = true))

    @Test fun twoRoleProfilesResumeLegacyPlaceOnSameParagraphWithLocalAudio() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val engine = EngineGateway(ctx)
        val ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
        val file = File.createTempFile("speech-role-", ".epub", ctx.cacheDir)
        val settings = ctx.getSharedPreferences("novel_speech", 0)
        val switches = listOf("read:page", "read:note", "read:image")
        val previous = switches.associateWith { settings.all[it] as? Boolean }
        var key = ""
        fun get(path: String) = runBlocking { engine.httpText(ep.port, bookPath(key, path)).parsed() }
        try {
            settings.edit().apply { switches.forEach { remove(it) } }.commit()
            epub(file)
            key = runBlocking { uploadDocument(ctx, ep, Uri.fromFile(file), "/api/books/import?filename=harbour.epub") }.getString("key")
            val chapter = EngineData.chapter(get("/chapter/1").toString())!!
            val raw = chapter.paragraphs
            val n = raw.indexOfFirst { it.contains(ordinary) }
            check(n > 0)
            val rolesPath = "/speech-segments?chapter_url=${Uri.encode(chapter.url)}&revision=${Uri.encode(chapter.revision)}"
            val roles = get(rolesPath).getJSONArray("paragraphs")
            assertEquals(raw.size, roles.length())
            val parts = roles.getJSONArray(n)
            assertEquals(setOf("text", "note", "page"), (0 until parts.length()).map { parts.getJSONObject(it).getString("role") }.toSet())
            val imageRow = raw.indexOfFirst { it in chapter.imageMarkers }
            assertEquals("image", roles.getJSONArray(imageRow).getJSONObject(0).getString("role"))
            val library = SpeechLibrary(ctx, key)
            val disk = library.catalog().read(library.row(library.catalog(), chapter.url))!!.chapter
            assertEquals(roles.toString(), diskSpeechSegments(ctx, key, disk.url, disk.recapAddress!!.revision).getJSONArray("paragraphs").toString())
            val old = SpeechPosition.at(library.catalog().speechEdition, chapter, speechRevision(raw, chapter.imageMarkers), n, raw[n])
            val legacy = JSONObject().put("edition", old.edition).put("url", old.url).put("title", old.title)
                .put("revision", old.revision).put("paragraph", n).put("original", old.original)
            settings.edit().putString("place:$key", legacy.toString()).commit()
            val anchor = JSONObject().put("url",chapter.url).put("revision",chapter.revision).put("paragraph",n)
            runBlocking { engine.httpPost(ep.port,bookPath(key, "/bookmarks"),JSONObject().put("anchor",anchor).toString()).parsed() }
            val bookmarks = get("/bookmarks").getJSONArray("items").toString()
            ui.activityRule.scenario.recreate()
            ui.openCachedNovel(title)
            ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
            click("朗读")
            click("回到停读段落", true)
            passage(ordinary)
            node(hasTestTag("speech_passage")).assert(hasText(footnote, substring = true).not() and hasText("37", substring = true).not())
            click("开始朗读")
            node(hasTestTag("speech_status") and hasText("正在朗读"))
            passage(ordinary)
            click("暂停")
            assertEquals(old, library.position())
            click("下一段")
            passage("The harbour closes")
            click("页码")
            click("脚注")
            click("插图描述")
            click("关闭朗读")
            click("朗读")
            click("回到停读段落", true)
            passage(footnote)
            passage("37")
            click("开始朗读")
            node(hasTestTag("speech_status") and hasText("正在朗读"))
            passage(footnote)
            assertEquals(n, library.position()!!.paragraph)
            click("脚注")
            ui.waitUntil("关闭注释立即续读同段后半句", 4_000) {
                ui.onAllNodes(hasTestTag("speech_passage") and hasText(afterNote, substring = true)).fetchSemanticsNodes().isNotEmpty()
            }
            click("暂停")
            assertEquals(n, library.position()!!.paragraph)
            click("下一段")
            passage(image)
            click("开始朗读")
            node(hasTestTag("speech_status") and hasText("正在朗读"))
            click("暂停")
            val figure = library.position()!!
            assertEquals(imageRow, figure.paragraph)
            assertEquals(raw[imageRow], figure.imageMarker)
            assertEquals(chapter.revision, figure.chapterRevision)
            click("关闭朗读")
            click("朗读")
            click("回到停读段落", true)
            passage(image)
            click("插图描述")
            passage("此段没有已选的朗读内容")
            node(hasText("${chapter.name} · 第 ${imageRow + 1} 段"))
            assertEquals(figure, library.position())
            click("关闭朗读")
            assertEquals(bookmarks, get("/bookmarks").getJSONArray("items").toString())
            assertEquals(raw, EngineData.chapter(get("/chapter/1").toString())!!.paragraphs)
            node(hasText("下一章") and hasClickAction() and isEnabled() and
                hasAnyAncestor(hasTestTag("novel_chapter_body")).not()).assertIsDisplayed().performClick()
            val plate = EngineData.chapter(get("/chapter/2").toString())!!
            check(plate.paragraphs.single() in plate.imageMarkers)
            node(hasTestTag("novel_reader_title") and hasText(plate.name))
            click("朗读")
            val label = get("/speech-segments?chapter_url=${Uri.encode(plate.url)}&revision=${Uri.encode(plate.revision)}")
                .getJSONArray("paragraphs").getJSONArray(0).getJSONObject(0).getString("text")
            click("插图描述")
            passage(label)
            click("开始朗读")
            ui.waitUntil("整页插图已实际开读", 10_000) { library.position()?.url == plate.url }
            val plateMark = library.position()!!
            assertEquals(plate.paragraphs.single(), plateMark.imageMarker)
            assertEquals(plate.revision, plateMark.chapterRevision)
            click("关闭朗读")
            click("上一章")
            node(hasTestTag("novel_reader_title") and hasText(chapter.name))
            click("朗读")
            click("回到停读段落", true)
            node(hasTestTag("novel_reader_title") and hasText(plate.name))
            click("朗读")
            passage(label)
            assertEquals(plateMark, library.position())
            click("关闭朗读")
            val cache = File(OfflineStore.runtimeDir(ctx), "books/$key/" + OfflineStore.cacheKeyOf(chapter.url) + ".cache")
            cache.appendText("\nChanged after the reader opened the chapter.")
            assertEquals(409, runBlocking { engine.httpText(ep.port, bookPath(key,rolesPath)) }.code)
            val fresh = EngineData.chapter(get("/chapter/1").toString())!!
            assertThrows(IllegalStateException::class.java) {
                figure.verify(library.catalog().speechEdition, fresh, fresh.paragraphs, fresh.imageMarkers)
            }
            assertEquals(plateMark, library.position())
        } finally {
            ui.activityRule.scenario.close()
            file.delete()
            if (key.isNotEmpty()) runBlocking { engine.httpDelete(ep.port, bookPath(key)) }
            settings.edit().apply {
                previous.forEach { (k,v) -> if (v == null) remove(k) else putBoolean(k,v) }
                remove("place:$key")
            }.commit()
            engine.close()
        }
    }
}
