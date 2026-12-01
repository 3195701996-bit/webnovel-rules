package com.webnovel.mobile

import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.os.SystemClock
import android.util.Log
import android.speech.tts.TextToSpeech
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID

/** Actual reader entry, app-private synthetic caches, platform TTS and the installed offline voice. */
class NovelSpeechReaderTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val book = SelfTestBook("speech051_" + UUID.randomUUID())
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val dir get() = File(ctx.filesDir, "runtime/books/${book.bookKey}")
    private val library get() = SpeechLibrary(ctx, book.bookKey)
    private lateinit var url: String
    private val text = (0..17).map { n ->
        "Station $n. " + "The keeper measured the river and recorded the morning temperature. ".repeat(5).trimEnd()
    }
    private fun write(body: List<String>) {
        dir.resolve(SelfTestBook.cacheKeyOf(url) + ".cache").writeText(body.joinToString("\n"))
    }
    @Before fun create() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        book.create()
        val state = JSONObject(dir.resolve("_state.json").readText())
        val rows = state.getJSONArray("chapters")
        url = rows.getJSONObject(0).getString("url")
        val second = rows.getJSONObject(1).getString("url")
        state.put("completed", JSONArray().put(url).put(second))
        dir.resolve("_state.json").writeText(state.toString())
        write(text + text.first())
        dir.resolve(SelfTestBook.cacheKeyOf(second) + ".cache").writeText("Last local chapter.")
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        click(SelfTestBook.BOOK_NAME)
        click("开始阅读")
        wait(hasTestTag("novel_chapter_body"))
    }
    @After fun cleanup() {
        ui.activityRule.scenario.close()
        if (book.exists()) book.cleanupFixtureOnly()
        ctx.getSharedPreferences("novel_speech", 0).edit().remove("place:${book.bookKey}").commit()
    }
    private fun wait(m: SemanticsMatcher, timeout: Long = 25_000) = ui.waitUntil(timeout) {
        ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty()
    }
    private fun click(label: String, partial: Boolean = false) {
        val m = hasText(label, substring = partial) and hasClickAction() and isEnabled()
        wait(m)
        val node = ui.onAllNodes(m)[0]
        if (ui.onAllNodes(m and hasAnyAncestor(hasTestTag("speech_controls"))).fetchSemanticsNodes().isNotEmpty()) {
            node.performScrollTo()
        }
        node.performClick()
    }
    private fun open() {
        click("朗读")
        wait(hasText("开始朗读") and isEnabled())
    }
    private fun status(s: String) = hasTestTag("speech_status") and hasText(s, substring = true)
    private fun play() { click("开始朗读"); wait(status("正在朗读")) }
    private fun resize(landscape: Boolean) {
        ui.activityRule.scenario.onActivity {
            it.requestedOrientation = if (landscape) ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE else ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
        }
        val target = if (landscape) Configuration.ORIENTATION_LANDSCAPE else Configuration.ORIENTATION_PORTRAIT
        ui.waitUntil(20_000) { ui.activity.resources.configuration.orientation == target }
    }

    @Test fun realVisibleParagraphVoiceRatePauseReopenAndCrossChapterResume() {
        val n = 8
        ui.onNodeWithTag("novel_chapter_body").performScrollToIndex(n + 1)
        open()
        assertNull(library.position())
        wait(hasText(text[n]) and hasAnyAncestor(hasTestTag("speech_controls")))
        click("本机", partial = true)
        wait(hasText("选择系统声音"))
        click("本机", partial = true)
        ui.onNodeWithTag("speech_rate").performScrollTo().performSemanticsAction(SemanticsActions.SetProgress) { it(1.25f) }
        wait(hasText("语速 1.25 倍"))
        play()
        assertEquals(n, library.position()?.paragraph)
        click("暂停")
        wait(status("已暂停"))
        click("下一段")
        wait(hasText(text[n + 1]) and hasAnyAncestor(hasTestTag("speech_controls")))
        click("上一段")
        wait(hasText(text[n]) and hasAnyAncestor(hasTestTag("speech_controls")))
        play()
        click("停止")
        wait(status("已停止"))
        click("关闭朗读")
        click("下一章")
        wait(hasText("Last local chapter."))
        open()
        wait(status("就绪"))
        click("回到停读段落", partial = true)
        wait(hasTestTag("novel_reader_title") and hasText(SelfTestBook.CHAPTER1_NAME))
        open()
        wait(hasText(text[n]) and hasAnyAncestor(hasTestTag("speech_controls")))
        wait(status("就绪"))
        click("关闭朗读")
        ui.onNodeWithContentDescription("返回").performClick()
        click("继续阅读 第 1 章")
        open()
        click("回到停读段落", partial = true)
        wait(status("已定位到第 ${n + 1} 段"))
        assertEquals(n, library.position()?.paragraph)
    }

    @Test fun changedOrDuplicatedParagraphKeepsChosenChapterAndStopsAtDownloadGap() {
        open()
        play()
        click("关闭朗读")
        click("下一章")
        wait(hasText("Last local chapter."))
        open()
        click("回到停读段落", partial = true)
        wait(hasText("原段重复", substring = true))
        write(listOf("Changed body."))
        click("回到停读段落", partial = true)
        wait(hasText("正文已变化", substring = true))
        click("开始朗读")
        wait(status("本章朗读结束"))
        click("打开下一章")
        wait(hasText("下一章尚未下载", substring = true))
        click("关闭朗读")
        ui.onNodeWithTag("novel_reader_title").assertTextEquals(SelfTestBook.CHAPTER2_NAME)
    }

    @Test fun timerCancelsThenExpiresDuringRealPlaybackAtNarrowWidth() {
        assertTrue("专测使用窄窗", ctx.resources.configuration.screenWidthDp <= 360)
        open()
        click("1分")
        click("取消定时")
        wait(hasText("睡眠定时"))
        play()
        fun systemSpeechPlaying() = Shell.run("dumpsys audio").lineSequence().any {
            it.trimStart().startsWith("AudioPlaybackConfiguration") && it.contains("state:started") &&
                it.contains("CONTENT_TYPE_SPEECH")
        }
        ui.waitUntil(4_000) { systemSpeechPlaying() }
        val armed = SystemClock.elapsedRealtime()
        click("1分")
        wait(status("睡眠定时已到"), 77_000)
        val elapsed = SystemClock.elapsedRealtime() - armed
        assertTrue("一分钟定时实际经过 ${elapsed}ms", elapsed in 59_900..77_500)
        ui.waitUntil(4_000) { !systemSpeechPlaying() }
        Log.i("Speech051", "API ${Build.VERSION.SDK_INT} timer=${elapsed}ms systemSpeech=started->stopped")
        val stopped = library.position()
        assertNotNull(stopped)
        Thread.sleep(900)
        assertEquals(stopped, library.position())
        ui.onNodeWithText("开始朗读").assertIsEnabled()
        click("关闭朗读")
    }

    @Test fun actualAudioFocusLossRequiresExplicitContinue() {
        Assume.assumeTrue(Build.VERSION.SDK_INT >= 26)
        open()
        play()
        val audio = ctx.getSystemService(AudioManager::class.java)
        val other = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).build())
            .setOnAudioFocusChangeListener { }.build()
        try {
            assertEquals(AudioManager.AUDIOFOCUS_REQUEST_GRANTED, audio.requestAudioFocus(other))
            wait(status("音频焦点"))
        } finally { audio.abandonAudioFocusRequest(other) }
        wait(hasText("继续朗读") and isEnabled())
        click("继续朗读")
        wait(status("正在朗读"))
        click("关闭朗读")
    }

    @Test fun unavailableSystemServiceGivesVisibleReason() {
        // Change engine availability only on this task's disposable AVDs.
        val avd = Shell.run("getprop ro.boot.qemu.avd_name").trim()
        Assume.assumeTrue(avd.startsWith("Speech051_") || avd in setOf("Pronunciation124_API35", "Pronunciation124_API36"))
        val pm = ctx.packageManager
        val service = pm.queryIntentServices(Intent(TextToSpeech.Engine.INTENT_ACTION_TTS_SERVICE), 0)
            .map { it.serviceInfo.packageName }.distinct().single()
        val original = pm.getApplicationEnabledSetting(service)
        try {
            check(Shell.run("pm disable-user --user 0 $service").contains("disabled"))
            click("朗读")
            wait(status("引擎无法启动"))
            ui.onNodeWithText("开始朗读").assertIsNotEnabled()
            click("本书发音")
            ui.onNodeWithText("试听例句").assertIsNotEnabled()
            ui.onNodeWithText("添加读法").assertIsEnabled()
            click("返回朗读")
            assertNull(library.position())
        } finally {
            val command = if (original == PackageManager.COMPONENT_ENABLED_STATE_DEFAULT) "default-state" else "enable"
            Shell.run("pm $command --user 0 $service")
        }
        click("重新检测声音")
        wait(status("就绪"))
        assertNull(library.position())
        click("关闭朗读")
    }

    @Test fun rotationEndsForegroundPlaybackAndNeverRestartsIt() {
        open()
        play()
        val original = library.position()
        resize(true)
        wait(hasTestTag("novel_speech_open"))
        resize(false)
        open()
        wait(status("就绪"))
        assertEquals(original, library.position())
        Shell.run("input keyevent KEYCODE_BACK")
        wait(hasTestTag("novel_speech_open"))
    }
}
