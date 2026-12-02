package com.webnovel.mobile

import android.net.Uri
import android.content.ContentValues
import android.database.sqlite.SQLiteDatabase
import android.provider.MediaStore
import android.view.View
import android.view.ViewGroup
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit

class NovelAudioPairDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private lateinit var web: WebView

    private fun findWeb(view: View): WebView? {
        if (view is WebView) return view
        if (view is ViewGroup) for (i in 0 until view.childCount) findWeb(view.getChildAt(i))?.let { return it }
        return null
    }

    private fun js(code: String): String {
        val q = ArrayBlockingQueue<String>(1)
        inst.runOnMainSync { web.evaluateJavascript(code) { q.offer(it) } }
        return requireNotNull(q.poll(5, TimeUnit.SECONDS))
    }

    private fun until(code: String) = ui.waitUntil(code, 30_000) { js(code) == "true" }

    private fun tap(selector: String) {
        val point = js("""(() => {const b = document.querySelector('$selector'); b.scrollIntoView({block:'center'});
            const r=b.getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2,devicePixelRatio];})()""")
        val coords = org.json.JSONArray(point)
        val screen = IntArray(2)
        inst.runOnMainSync { web.getLocationOnScreen(screen) }
        Shell.run("input tap " + (screen[0]+coords.getDouble(0)*coords.getDouble(2)).toInt() + " " +
            (screen[1]+coords.getDouble(1)*coords.getDouble(2)).toInt())
    }

    private fun enter() {
        ui.onNodeWithText("目录").performClick()
        ui.onNodeWithTag("audio_pair_entry").performClick()
        ui.waitUntil("音轨配对页", 25_000) {
            var result: WebView? = null
            inst.runOnMainSync { result = WindowInspector.getGlobalWindowViews().firstNotNullOfOrNull(::findWeb) }
            result?.let { web = it } != null
        }
        until("document.querySelector('#workspace')?.hidden === false")
    }

    @Test fun nativeReaderStreamsTimedParagraphAndReopensSavedPair() {
        val ctx = inst.targetContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val engine = EngineGateway(ctx)
        val ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
        val title = "测绘手记-" + UUID.randomUUID().toString().take(8)
        val file = File(ctx.cacheDir, "$title.txt")
        file.writeText("第一章 港湾\n海图校准。\n航标闪烁。")
        val key = try {
            runBlocking { uploadDocument(ctx, ep, Uri.fromFile(file), "/api/books/import?filename=" + Uri.encode(file.name)) }.getString("key")
        } finally { file.delete() }
        val sample = inst.context.assets.open("harbour.mp3").use { it.readBytes() }
        val audioId = MessageDigest.getInstance("SHA-256").digest(sample).joinToString("") { "%02x".format(it) }
        val existing = runBlocking { loadAudiobooks(engine, ep) }.any { it.id == audioId }
        try {
            ui.activityRule.scenario.recreate()
            ui.openCachedNovel(title)
            ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
            ui.waitUntil(25_000) { ui.onAllNodesWithTag("novel_chapter_body").fetchSemanticsNodes().isNotEmpty() }
            enter()
            val audioName = "配对测试-" + UUID.randomUUID().toString().take(8) + ".mp3"
            val resolver = ctx.contentResolver
            val sampleUri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, audioName)
                put(MediaStore.MediaColumns.MIME_TYPE, "audio/mpeg")
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }))
            try {
                requireNotNull(resolver.openOutputStream(sampleUri)).use { it.write(sample) }
                resolver.update(sampleUri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
                js("document.querySelector('#upload').closest('details').open = true")
                tap("#upload")
                val system = inst.uiAutomation
                ui.waitUntil(15_000) { system.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
                system.waitForIdle(200, 5000)
                if (system.rootInActiveWindow?.findAccessibilityNodeInfosByText(audioName).orEmpty().none { it.text?.toString() == audioName }) {
                    ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
                    ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
                }
                ui.pickDocumentNode { it.text?.toString() == audioName }
                until("!document.querySelector('#confirm-track').disabled")
            } finally { resolver.delete(sampleUri, null, null) }
            until("!document.querySelector('#confirm-track').disabled")
            js("document.querySelector('#confirm-track').click()")
            until("document.querySelector('#message').textContent.includes('已选中音轨')")
            js("""document.querySelector('#vtt').value = 'WEBVTT\n\n00:00.000 --> 00:03.000\n海图校准。\n\n00:03.000 --> 00:07.000\n航标闪烁。';
                document.querySelector('#vtt-save').click()""")
            until("document.querySelector('#message').textContent.includes('配对已保存')")
            tap("#play")
            until("!document.querySelector('audio').paused && document.querySelector('audio').currentTime > .1")
            until("document.querySelector('[aria-current]')?.textContent.includes('海图校准。') === true")
            js("document.querySelector('#next').click()")
            until("document.querySelector('[aria-current]')?.textContent.includes('航标闪烁。') === true")
            ui.onNodeWithText("返回本章").performClick()
            enter()
            assertEquals("true", js("document.querySelector('#message').textContent.includes('已载入本章配对')"))
            js("document.querySelector('#remove').click()")
            until("document.querySelector('#message').textContent.includes('已撤销')")
        } finally {
            ui.activityRule.scenario.close()
            runBlocking { engine.httpDelete(ep.port, bookPath(key)) }
            engine.close()
            if (!existing) removeTestAudio(File(OfflineStore.runtimeDir(ctx), "audiobooks"), audioId)
        }
    }

    private fun removeTestAudio(root: File, id: String) {
        val file = File(root, "shelf.sqlite3")
        if (!file.exists()) return
        val tokens = mutableListOf<String>()
        SQLiteDatabase.openDatabase(file.path, null, SQLiteDatabase.OPEN_READWRITE).use { db ->
            db.beginTransaction()
            try {
                db.rawQuery("SELECT blob FROM books WHERE id=? UNION SELECT token FROM previews WHERE id=?",
                    arrayOf(id, id)).use { rows -> while (rows.moveToNext()) tokens += rows.getString(0) }
                db.delete("books", "id=?", arrayOf(id))
                db.delete("previews", "id=?", arrayOf(id))
                db.setTransactionSuccessful()
            } finally { db.endTransaction() }
        }
        tokens.filter { it.matches(Regex("[0-9a-f]{32}")) }.forEach { File(File(root, "media"), it).delete() }
    }
}
