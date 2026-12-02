package com.webnovel.mobile

import android.content.Intent
import android.content.ContentValues
import android.graphics.Bitmap
import android.net.Uri
import android.provider.MediaStore
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.ByteArrayOutputStream
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class ImportTagDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ins get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = ins.targetContext
    private val args get() = InstrumentationRegistry.getArguments()
    private val coldPhase get() = args.getString("tagCold")
    private val runId = args.getString("tagRun")?.takeIf { it.matches(Regex("[0-9a-f]{8}")) }
        ?: UUID.randomUUID().toString().take(8)
    private val marker get() = File(ctx.cacheDir,"tag-cold-$runId.json")
    private var retained = false
    private val label = "采集-$runId"
    private val removable = "待移除-$runId"
    private val pinned = "手记-$runId"
    private val media = mutableListOf<Uri>()
    private val works = mutableSetOf<ActivityBook>()
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var api: ImportTagApi
    private lateinit var ep: EngineEndpoint

    @Before fun connect() {
        Assume.assumeTrue(Shell.run("getprop ro.kernel.qemu").trim() == "1" && ctx.packageName.endsWith(".inboxqa"))
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        api = ImportTagApi(gateway, ep.port)
    }

    @After fun cleanup() {
        if (!::api.isInitialized) return
        ui.activityRule.scenario.close()
        if (retained) { gateway.close(); return }
        try {
            runBlocking {
                val rules = api.rules().rules.filter { rule -> rule.tags.any { runId in it } }
                for (work in works.filter { it.kind == "novel" }) {
                    gateway.httpPost(ep.port,"/api/shelves",JSONObject().put("op","remove").put("id","later")
                        .put("item",JSONObject().put("kind","novel").put("key",work.key)).toString()).shelfResponse()
                }
                for (rule in rules) {
                    val preview = api.preview(api.rules().revision, rule, true)
                    api.apply(preview, rule, true, emptySet())
                }
            }
        } finally {
            works.forEach { work ->
                if (work.kind == "novel") SelfTestBook(work.key).cleanupFixtureOnly()
                else SelfTestComic(source = work.source, comicId = work.key).cleanupFixtureOnly()
            }
            marker.delete()
            media.forEach { ctx.contentResolver.delete(it, null, null) }
            gateway.close()
        }
    }

    private data class Document(val uri: Uri, val filename: String, val title: String, val work: ActivityBook)
    private fun file(part: String, manga: Boolean = false): Document {
        val title = "潮位-$runId-$part"
        val contents = if (manga) ByteArrayOutputStream().use { bytes ->
            ZipOutputStream(bytes).use { zip ->
                zip.putNextEntry(ZipEntry("page-$runId.png"))
                val bm = Bitmap.createBitmap(10,16,Bitmap.Config.ARGB_8888)
                try { bm.eraseColor(0xff295085.toInt()); check(bm.compress(Bitmap.CompressFormat.PNG,100,zip)) }
                finally { bm.recycle() }
                zip.closeEntry()
            }
            bytes.toByteArray()
        } else "第一章 观测\n潮位记录 $title\n".toByteArray()
        return publish(title,title + if (manga) ".cbz" else ".txt", contents,
            if (manga) "application/vnd.comicbook+zip" else "text/plain", manga)
    }

    private fun publish(title: String, name: String, contents: ByteArray, mime: String, manga: Boolean = false): Document {
        val resolver = ctx.contentResolver
        val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        })!!
        media.add(uri)
        resolver.openOutputStream(uri)!!.use { it.write(contents) }
        resolver.update(uri,ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING,0) },null,null)
        val actualName = resolver.query(uri,arrayOf(MediaStore.MediaColumns.DISPLAY_NAME),null,null,null)!!.use {
            check(it.moveToFirst()); it.getString(0)
        }
        val sha = MessageDigest.getInstance("SHA-256").digest(contents).joinToString("") { "%02x".format(it) }
        val work = if (manga) ActivityBook.manga("local_cbz",sha) else ActivityBook("novel","local_$sha")
        works.add(work)
        return Document(uri,actualName,title,work)
    }

    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 35_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun visible(m: SemanticsMatcher) = ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty()
    private fun tag(name: String) = wait(hasTestTag(name))
    private fun tap(text: String) = wait(hasText(text) and hasClickAction()).performClick()
    private fun scroll(list: String, matcher: SemanticsMatcher) = tag(list).performScrollToNode(matcher)
    private fun startSettings() {
        tag("nav_settings").performClick()
        tag("auto_tags_entry").performScrollTo().performClick()
        wait(hasText("新建规则"))
    }
    private fun root() {
        val rootTab = hasTestTag("nav_settings")
        wait(rootTab or hasTestTag("auto_tags_list") or hasTestTag("novel_detail_tools") or
            hasTestTag("book_detail_list") or hasTestTag("detail_pane_title") or hasTestTag("manga_detail_more"))
        repeat(5) {
            if (visible(hasTestTag("nav_settings"))) return
            pressDetailBack()
            ui.waitForIdle()
        }
        tag("nav_settings")
    }
    private fun openRules() { root(); startSettings() }
    private fun newDraft(src: String, type: String, names: String) {
        tap("新建规则")
        scroll("auto_tags_list",hasTestTag("auto_tag_source"))
        tag("auto_tag_source").performTextReplacement(src)
        scroll("auto_tags_list",hasTestTag("auto_tag_type_$type"))
        tag("auto_tag_type_$type").performClick()
        scroll("auto_tags_list",hasTestTag("auto_tag_labels"))
        tag("auto_tag_labels").performTextReplacement(names)
    }
    private fun ruleButton(id: String, text: String) {
        val row = hasTestTag("auto_tag_rule_$id")
        scroll("auto_tags_list",row)
        wait(hasText(text) and hasAnyAncestor(row)).performClick()
    }
    private fun openFile(doc: Document) {
        root()
        tag("nav_shelf").performClick()
        val importButton = hasText("导入 TXT、EPUB 或 CBZ / CBR、PDF") and hasClickAction()
        wait(importButton or hasText("已缓存"))
        if (!visible(importButton)) tap("已缓存")
        wait(importButton).performClick()
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots","显示根目录","显示根文件夹") }
        ui.pickDocumentNode { n -> n.text?.toString() in setOf("Downloads","下载","下载内容") &&
            generateSequence(n) { it.parent }.any { it.viewIdResourceName?.substringAfterLast('/') == "roots_list" } }
        ui.pickDocumentNode { it.text?.toString() == doc.filename }
        if (doc.work.kind == "novel") ui.novelTool(hasTestTag("work_tags_entry")).performClick()
        else { ui.openMangaDetailTools(); tag("work_tags_entry").performScrollTo().performClick() }
        tag("work_tag_input")
    }
    private fun workButton(name: String, button: String) {
        val row = hasTestTag("work_tag_$name")
        scroll("work_tags_list",row)
        wait(hasText(button) and hasClickAction() and hasAnyAncestor(row)).performClick()
    }
    private fun read(work: ActivityBook) = runBlocking { api.tags(work) }
    private fun verifySmartShelf(work: ActivityBook) = runBlocking {
        fun filter(query: String) = JSONObject().put("q",query).put("kind","novel")
        suspend fun change(body: JSONObject) =
            gateway.httpPost(ep.port,"/api/shelves",body.toString()).shelfResponse()
        val created = change(JSONObject().put("op","create").put("name","验收-$runId").put("rule",filter("tag:$pinned")))
        val id = created.getString("id")
        var revision = created.getLong("revision")
        suspend fun members() = gateway.httpText(ep.port,"/api/shelves/$id").shelfResponse().getJSONArray("entries")
            .shelfObjects().map { it.getString("key") }
        try {
            assertEquals(listOf(work.key),members())
            val updated = change(JSONObject().put("op","rule").put("id",id).put("revision",revision)
                .put("rule",filter("tag:未入选-$runId")))
            revision = updated.getLong("revision")
            assertTrue(members().isEmpty())
            assertTrue(pinned in api.tags(work).manual)
        } finally {
            change(JSONObject().put("op","delete").put("id",id).put("revision",revision))
        }
    }

    private fun rule() = runBlocking { api.rules().rules.single { label in it.tags } }
    private fun saveScreenshot(label: String) {
        val automation = ins.uiAutomation
        automation.waitForIdle(320,5000)
        val bmp = automation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null),"119-${ctx.resources.configuration.screenWidthDp}dp-$label.png")
            .outputStream().use { check(bmp.compress(Bitmap.CompressFormat.PNG,100,it)) } }
        finally { bmp.recycle() }
    }

    @Test fun selectedBackfillNewSafImportAndManualDecisionsSurviveReimportAndRuleRemoval() {
        val older = file("旧卷甲")
        val skipped = file("旧卷乙")
        val fresh = file("新卷")
        for (doc in listOf(older,skipped)) runBlocking { importDocument(ctx,ep,doc.uri) }
        openRules()
        newDraft("","txt","$label\n$removable")
        scroll("auto_tags_list",hasText("从已入库来源选择"))
        tap("从已入库来源选择")
        val sourceOption = hasText("local") and hasClickAction()
        wait(hasText("local",substring = true) and hasAnyAncestor(isDialog()))
        scroll("auto_tag_sources",sourceOption)
        wait(sourceOption and hasAnyAncestor(isDialog())).assertIsDisplayed().performClick()
        tap("预览影响")
        scroll("auto_tags_list",hasTestTag("auto_tag_review_filter"))
        tag("auto_tag_review_filter").performTextReplacement(older.title)
        tag("auto_tag_review_filter").performImeAction()
        scroll("auto_tags_list",hasText(older.title))
        val selectedRow = wait(hasText(older.title) and isToggleable())
        selectedRow.assertIsDisplayed().performClick()
        selectedRow.assertIsOn()
        wait(hasText("保存并回填（1）") and hasClickAction())
        assertTrue(read(older.work).effective.isEmpty())
        scroll("auto_tags_list",hasTestTag("auto_tag_review_filter"))
        tag("auto_tag_review_filter").performTextReplacement(skipped.title)
        tag("auto_tag_review_filter").performImeAction()
        ui.activityRule.scenario.recreate()
        wait(hasText("保存并回填（1）") and hasClickAction())
        saveScreenshot("回填预览")
        tap("保存并回填（1）")
        wait(hasText("规则已保存。"))
        val id = rule().id
        assertEquals(setOf(label,removable),read(older.work).automatic.toSet())
        assertTrue(read(skipped.work).effective.isEmpty())
        openFile(skipped)
        wait(hasText("本版作品还没有标签。")).assertIsDisplayed()
        tap("完成")
        openFile(fresh)
        workButton(label,"手工保留")
        workButton(removable,"移除标签")
        scroll("work_tags_list",hasTestTag("work_tag_input"))
        tag("work_tag_input").performTextReplacement(pinned)
        tap("添加标签")
        wait(hasText(pinned))
        assertEquals(setOf(label,pinned),read(fresh.work).effective.toSet())
        assertEquals(listOf(removable),read(fresh.work).suppressed)
        verifySmartShelf(fresh.work)
        saveScreenshot("作品标签")
        tap("完成")
        openFile(fresh)
        assertEquals(listOf(removable),read(fresh.work).suppressed)
        tap("完成")
        openRules()
        ruleButton(id,"移除规则")
        tap("预览移除"); tap("确认移除规则")
        wait(hasText("规则已移除。"))
        assertTrue(read(older.work).effective.isEmpty())
        assertTrue(read(skipped.work).effective.isEmpty())
        assertEquals(setOf(label,pinned),read(fresh.work).manual.toSet())
        assertTrue(read(fresh.work).automatic.isEmpty())
        ui.activityRule.scenario.recreate()
        wait(hasText("新建规则"))
        assertTrue(runBlocking { api.rules().rules.none { it.id == id } })
        openFile(fresh)
        scroll("work_tags_list",hasTestTag("work_tag_$pinned"))
        tag("work_tag_$pinned").assertIsDisplayed()
    }

    @Test fun sameTitleEpubAndWebCapturesKeepTheirSourceRulesAndManualTagsSeparate() {
        val source = "clips-$runId.example"
        val temp = File.createTempFile("tags-", ".epub", ctx.cacheDir)
        val epub = try {
            val title = NavigationEpub.write(temp)
            publish(title,"$title.epub",temp.readBytes(),"application/epub+zip")
        } finally { temp.delete() }
        openRules()
        newDraft("web:$source","web",label)
        tap("预览影响"); tap("仅保存规则")
        wait(hasText("规则已保存。"))
        runBlocking {
            val local = ImportTagRule("", "local", "epub", listOf(pinned))
            api.apply(api.preview(api.rules().revision,local,false),local,false,emptySet())
        }
        openFile(epub)
        workButton(pinned,"手工保留")
        tap("完成")
        root()
        fun capture(host: String): ActivityBook {
            val url = "https://$host/note/$runId"
            val intent = Intent(Intent.ACTION_SEND).setType("text/plain").setPackage(ctx.packageName)
                .putExtra(Intent.EXTRA_SUBJECT,epub.title).putExtra(Intent.EXTRA_TEXT,"自制观测选段\n\n$url")
            // Drive the cross-activity handoff in touch mode, as it is from the Android share sheet.
            ins.setInTouchMode(true)
            ui.activityRule.scenario.onActivity { it.startActivity(intent) }
            tag("capture_preview").assertIsDisplayed().performTouchInput { click() }
            tag("capture_save").assertIsDisplayed().performTouchInput { click() }
            wait(hasText("已加入稍后读"))
            tap("完成")
            val books = File(OfflineStore.runtimeDir(ctx),"books")
            val book = books.listFiles().orEmpty().single { folder ->
                File(folder,"original.txt").let { it.isFile && "来源：$url\n" in it.readText() }
            }
            return ActivityBook("novel",book.name).also(works::add)
        }
        val matched = capture(source)
        val other = capture("other-$runId.example")
        assertEquals(3,setOf(epub.work,matched,other).size)
        assertEquals(listOf(label),read(matched).effective)
        assertTrue(read(other).effective.isEmpty())
        assertEquals(listOf(pinned),read(epub.work).manual)
    }

    @Test fun mangaSafImportAndRuleAndWorkConflictsPreserveDrafts() {
        if (coldPhase == "verify") {
            val row = JSONObject(marker.readText())
            val work = ActivityBook.manga("local_cbz",row.getString("key"))
            val doc = Document(Uri.parse(row.getString("uri")),row.getString("filename"),row.getString("title"),work)
            works.add(work)
            works.add(ActivityBook("novel",row.getString("novel")))
            val saved = row.getJSONArray("media")
            for (i in 0 until saved.length()) media.add(Uri.parse(saved.getString(i)))
            openRules()
            ruleButton(rule().id,"编辑")
            scroll("auto_tags_list",hasTestTag("auto_tag_labels"))
            tag("auto_tag_labels").assertTextContains("$label\n$removable")
            tap("返回")
            openFile(doc)
            scroll("work_tags_list",hasTestTag("work_tag_$pinned"))
            tag("work_tag_$pinned").assertIsDisplayed()
            assertEquals(setOf(label,removable),read(work).automatic.toSet())
            assertEquals(setOf(label,pinned,"校对-$runId"),read(work).manual.toSet())
            return
        }
        val comic = file("图册",manga=true)
        val novel = file("文字")
        openRules()
        newDraft("local_cbz","cbz",label)
        tap("预览影响")
        // A separate client saves a different rule after this preview.
        val other = ImportTagRule("", "local","txt",listOf("另一来源-$runId"))
        runBlocking { api.apply(api.preview(api.rules().revision,other,false),other,false,emptySet()) }
        tap("仅保存规则")
        wait(hasText("读取最新规则"))
        saveScreenshot("规则冲突")
        tap("读取最新规则")
        scroll("auto_tags_list",hasTestTag("auto_tag_labels"))
        tag("auto_tag_labels").assertTextContains(label)
        tap("预览影响"); tap("仅保存规则")
        wait(hasText("规则已保存。"))
        val id = rule().id
        ruleButton(id,"编辑")
        scroll("auto_tags_list",hasTestTag("auto_tag_labels"))
        tag("auto_tag_labels").performTextReplacement("$label\n$removable")
        // The first system Back can dismiss the keyboard before reaching the page.
        pressDetailBack()
        ui.waitForIdle()
        if (!visible(hasText("继续编辑"))) pressDetailBack()
        tap("继续编辑")
        tap("预览影响"); tap("仅保存规则")
        wait(hasText("规则已保存。"))
        openFile(comic)
        workButton(label,"手工保留")
        ui.waitUntil(10_000) { label in read(comic.work).manual }
        scroll("work_tags_list",hasTestTag("work_tag_input"))
        tag("work_tag_input").performTextReplacement(pinned)
        runBlocking { api.update(comic.work, api.tags(comic.work).revision,"add","校对-$runId") }
        tap("添加标签")
        tap("读取最新标签")
        tag("work_tag_input").assertTextContains(pinned)
        tap("添加标签")
        ui.waitUntil(10_000) { pinned in read(comic.work).manual }
        assertEquals(setOf(label,removable),read(comic.work).automatic.toSet())
        tap("完成")
        openFile(novel)
        assertFalse(label in read(novel.work).effective)
        assertEquals(listOf("另一来源-$runId"),read(novel.work).effective)
        if (coldPhase == "seed") {
            marker.writeText(JSONObject().put("novel",novel.work.key).put("key",comic.work.key).put("uri",comic.uri.toString())
                .put("filename",comic.filename).put("title",comic.title)
                .put("media",JSONArray(media.map(Uri::toString))).toString())
            retained = true
        }
    }
}
