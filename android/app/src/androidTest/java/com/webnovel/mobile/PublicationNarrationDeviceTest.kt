package com.webnovel.mobile

import android.graphics.Bitmap
import android.media.AudioManager
import android.net.Uri
import android.util.Log
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream
import java.util.zip.ZipEntry
import kotlin.math.roundToInt

class PublicationNarrationDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val gateway by lazy { EngineGateway(ctx) }
    private val audio get() = ctx.getSystemService(AudioManager::class.java)
    private lateinit var ep: EngineEndpoint
    private lateinit var web: WebView
    private var key = ""
    private val directory get() = File(OfflineStore.runtimeDir(ctx), "books/$key")
    private val prefs get() = ctx.getSharedPreferences("publication_narration", 0)

    @Before fun setup() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
    }
    @After fun cleanup() {
        ui.activityRule.scenario.close()
        if (key.isNotEmpty()) {
            prefs.all.keys.filter { JSONArray(it).getString(0) == key }.forEach { prefs.edit().remove(it).commit() }
            runBlocking { gateway.httpDelete(ep.port, bookPath(key)) }
        }
        gateway.close()
    }
    private fun importBook(silent: Boolean = false, wholeDocument: Boolean = false) {
        // Same two actual PCM tracks and split spine chapters as tests/test_epub_narration.py.
        val f = File.createTempFile("narration-", ".epub", ctx.cacheDir)
        try {
            inst.context.assets.open("narrated-tides.epub").use { source ->
                if (!silent && !wholeDocument) f.outputStream().use { source.copyTo(it) }
                else ZipInputStream(source).use { zip -> ZipOutputStream(f.outputStream()).use { out ->
                    while (true) {
                        val entry = zip.nextEntry ?: break
                        out.putNextEntry(ZipEntry(entry.name))
                        if (wholeDocument && entry.name.endsWith("/end.smil")) out.write(zip.readBytes().decodeToString()
                            .replace("end.xhtml#final", "end.xhtml").toByteArray())
                        else if (silent && entry.name.endsWith(".opf")) out.write(zip.readBytes().decodeToString()
                            .replace(Regex(" media-overlay=\"[^\"]+\""), "").toByteArray())
                        else zip.copyTo(out)
                        out.closeEntry()
                    }
                } }
            }
            key = runBlocking { uploadDocument(ctx, ep, Uri.fromFile(f), "/api/books/import?filename=sample.epub") }.getString("key")
        } finally { f.delete() }
        // A pre-upgrade library has the original and ordinary chapter rows, without an overlay index.
        val file = File(directory, "_state.json")
        val state = JSONObject(file.readText())
        val rows = state.getJSONArray("chapters")
        state.put("chapters", JSONArray().also { old ->
            for (i in 0 until rows.length()) {
                val row = rows.getJSONObject(i)
                old.put(JSONObject().put("name", row.getString("name")).put("url", row.getString("url")))
            }
        })
        file.writeText(state.toString())
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel("潮汐旁白")
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        tag("novel_chapter_body")
    }
    private fun find(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 20_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun tag(s: String) = find(hasTestTag(s))
    private fun tap(s: String) = find(hasText(s) and hasClickAction() and isEnabled()).performClick()
    private fun back() = inst.sendKeyDownUpSync(KeyEvent.KEYCODE_BACK)
    private fun attach() {
        fun scan(v: View): WebView? {
            if (v is WebView) return v
            if (v is ViewGroup) for (i in 0 until v.childCount) scan(v.getChildAt(i))?.let { return it }
            return null
        }
        ui.waitUntil("出版 WebView", 15_000) {
            var found: WebView? = null
            inst.runOnMainSync { found = WindowInspector.getGlobalWindowViews().firstNotNullOfOrNull(::scan) }
            found?.let { web = it } != null
        }
    }
    private fun js(s: String): String {
        val result = ArrayBlockingQueue<String>(1)
        inst.runOnMainSync { web.evaluateJavascript(s) { result.offer(it) } }
        return requireNotNull(result.poll(4, TimeUnit.SECONDS))
    }
    private fun open() {
        tag("novel_speech_open").performClick()
        tap("同步旁白")
        tag("publisher_narration")
        attach()
    }
    private fun marked(text: String) {
        ui.waitUntil("高亮 $text", 12_000) {
            js("document.querySelector('main[data-narration-current],main [data-narration-current]')?.textContent?.trim()") == JSONObject.quote(text)
        }
        tag("narration_sentence").assertTextEquals(text)
    }
    private fun active(value: Boolean) {
        ui.waitUntil("系统音轨活动=$value", 5000) { audio.isMusicActive == value }
    }
    private fun tapSentence(sentence: String) {
        val node = "Array.from(document.querySelectorAll('main [tabindex]')).find(e=>e.textContent==="+JSONObject.quote(sentence)+")"
        val r = JSONArray(js("(()=>{const e=$node;e.scrollIntoView({block:'center'});const r=e.getBoundingClientRect();return [(r.left+r.width/2)*devicePixelRatio,(r.top+r.height/2)*devicePixelRatio]})()"))
        val origin = IntArray(2)
        inst.runOnMainSync { web.getLocationOnScreen(origin) }
        Shell.run("input tap ${origin[0]+r.getDouble(0).roundToInt()} ${origin[1]+r.getDouble(1).roundToInt()}")
    }
    private fun shot(name: String) {
        val bmp = inst.uiAutomation.takeScreenshot()
        val folder = File(ctx.getExternalFilesDir(null), "narration-052").apply { mkdirs() }
        try { File(folder, "${ctx.resources.configuration.screenWidthDp}dp-$name.png").outputStream().use {
            check(bmp.compress(Bitmap.CompressFormat.PNG, 100, it))
        } } finally { bmp.recycle() }
    }
    private fun place(): JSONObject = JSONObject(prefs.all.entries.first { JSONArray(it.key).getString(0) == key }.value as String)
    private fun firstTrack(): PublicationTrack {
        val ch = JSONObject(File(directory, "_state.json").readText()).getJSONArray("chapters").getJSONObject(0).getString("url")
        return runBlocking {
            val doc = gateway.httpText(ep.port, bookPath(key, "/publisher-layout?chapter_url=" + Uri.encode(ch))).parsed().getString("document")
            PublicationTrack(gateway.httpText(ep.port, bookPath(key, "/narration?document=" + Uri.encode(doc))).parsed(), key, doc)
        }
    }
    @Test fun tapSeeksRealAudioPauseReopenThenFollowBothTracksAndEndOfLastDocument() {
        importBook()
        val timeline = firstTrack()
        assertEquals(700, timeline.cues[1].begin)
        assertNotEquals(timeline.cues[1].src, timeline.cues[2].src)
        open()
        marked("潮水上涨。")
        active(false)
        tapSentence("浮标摇动。")
        active(true)
        marked("浮标摇动。")
        ui.waitUntil("媒体时钟越过第二句起点", 2000) {
            val bar = ui.onNodeWithTag("narration_clip_progress").fetchSemanticsNode()
            bar.config[SemanticsProperties.ProgressBarRangeInfo].current > 0.05f
        }
        tap("暂停")
        active(false)
        val saved = place()
        assertEquals(timeline.cues[1].id, saved.getString("id"))
        assertTrue("第二句实际音轨位置 $saved", saved.getInt("ms") in 701 until 1500)
        Log.i("Narration052", "原文点句后系统音轨活动，暂停位置=${saved.getInt("ms")}ms")
        shot("点句后暂停")
        back()
        tag("novel_chapter_body").assertIsDisplayed()
        open()
        marked("浮标摇动。")
        active(false)
        tap("播放")
        marked("潮水退去。")
        find(hasText("黄昏") and hasAnyAncestor(hasTestTag("publisher_layout"))).assertIsDisplayed()
        active(true)
        shot("第二音轨原句")
        marked("最后一声潮音。")
        active(true)
        find(hasText("本段旁白已结束", substring = true))
        active(false)
        shot("末轨结束")
        tap("上一章")
        marked("潮水退去。")
        active(false)
        tap("上一章")
        marked("潮水上涨。")
        tap("播放")
        active(true)
        back()
        tag("novel_chapter_body").assertIsDisplayed()
        active(false)
        assertFalse(ui.onAllNodesWithTag("publisher_layout").fetchSemanticsNodes().isNotEmpty())
    }

    @Test fun unreadableAudioCanRetryWithoutLeavingOriginalSentence() {
        importBook()
        open()
        marked("潮水上涨。")
        val original = File(directory, "original.epub")
        val held = File(directory, "original-052.held")
        check(original.renameTo(held))
        try {
            tap("播放")
            find(hasText("音轨无法播放", substring = true))
            active(false)
            marked("潮水上涨。")
            shot("音轨失败")
        } finally { check(held.renameTo(original)) }
        tap("播放")
        active(true)
        marked("浮标摇动。")
        back()
        tag("novel_chapter_body")
        active(false)
    }
    @Test fun documentLevelCueSurvivesRecreationWithoutStartingAudio() {
        importBook(wholeDocument = true)
        open()
        marked("潮水上涨。")
        tap("下一章")
        marked("潮水退去。")
        tap("下一章")
        marked("最后一声潮音。")
        assertEquals("true", js("document.querySelector('main').hasAttribute('data-narration-current')"))
        tap("播放")
        active(true)
        ui.activityRule.scenario.recreate()
        tag("publisher_narration")
        attach()
        marked("最后一声潮音。")
        active(false)
        tap("播放")
        active(true)
        tap("收起")
        active(false)
        assertEquals("true", js("!document.querySelector('[data-narration-current]')"))
    }

    @Test fun idpfCoverToNarratedChaptersSeeksIntoTheSharedAacTrack() {
        // Supply the unmodified IDPF Media Overlays edition in the isolated test app's external files.
        val sample = File(ctx.getExternalFilesDir(null), "moby-dick-mo.epub")
        Assume.assumeTrue("需要 IDPF Moby-Dick MO 样书", sample.isFile)
        key = runBlocking { uploadDocument(ctx, ep, Uri.fromFile(sample), "/api/books/import?filename=Moby-Dick.epub") }.getString("key")
        assertEquals("local_749a9de094c26bc79351722a2bf320845dc5f6af2d5bf41a96d720d723b29a4c", key)
        val rows = JSONObject(File(directory, "_state.json").readText()).getJSONArray("chapters")
        val title1 = "Chapter 1. Loomings."
        val start = (0 until rows.length()).first { rows.getJSONObject(it).getString("name") == title1 }
        fun timeline(i: Int): Pair<String, PublicationTrack> = runBlocking {
            val ch = rows.getJSONObject(i).getString("url")
            val doc = gateway.httpText(ep.port, bookPath(key, "/publisher-layout?chapter_url=" + Uri.encode(ch))).parsed().getString("document")
            doc to PublicationTrack(gateway.httpText(ep.port, bookPath(key, "/narration?document=" + Uri.encode(doc))).parsed(), key, doc)
        }
        val (firstDoc, first) = timeline(start)
        val (secondDoc, second) = timeline(start + 1)
        assertEquals(listOf(27, 13), listOf(first.cues.size, second.cues.size))
        assertEquals(first.cues.first().src, second.cues.first().src)
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel("Moby-Dick")
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        tag("novel_chapter_body")
        tap("目录")
        tag("publisher_layout_entry").performClick()
        find(hasTestTag("publisher_narration_open") and isEnabled()).performClick()
        attach()
        for (i in 0 until start) {
            val name = rows.getJSONObject(i).getString("name")
            find(hasText(name) and hasAnyAncestor(hasTestTag("publisher_layout")))
            find(hasText("本出版文档没有可播放的旁白。"))
            tap("下一章")
        }
        fun checkCurrent(track: PublicationTrack) {
            val cue = track.cues.first()
            ui.waitUntil("出版原书锚点 ${cue.anchor}", 8000) {
                js("document.querySelector('[data-narration-current]')?.id") == JSONObject.quote(cue.anchor)
            }
            tag("narration_sentence").assertTextEquals(cue.text)
        }
        fun paused(doc: String, track: PublicationTrack): Int {
            val entry = prefs.all.entries.single { JSONArray(it.key).getString(0) == key && JSONArray(it.key).getString(2) == doc }
            val record = JSONObject(entry.value as String)
            assertEquals(track.cues.first().id, record.getString("id"))
            return record.getInt("ms")
        }
        checkCurrent(first)
        tap("播放")
        active(true)
        find(hasText("正在播放", substring = true))
        tap("暂停")
        val firstMs = paused(firstDoc, first)
        assertTrue("第一章实际播放位置 $firstMs", firstMs in 24500 until 29268)
        active(false)
        tap("下一章")
        checkCurrent(second)
        active(false)
        tap("播放")
        active(true)
        find(hasText("正在播放", substring = true))
        tap("暂停")
        val secondMs = paused(secondDoc, second)
        assertTrue("第二章实际播放位置 $secondMs", secondMs in 885000 until 888500)
        active(false)
        tap("上一章")
        checkCurrent(first)
        tap("下一章")
        checkCurrent(second)
        tap("播放")
        active(true)
        ui.activityRule.scenario.moveToState(androidx.lifecycle.Lifecycle.State.STARTED)
        active(false)
        ui.activityRule.scenario.moveToState(androidx.lifecycle.Lifecycle.State.RESUMED)
        checkCurrent(second)
        val restored = paused(secondDoc, second)
        assertTrue("跨文档恢复原音轨 $secondMs -> $restored", restored >= secondMs && restored < 888500)
        Log.i("Narration052", "IDPF AAC：封面起经过 $start 个无声文档；两章实停 ${firstMs}ms、${secondMs}ms，重开后 ${restored}ms")
        shot("IDPF同轨跨章恢复")
        back()
        tag("novel_chapter_body")
        active(false)
    }

    @Test fun silentPublicationStillOpensAndClosesWithNoAudio() {
        importBook(silent = true)
        tap("目录")
        tag("publisher_layout_entry").performClick()
        find(hasTestTag("publisher_narration_open") and isEnabled()).performClick()
        find(hasText("本出版文档没有可播放的旁白。")).assertIsDisplayed()
        active(false)
        tap("收起")
        tag("publisher_narration_open").assertIsDisplayed()
        back()
        tag("novel_chapter_body").assertIsDisplayed()
    }
}
