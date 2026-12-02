package com.webnovel.mobile

import android.graphics.Bitmap
import android.net.Uri
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.io.IOException
import java.nio.charset.CharacterCodingException
import java.util.UUID

/** Use two independent local shelves of the same edition, a real DocumentsUI file and real viewports. */
class BuddyNotesDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val engine by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private val stamp = UUID.randomUUID().toString().take(8)
    private val senderTitle = "海图交换-$stamp"
    private val recipientTitle = "同版接收-$stamp"
    private val folder = "buddy136-$stamp"
    private val names = listOf("第一章 测站", "第二章 雾港", "第三章 外海")
    private val lines = listOf("潮汐记录。", "北侧航标已完成校验。", "远洋测站记录。")
    private val secret = "雾港的航标由夜班台复核。"
    private fun at(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun tap(s: String) = at(hasText(s) and hasClickAction()).performClick()
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun api(key: String, suffix: String) = runBlocking { engine.httpText(ep.port, bookPath(key, suffix)).parsed() }
    private fun report(key: String, url: String = "") = api(key, "/buddy-notes?chapter_url=" + Uri.encode(url))
    private fun readChapter(name: String) {
        ui.novelInfoNode(hasText("查看目录")).performClick()
        at(hasTestTag("book_detail_list")).performScrollToNode(hasText(name))
        at(hasText(name) and hasClickAction()).performClick()
        at(hasTestTag("novel_chapter_body"))
    }
    private fun awaitPosition(key: String, url: String, text: String) {
        ui.waitUntil("真实阅读器呈现并记录指定原文", 20_000) {
            val rows = report(key, url).getJSONArray("positions")
            (0 until rows.length()).any { rows.getJSONObject(it).getString("label") == text }
        }
    }
    private fun detailEntry() = ui.novelInfoNode(hasTestTag("buddy_detail")).performClick()
    private fun readerEntry() { tap("目录"); at(hasTestTag("buddy_reader")).performClick() }
    private fun noSecret() {
        ui.onAllNodes(hasText(secret, substring = true), useUnmergedTree = true).assertCountEquals(0)
        ui.onAllNodes(hasContentDescription(secret, substring = true), useUnmergedTree = true).assertCountEquals(0)
    }
    private fun capture(name: String, visibleText: String) {
        ui.onNodeWithText(visibleText).assertIsDisplayed()
        ui.waitForIdle()
        // Dialogs and DocumentsUI have separate surfaces. Let the system finish their transition.
        inst.uiAutomation.waitForIdle(500, 5000)
        android.os.SystemClock.sleep(400)
        val bitmap = inst.uiAutomation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null), "buddy136-$name.png").outputStream().use {
            assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it))
        } } finally { bitmap.recycle() }
    }
    private fun picker(save: Boolean) {
        ui.waitUntil(20_000) { inst.uiAutomation.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        inst.uiAutomation.waitForIdle(200, 5000)
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
        ui.pickDocumentNode { it.text?.toString() == folder }
        if (save) ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" || it.text?.toString()?.lowercase() in setOf("save", "保存") }
        else ui.pickDocumentNode { it.text?.toString() == "离线共读.json" }
    }
    private fun preview() { tap("接收共读文件"); picker(false); at(hasText("确认接收共读文件")) }

    @Test fun exchangeBetweenIndependentShelvesAndUnlockOnlyExactReorderedPassage() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
        val txt = File(ctx.cacheDir, "$senderTitle.txt")
        // Include a unique suffix to avoid touching earlier fixture imports.
        txt.writeText(names.indices.joinToString("\n") { names[it] + "\n" + lines[it] } + "\n$stamp")
        val sender = try {
            runBlocking { uploadDocument(ctx, ep, Uri.fromFile(txt), "/api/books/import?filename=" + Uri.encode(txt.name)) }.getString("key")
        } finally { txt.delete() }
        val recipient = "buddy_recipient_$stamp"
        val books = File(OfflineStore.runtimeDir(ctx), "books")
        val source = File(books, sender)
        val dest = File(books, recipient)
        check(!dest.exists() && dest.mkdir())
        val state = JSONObject(File(source, "_state.json").readText())
        val chapters = state.getJSONArray("chapters")
        val urls = List(3) { chapters.getJSONObject(it).getString("url") }
        val recipientState = File(dest, "_state.json")
        val download = "/sdcard/Download/$folder"
        try {
            state.getJSONObject("book").put("name", recipientTitle)
            recipientState.writeText(state.toString())
            source.listFiles().orEmpty().filter { it.extension == "cache" }.forEach { it.copyTo(File(dest, it.name)) }
            Shell.run("mkdir -p $download")
            ui.activityRule.scenario.recreate()
            ui.openCachedNovel(senderTitle)
            readChapter(names[1])
            awaitPosition(sender, urls[1], lines[1])
            readerEntry()
            tap("写留言")
            at(hasText(lines[1], substring = true) and hasClickAction()).performClick()
            at(hasSetTextAction()).performTextReplacement(secret)
            tap("保存留言")
            at(hasText("留言已保存。"))
            at(hasText("选入文件") and hasClickAction()).performClick()
            tap("保存所选留言（1）")
            picker(true)
            at(hasText("已保存共读文件。"))
            val documentPath = "$download/离线共读.json"
            val file = JSONObject(Shell.run("cat $documentPath"))
            assertEquals(setOf("format", "version", "edition", "notes"), file.keys().asSequence().toSet())
            assertEquals(secret, file.getJSONArray("notes").getJSONObject(0).getString("text"))
            tap("返回"); back(); ui.novelInfoNode(hasTestTag("buddy_detail")); tap("← 返回")
            ui.openCachedNovel(recipientTitle)
            detailEntry()
            at(hasText("待解锁留言 0 条"))
            val privateClient = EngineGateway.requestClient(ctx, ep, privateReading = true)
            try {
                val blocked = runBlocking { privateClient.httpText(ep.port, bookPath(recipient, "/buddy-notes")) }
                assertEquals(409, blocked.code)
                assertFalse(blocked.body.contains(secret))
            } finally { privateClient.close() }
            preview()
            at(hasText("可见 0 条，待解锁 1 条"))
            noSecret(); capture("确认前", "确认接收共读文件")
            assertEquals(0, report(recipient).getInt("locked"))
            tap("取消")
            preview()
            Shell.run("cp $documentPath $download/original")
            Shell.run("truncate -s 0 $documentPath")
            assertEquals("", Shell.run("cat $documentPath"))
            tap("确认接收")
            at(hasText("待解锁留言 1 条")); noSecret()
            // The confirmation imported the previewed bytes even though the provider changed.
            tap("接收共读文件"); picker(false)
            at(hasTestTag("buddy_status") and hasText("共读 JSON 文件", substring = true))
            noSecret()
            Shell.run("cp $download/original $documentPath")
            preview()
            at(hasText("新增 0 条，已有 1 条"))
            tap("取消"); tap("返回")
            readChapter(names[0]); awaitPosition(recipient, urls[0], lines[0]); back()
            readChapter(names[2]); awaitPosition(recipient, urls[2], lines[2])
            readerEntry()
            at(hasText("待解锁留言 1 条")); noSecret()
            tap("返回"); back()
            // The unread chapter changes ordinal. Seeing later chapters and even a prefix
            // of the anchored paragraph must not disclose an uncovered suffix.
            state.put("chapters", JSONArray().put(chapters.getJSONObject(1)).put(chapters.getJSONObject(2)).put(chapters.getJSONObject(0)))
            recipientState.writeText(state.toString())
            val ch = api(recipient, "/chapter/1?chapter_url=" + Uri.encode(urls[1]))
            val span = file.getJSONArray("notes").getJSONObject(0)
            val partial = JSONObject().put("paragraph", span.getInt("paragraph")).put("start", span.getInt("start")).put("end", span.getInt("end") - 1)
            runBlocking { engine.httpPost(ep.port, bookPath(recipient, "/recap/passages"),
                JSONObject().put("chapter_url", urls[1]).put("revision", ch.getString("revision"))
                    .put("passages", JSONArray().put(partial)).toString()).parsed() }
            detailEntry()
            at(hasText("待解锁留言 1 条")); noSecret()
            assertEquals(0, report(recipient).getJSONArray("items").length())
            capture("跳读重排仍锁定", "待解锁留言 1 条")
            tap("返回"); back(); ui.openCachedNovel(recipientTitle)
            readChapter(names[1]); awaitPosition(recipient, urls[1], lines[1])
            readerEntry(); at(hasText("待解锁留言 0 条"))
            at(hasText(secret)).assertIsDisplayed()
            val only = report(recipient).getJSONArray("items").getJSONObject(0)
            assertFalse(only.getBoolean("own"))
            assertEquals(names[1], only.getString("chapter"))
            ui.onAllNodesWithText("选入文件").assertCountEquals(0)
            capture("读到原文后", secret)
            tap("删除"); tap("确认删除"); at(hasText("暂无可显示的留言。"))
        } finally {
            ui.activityRule.scenario.close()
            for (key in listOf(sender, recipient)) runBlocking { engine.httpDelete(ep.port, bookPath(key)) }
            Shell.run("rm -rf $download")
            engine.close()
        }
    }
}

class BuddyFileDeviceTest {
    @Test fun localDocumentRoundTripPreservesUtf8AndRejectsOversizeOrInvalidFiles() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val file = File.createTempFile("buddy136-", ".json", ctx.cacheDir)
        try {
            val resolver = ctx.contentResolver
            val uri = Uri.fromFile(file)
            val raw = "{  \"text\": \"海图🧭\" }\n"
            file.writeBytes(ByteArray(512 * 1024 + 1))
            assertThrows(IOException::class.java) { runBlocking { readBuddyFile(resolver, uri) } }
            file.writeBytes(byteArrayOf(0xC3.toByte()))
            assertThrows(CharacterCodingException::class.java) { runBlocking { readBuddyFile(resolver, uri) } }
            file.writeBytes(ByteArray(512 * 1024) { 32 })
            runBlocking {
                assertEquals(512 * 1024, readBuddyFile(resolver, uri).length)
                saveBuddyFile(resolver, uri, raw)
                assertEquals(raw, readBuddyFile(resolver, uri))
                assertArrayEquals(raw.toByteArray(Charsets.UTF_8), file.readBytes())
            }
        } finally { file.delete() }
    }
}
