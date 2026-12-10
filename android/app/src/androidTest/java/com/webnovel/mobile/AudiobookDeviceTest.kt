package com.webnovel.mobile

import android.content.ContentValues
import android.database.sqlite.SQLiteDatabase
import android.net.Uri
import android.os.SystemClock
import android.provider.MediaStore
import android.util.Log
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest

/** Run on a fresh QA AVD. The two original files come from the shared importer's fixtures. */
class AudiobookDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx = inst.targetContext
    private val gateway = EngineGateway(ctx)
    private lateinit var ep: EngineEndpoint
    private val documents = mutableListOf<Uri>()
    private val ownedEditions = mutableListOf<String>()

    private fun file(name: String, bytes: ByteArray, mime: String): String {
        val r = ctx.contentResolver
        val uri = requireNotNull(r.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }))
        documents += uri
        requireNotNull(r.openOutputStream(uri)).use { it.write(bytes) }
        r.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
        return requireNotNull(r.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)).use {
            check(it.moveToFirst()); it.getString(0)
        }
    }

    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 25_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun click(text: String) = node(hasText(text) and hasClickAction() and isEnabled()).performClick()
    private fun shelf(m: SemanticsMatcher): SemanticsNodeInteraction {
        val list = hasTestTag("shelf_cached_list")
        ui.waitUntil(35_000) {
            ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty() ||
                ui.onAllNodes(hasText("书架还是空的")).fetchSemanticsNodes().isNotEmpty()
        }
        if (ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty()) {
            ui.onNodeWithText("已缓存").performClick()
            node(list).performScrollToNode(m)
        } else node(m).performScrollTo()
        return node(m)
    }
    private fun pick(name: String?) {
        shelf(hasTestTag("import_audiobook")).performClick()
        val system = inst.uiAutomation
        ui.waitUntil(15_000) { system.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        system.waitForIdle(200, 5000)
        if (name == null) Shell.run("input keyevent KEYCODE_BACK") else {
            if (system.rootInActiveWindow?.findAccessibilityNodeInfosByText(name).orEmpty().none { it.text?.toString() == name }) {
                ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
                ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
            }
            ui.pickDocumentNode { it.text?.toString() == name }
        }
        ui.waitUntil(15_000) { system.rootInActiveWindow?.packageName == ctx.packageName }
    }
    private fun books() = runBlocking { loadAudiobooks(gateway, ep) }
    private fun book(id: String) = books().single { it.id == id }
    private fun realAudio() = Shell.run("dumpsys audio").lineSequence().any {
        it.trimStart().startsWith("AudioPlaybackConfiguration") && "u/pid:${ctx.applicationInfo.uid}/" in it &&
            "state:started" in it && "USAGE_MEDIA" in it
    }
    private fun open(id: String) {
        ui.waitUntil(15_000) { ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty() }
        shelf(hasTestTag("audio_book:$id")).performClick()
        node(hasTestTag("audio_play") and isEnabled())
        assertFalse(realAudio())
    }
    private fun digest(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes)
        .joinToString("") { "%02x".format(it) }

    @After fun clean() {
        ui.activityRule.scenario.close()
        documents.forEach { ctx.contentResolver.delete(it, null, null) }
        gateway.close()
        // Only receipts and media created from the two initially absent fixture IDs.
        val root = File(OfflineStore.runtimeDir(ctx), "audiobooks")
        val dbFile = File(root, "shelf.sqlite3")
        if (ownedEditions.isNotEmpty() && dbFile.exists()) {
            val tokens = mutableSetOf<String>()
            SQLiteDatabase.openDatabase(dbFile.path, null, SQLiteDatabase.OPEN_READWRITE).use { db ->
                db.beginTransaction()
                try {
                    for (id in ownedEditions) {
                        val args = arrayOf(id)
                        db.rawQuery("SELECT blob FROM books WHERE id=? UNION SELECT token FROM previews WHERE id=?",
                            arrayOf(id, id)).use { rows -> while (rows.moveToNext()) tokens += rows.getString(0) }
                        db.delete("pauses", "book_id=?", args)
                        db.delete("books", "id=?", args)
                        db.delete("previews", "id=?", args)
                    }
                    db.setTransactionSuccessful()
                } finally { db.endTransaction() }
            }
            tokens.filter { it.matches(Regex("[0-9a-f]{32}")) }.forEach { File(File(root, "media"), it).delete() }
        }
    }

    private fun stopFor(id: String, seconds: Long) {
        val mark = JSONObject().put("revision", book(id).revision).put("position_ms", 7200)
            .put("speed", 0.5).put("paused", true)
        runBlocking { gateway.httpPost(ep.port, "/api/audiobooks/$id/progress", mark.toString()).parsed() }
        // Age only this fixture's pause. Playback and position saves use the public UI.
        val file = File(OfflineStore.runtimeDir(ctx), "audiobooks/shelf.sqlite3")
        SQLiteDatabase.openDatabase(file.path, null, SQLiteDatabase.OPEN_READWRITE).use { db ->
            assertEquals(1, db.update("pauses", ContentValues().apply {
                put("at_ms", System.currentTimeMillis() - seconds * 1000)
            }, "book_id=?", arrayOf(id)))
        }
    }

    private fun listenAndPause(id: String, range: LongRange): Long {
        click("播放")
        ui.waitUntil(5_000) { realAudio() }
        SystemClock.sleep(320)
        click("暂停")
        ui.waitUntil(6_000) { !realAudio() && book(id).position in range }
        return book(id).position
    }

    @Test fun nestedDaisyClipCanBeSelectedAndResumed() =
        verifyDaisyPlayback("harbour-daisy.zip", listOf(3))

    @Test fun damagedDaisySectionsDoNotPreventPlayback() =
        verifyDaisyPlayback("harbour-damaged.zip", listOf(3, 7, 8, 9))

    private fun verifyDaisyPlayback(asset: String, unavailable: List<Int>) {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val bytes = inst.context.assets.open(asset).use { it.readBytes() }
        val id = digest(bytes)
        check(books().none { it.id == id })
        ownedEditions += id
        pick(file("航海录音.zip", bytes, "application/zip"))
        click("确认入架")
        ui.waitUntil(15_000) { books().any { it.id == id } }
        open(id)
        val list = node(hasTestTag("audiobook_player"))
        for (index in unavailable) {
            val tag = hasTestTag("audio_chapter:$index")
            list.performScrollToNode(tag)
            node(tag).assertIsNotEnabled()
        }
        list.performScrollToNode(hasTestTag("audio_chapter:5"))
        node(hasTestTag("audio_chapter:5") and hasText("海湾")).performClick()
        ui.waitUntil(6000) { book(id).position == 1000L }
        list.performScrollToIndex(0)
        node(hasTestTag("audio_play") and isEnabled())
        val paused = listenAndPause(id, 1050L..2999L)
        click("← 返回")
        open(id)
        assertEquals(paused, book(id).position)
        click("播放")
        ui.waitUntil(5000) { realAudio() }
        ui.waitUntil(9000) { !realAudio() && book(id).position == 5000L }
    }

    @Test fun resumeAfterLongPauseStartsAudioAtChapterBoundaryAndRespectsManualSeek() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val bytes = inst.context.assets.open("harbour.m4b").use { it.readBytes() }
        val id = digest(bytes)
        check(books().none { it.id == id })
        ownedEditions += id
        val prefs = ctx.getSharedPreferences("audiobook_player", android.content.Context.MODE_PRIVATE)
        val prior = prefs.all["rewind_ms"] as? Int
        try {
            prefs.edit().remove("rewind_ms").commit()
            pick(file("回听样本.m4b", bytes, "application/octet-stream"))
            click("确认入架")
            ui.waitUntil(12_000) { books().any { it.id == id } }
            stopFor(id, 120)
            open(id)
            node(hasTestTag("audio_clock") and hasText(audioTime(7200L), substring = true))
            click("续听时回听 · 关闭")
            click("最多 5 秒")
            assertEquals(7200L, book(id).position)
            val longPause = listenAndPause(id, 3250L..4700L)
            click("← 返回")
            stopFor(id, 15)
            open(id)
            node(hasText("续听时回听 · 最多 5 秒"))
            val shortPause = listenAndPause(id, 4800L..7000L)
            assertTrue(shortPause > longPause)
            node(hasTestTag("audio_chapter:0")).performClick()
            ui.waitUntil(5_000) { book(id).position == 0L }
            val manual = listenAndPause(id, 1L..1500L)
            click("← 返回")
            val mp3 = inst.context.assets.open("harbour.mp3").use { it.readBytes() }
            val bare = digest(mp3)
            check(books().none { it.id == bare })
            ownedEditions += bare
            pick(file("无章标样本.mp3", mp3, "audio/mpeg"))
            click("确认入架")
            ui.waitUntil(12_000) { books().any { it.id == bare } }
            stopFor(bare, 120)
            open(bare)
            val cap = listenAndPause(bare, 2200L..3600L)
            Log.i("Audio170", "saved=7200 short=$shortPause chapterBound=$longPause manual=$manual mp3Cap=$cap")
        } finally {
            prefs.edit().apply { if (prior == null) remove("rewind_ms") else putInt("rewind_ms", prior) }.commit()
        }
    }

    @Test fun safPreviewAndRealDecodingAcrossEditionsChaptersAndRevisionConflict() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val start = books()
        val tagged = inst.context.assets.open("harbour.m4b").use { it.readBytes() }
        val bare = inst.context.assets.open("harbour.mp3").use { it.readBytes() }
        val m4b = digest(tagged)
        val mp3 = digest(bare)
        check(start.none { it.id == m4b || it.id == mp3 }) { "请使用未导入过样本的隔离书库" }
        ownedEditions += listOf(m4b, mp3)
        val taggedName = file("海港手记.m4b", tagged, "application/octet-stream")
        val bareName = file("海港手记.mp3", bare, "audio/mpeg")
        val broken = file("无音轨.mp3", "invalid audio".toByteArray(), "audio/mpeg")
        pick(null)
        assertEquals(start, books())
        pick(broken)
        click("知道了")
        assertEquals(start, books())
        pick(taggedName)
        node(hasText("确认入架"))
        assertEquals(start, books())
        click("取消")
        ui.waitUntil(10_000) { ui.onAllNodesWithText("确认入架").fetchSemanticsNodes().isEmpty() }
        assertEquals(start, books())
        pick(taggedName)
        click("确认入架")
        open(m4b)
        val initial = book(m4b)
        assertEquals(9_000L, initial.duration)
        assertEquals(0L, initial.revision)
        assertEquals(listOf(0L, 3250L), initial.chapters.map { it.start })
        node(hasTestTag("audio_chapter:1")).performClick()
        ui.waitUntil(10_000) { book(m4b).position == 3250L }
        assertFalse(realAudio())
        click("1.0 倍速"); click("1.5 倍")
        click("播放")
        ui.waitUntil(4_000) { realAudio() }
        SystemClock.sleep(850)
        click("暂停")
        ui.waitUntil(5_000) { book(m4b).position in 4000..6900 && !realAudio() }
        val paused = book(m4b)
        assertEquals(1.5f, paused.speed)
        click("← 返回")
        open(m4b)
        node(hasTestTag("audio_clock") and hasText(audioTime(paused.position), substring = true))
        click("播放")
        ui.waitUntil(4_000) { realAudio() }
        SystemClock.sleep(420)
        click("暂停")
        ui.waitUntil(5_000) { book(m4b).position > paused.position + 300 }
        val before = book(m4b)
        // A second client writes while this visit holds the older revision.
        runBlocking {
            gateway.httpPost(ep.port, "/api/audiobooks/$m4b/progress", JSONObject()
                .put("position_ms", 1800).put("speed", 1.25).put("revision", before.revision).toString()).parsed()
        }
        node(hasTestTag("audio_chapter:1")).performClick()
        node(hasText("其他端已更新续听位置，请重新加载。"))
        assertEquals(1800L, book(m4b).position)
        click("重新加载")
        node(hasTestTag("audio_play") and isEnabled())
        node(hasText("1.25 倍速"))
        click("← 返回")
        pick(taggedName); click("确认入架")
        ui.waitUntil(10_000) { ui.onAllNodesWithText("确认入架").fetchSemanticsNodes().isEmpty() }
        assertEquals(1800L, book(m4b).position)
        pick(bareName); click("确认入架")
        open(mp3)
        val separate = book(mp3)
        assertEquals(initial.title, separate.title)
        assertTrue(separate.chapters.isEmpty())
        ui.onNodeWithTag("audio_chapter:0").assertDoesNotExist()
        click("播放")
        ui.waitUntil(6_000) { realAudio() }
        SystemClock.sleep(700)
        click("暂停")
        ui.waitUntil(6_000) { book(mp3).position > 400 && !realAudio() }
        // Activity recreation while playing must save the decoder clock and return paused.
        val oldMp3 = book(mp3).position
        click("播放")
        ui.waitUntil(5_000) { realAudio() }
        SystemClock.sleep(600)
        ui.activityRule.scenario.recreate()
        node(hasTestTag("audio_play") and isEnabled() and hasText("播放"))
        ui.waitUntil(8_000) { book(mp3).position > oldMp3 + 250 && !realAudio() }
        click("← 返回")
        assertEquals(1800L, book(m4b).position)
        assertEquals(start.size + 2, books().size)
        for (id in listOf(m4b, mp3)) shelf(hasTestTag("audio_book:$id")).assertExists()
        Log.i("Audio127", "M4B chapter=3250 paused=${paused.position} resumed=${before.position} " +
            "conflict=1800 MP3=${book(mp3).position} independent titles=${initial.title}")
    }
}
