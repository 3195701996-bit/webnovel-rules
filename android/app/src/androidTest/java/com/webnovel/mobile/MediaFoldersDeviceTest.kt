package com.webnovel.mobile

import android.content.ContentValues
import android.content.Intent
import android.database.sqlite.SQLiteDatabase
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.provider.MediaStore
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.ByteArrayOutputStream
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class MediaFoldersDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx = inst.targetContext
    private val resolver = ctx.contentResolver
    private val store = MediaFolders(ctx)
    private val gateway = EngineGateway(ctx)
    private lateinit var ep: EngineEndpoint
    private val args = InstrumentationRegistry.getArguments()
    private val id = args.getString("folderRun")?.also { require(it.matches(Regex("[0-9a-f]{8}"))) }
        ?: UUID.randomUUID().toString().take(8)
    private val root = "folder064-$id"
    private val documents = mutableListOf<Uri>()
    private val novels = mutableSetOf<String>()
    private val audio = mutableSetOf<String>()
    private var comic = ""
    private fun sha(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
    private fun publish(name: String, bytes: ByteArray, mime: String): Uri {
        val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name.substringAfterLast('/'))
            put(MediaStore.MediaColumns.RELATIVE_PATH, "Download/$root/" + name.substringBeforeLast('/', ""))
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        })!!
        documents.add(uri)
        resolver.openOutputStream(uri)!!.use { it.write(bytes) }
        resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
        return uri
    }
    private fun at(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun tap(label: String) = at(hasText(label) and hasClickAction() and isEnabled()).performClick()
    private fun opener() {
        ui.openCachedShelf()
        ui.onNodeWithTag("shelf_cached_list").performScrollToNode(hasTestTag("media_folder_entry"))
        at(hasTestTag("media_folder_entry")).performClick()
    }
    private fun rootAction(tree: Uri, label: String) {
        val row = hasTestTag("media_root:$tree")
        ui.onNodeWithTag("media_folder_list").performScrollToNode(row)
        at(hasAnyAncestor(row) and hasText(label) and hasClickAction()).performClick()
    }
    private fun picker(select: Boolean) {
        ui.waitUntil(15_000) { inst.uiAutomation.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        ui.pickDocumentNode { it.text?.toString() == android.os.Build.MODEL &&
            generateSequence(it) { n -> n.parent }.any { n -> n.viewIdResourceName?.endsWith("/roots_list") == true } }
        if (!select) {
            ui.waitUntil(5000) { inst.uiAutomation.rootInActiveWindow?.findAccessibilityNodeInfosByText("Android").orEmpty().isNotEmpty() }
            repeat(8) {
                val top = Shell.run("dumpsys activity activities").lineSequence().firstOrNull { "topResumedActivity=" in it }.orEmpty()
                if ("documentsui" !in top) {
                    ui.waitUntil(5000) { inst.uiAutomation.rootInActiveWindow?.packageName == ctx.packageName }
                    return
                }
                Shell.run("input keyevent KEYCODE_BACK")
                android.os.SystemClock.sleep(450)
            }
            error("系统目录选择器未返回应用")
        }
        ui.pickDocumentNode { it.text?.toString() == "Download" }
        ui.pickDocumentNode { it.text?.toString() == root }
        ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("use this folder", "使用此文件夹", "使用此文件夹内的文件") }
        ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("allow", "允许") }
    }
    private fun scan(count: Int, same: Int) {
        tap("扫描文件夹")
        at(hasText("待审核 $count 项 · 未变化 $same 项"))
    }
    private fun review(path: String, confirm: Boolean = true) {
        val row = hasTestTag("folder_file:$path")
        ui.onNodeWithTag("media_folder_list").performScrollToNode(row)
        at(hasAnyAncestor(row) and hasText("审核入库") and hasClickAction()).performClick()
        tap(if (confirm) "确认入库" else "取消")
    }
    private fun accept(path: String) {
        review(path)
        at(hasText("已入库：$path"))
    }
    private fun json(path: String) = runBlocking { gateway.httpText(ep.port, path).parsed() }
    private fun binary(path: String): ByteArray {
        val c = Export.openLocalGet(ep.port, ep.token, path, 8000)
        return try { check(c.responseCode == 200); c.inputStream.use { it.readBytes() } } finally { c.disconnect() }
    }
    private fun readNovel(hash: String, text: String) {
        assertTrue(json(bookPath("local_$hash", "/chapter/1")).getString("content").contains(text))
    }
    private fun asset(name: String) = inst.context.assets.open(name).use { it.readBytes() }
    private fun shot(label: String, visibleText: String) {
        ui.onNodeWithText(visibleText).assertIsDisplayed()
        ui.waitForIdle()
        // Dialogs and DocumentsUI have separate surfaces. Let the system finish their transition.
        inst.uiAutomation.waitForIdle(500, 5000)
        android.os.SystemClock.sleep(400)
        val bmp = inst.uiAutomation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null), "folder064-$label.png").outputStream().use {
            assertTrue(bmp.compress(Bitmap.CompressFormat.PNG, 100, it))
        } } finally { bmp.recycle() }
    }

    @Test fun persistTreeScanReviewRevokeAndKeepOriginalsAndBooks() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val phase = args.getString("folderCold")
        val marker = File(ctx.cacheDir, "folder-verify-$id.json")
        val before = store.all().filterNot { phase == "verify" && it.label == root }.map { it.tree }.toSet()
        var retain = false
        val first = "第一章 测站\n北岸记录 A $id".toByteArray()
        val changed = "第一章 测站\n北岸记录 B $id".toByteArray()
        val south = "第一章 浮标\n南岸记录 $id".toByteArray()
        val other = "第一章 海流\n新添观测 $id".toByteArray()
        val epub = asset("narrated-tides.epub")
        val clips = listOf("harbour.mp3", "harbour.m4b").associateWith(::asset)
        val cbz = ByteArrayOutputStream().use { bytes ->
            ZipOutputStream(bytes).use { zip ->
                zip.putNextEntry(ZipEntry("$id.png"))
                val bitmap = Bitmap.createBitmap(13, 17, Bitmap.Config.ARGB_8888)
                try { bitmap.eraseColor(0xff204878.toInt()); check(bitmap.compress(Bitmap.CompressFormat.PNG, 100, zip)) }
                finally { bitmap.recycle() }
            }
            bytes.toByteArray()
        }
        try {
            if (phase == "verify") {
                val receipt = JSONObject(marker.readText())
                val tree = Uri.parse(receipt.getString("tree"))
                fun saved(field: String) = receipt.getJSONArray(field).let { a -> List(a.length()) { a.getString(it) } }
                documents.addAll(saved("media").map(Uri::parse)); novels.addAll(saved("novels"))
                audio.addAll(saved("audio")); comic = receipt.getString("comic")
                assertNotEquals(receipt.getInt("pid"), android.os.Process.myPid())
                assertTrue(store.authorized(tree))
                opener(); rootAction(tree, "查看目录"); scan(0, 7)
                removeAndReadBack(tree, before, Uri.parse(receipt.getString("north")), changed, epub, clips)
                return
            }
            // Keep the normal downloaded shelf present independently of the reviewed directory.
            val seed = File.createTempFile("测站索引-$id-", ".txt", ctx.cacheDir)
            try {
                seed.writeText("第一章 起点\n观测索引 $id")
                novels += runBlocking { uploadDocument(ctx, ep, Uri.fromFile(seed), "/api/books/import?filename=" + Uri.encode(seed.name)) }.getString("key")
            } finally { seed.delete() }
            val northUri = publish("北岸/日志.txt", first, "text/plain")
            publish("南岸/日志.txt", south, "text/plain")
            publish("北岸/readme.csv", byteArrayOf(65), "text/csv")
            ui.activityRule.scenario.recreate()
            opener()
            tap("授权文件夹"); picker(false)
            at(hasText("授权文件夹") and isEnabled())
            assertEquals(before, store.all().map { it.tree }.toSet())
            tap("授权文件夹"); picker(true)
            at(hasText("已授权，可扫描此目录。"))
            val tree = store.all().single { it.tree !in before }.tree
            assertTrue(resolver.persistedUriPermissions.single { it.uri == tree }.isReadPermission)
            scan(2, 0)
            shot("同名分目录", "南岸/日志.txt")
            review("北岸/日志.txt", false)
            assertEquals(404, runBlocking { gateway.httpText(ep.port, bookPath("local_" + sha(first))).code })
            novels += listOf(first, changed, south, other).map { "local_" + sha(it) }
            accept("北岸/日志.txt"); accept("南岸/日志.txt")
            scan(0, 2)
            // Reopening reloads the persisted grant and both imported fingerprints.
            tap("返回"); tap("返回"); ui.activityRule.scenario.recreate(); opener()
            rootAction(tree, "查看目录"); scan(0, 2)
            resolver.openOutputStream(northUri, "wt")!!.use { it.write(changed) }
            publish("北岸/航次/新记录.txt", other, "text/plain")
            scan(2, 1)
            at(hasText("已变更", substring = true)); shot("重扫", "北岸/航次/新记录.txt")
            // A different same-length document after review must await a new scan.
            resolver.openOutputStream(northUri, "wt")!!.use { it.write(first) }
            review("北岸/日志.txt")
            at(hasText("文件已变化，请重新扫描并核对。"))
            resolver.openOutputStream(northUri, "wt")!!.use { it.write(changed) }
            scan(2, 1); accept("北岸/日志.txt"); accept("北岸/航次/新记录.txt")
            readNovel(sha(first), "北岸记录 A"); readNovel(sha(changed), "北岸记录 B")
            readNovel(sha(south), "南岸记录"); readNovel(sha(other), "新添观测")
            val extra = mutableListOf<Pair<String, Uri>>()
            if (runBlocking { gateway.httpText(ep.port, bookPath("local_" + sha(epub))).code } == 404)
                novels += "local_" + sha(epub)
            extra += "图书" to publish("图书/海港.epub", epub, "application/epub+zip")
            comic = sha(cbz)
            extra += "图书" to publish("图书/图册.cbz", cbz, "application/vnd.comicbook+zip")
            val existingAudio = runBlocking { loadAudiobooks(gateway, ep) }.map { it.id }
            for ((name, bytes) in clips) {
                if (sha(bytes) !in existingAudio) audio += sha(bytes)
                extra += "声音" to publish("声音/$name", bytes, if (name.endsWith("mp3")) "audio/mpeg" else "application/octet-stream")
            }
            scan(4, 3)
            for ((dir, uri) in extra) {
                val name = resolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)!!.use {
                    check(it.moveToFirst()); it.getString(0)
                }
                accept("$dir/$name")
            }
            scan(0, 7)
            resolver.releasePersistableUriPermission(tree, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            tap("返回"); rootAction(tree, "查看目录")
            at(hasText("目录授权已失效，请重新授权。")); shot("撤权", "重新授权")
            tap("重新授权"); picker(false)
            assertFalse(store.authorized(tree))
            tap("重新授权"); picker(true)
            at(hasText("已授权，可扫描此目录。")); scan(0, 7)
            if (phase == "prepare") {
                marker.writeText(JSONObject().put("pid", android.os.Process.myPid()).put("tree", tree.toString())
                    .put("media", JSONArray(documents.map { it.toString() })).put("novels", JSONArray(novels.toList()))
                    .put("comic", comic).put("audio", JSONArray(audio.toList())).put("north", northUri.toString()).toString())
                retain = true
                return
            }
            removeAndReadBack(tree, before, northUri, changed, epub, clips)
        } finally {
            ui.activityRule.scenario.close()
            if (!retain) {
                store.all().filter { it.tree !in before && it.label == root }.forEach { runBlocking { store.forget(it.tree) } }
                documents.forEach { resolver.delete(it, null, null) }
                Shell.run("rm -rf /sdcard/Download/$root")
                novels.forEach { SelfTestBook(it).cleanupFixtureOnly() }
                if (comic.isNotEmpty()) SelfTestComic(source = "local_cbz", comicId = comic).cleanupFixtureOnly()
                removeFixtureAudio()
                marker.delete()
            }
            gateway.close()
        }
    }

    private fun removeAndReadBack(tree: Uri, before: Set<Uri>, northUri: Uri, changed: ByteArray,
                                  epub: ByteArray, clips: Map<String, ByteArray>) {
        fun originals() = documents.associateWith { uri ->
            resolver.openInputStream(uri)!!.use { sha(it.readBytes()) }
        }
        val expected = originals()
        tap("返回"); rootAction(tree, "移除绑定"); tap("取消"); assertTrue(store.authorized(tree))
        rootAction(tree, "移除绑定"); tap("确认移除"); at(hasText("已移除目录绑定。"))
        assertFalse(store.authorized(tree))
        assertEquals(before, MediaFolders(ctx).all().map { it.tree }.toSet())
        assertEquals(expected, originals())
        assertArrayEquals(changed, resolver.openInputStream(northUri)!!.use { it.readBytes() })
        readNovel(sha(changed), "北岸记录 B"); readNovel(sha(epub), "潮水上涨")
        val manga = "/api/manga/local_cbz/$comic"
        val chapter = json(manga).getJSONArray("chapters").getJSONObject(0).getString("id")
        val bytes = binary("$manga/chapter/$chapter/img/0")
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size).also { assertEquals(13, it.width); it.recycle() }
        clips.values.forEach { assertArrayEquals(it, binary("/api/audiobooks/${sha(it)}/audio")) }
    }

    private fun removeFixtureAudio() {
        val root = File(OfflineStore.runtimeDir(ctx), "audiobooks")
        if (audio.isEmpty() || !File(root, "shelf.sqlite3").exists()) return
        val blobs = mutableSetOf<String>()
        SQLiteDatabase.openDatabase(File(root, "shelf.sqlite3").path, null, SQLiteDatabase.OPEN_READWRITE).use { db ->
            db.beginTransaction()
            try {
                for (key in audio) {
                    db.rawQuery("SELECT blob FROM books WHERE id=? UNION SELECT token FROM previews WHERE id=?",
                        arrayOf(key, key)).use { while (it.moveToNext()) blobs += it.getString(0) }
                    db.delete("books", "id=?", arrayOf(key))
                    db.delete("previews", "id=?", arrayOf(key))
                }
                db.setTransactionSuccessful()
            } finally { db.endTransaction() }
        }
        blobs.filter { it.matches(Regex("[0-9a-f]{32}")) }.forEach { File(File(root, "media"), it).delete() }
    }
}
