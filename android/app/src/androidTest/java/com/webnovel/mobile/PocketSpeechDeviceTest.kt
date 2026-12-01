package com.webnovel.mobile

import android.app.KeyguardManager
import android.media.AudioAttributes
import android.content.Intent
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID
import java.util.concurrent.Callable
import java.util.concurrent.FutureTask

class PocketSpeechDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx = inst.targetContext
    private val book = SelfTestBook("pocket125_" + UUID.randomUUID(), "口袋听读自检")
    private val library = SpeechLibrary(ctx, book.bookKey)
    private val audio = ctx.getSystemService(AudioManager::class.java)
    private var previousKeyguardDisabled: Boolean? = null
    private lateinit var player: PocketSpeechPlayer

    private fun <T> main(block: () -> T): T {
        val task = FutureTask(Callable(block))
        inst.runOnMainSync(task)
        return task.get()
    }

    private fun await(reason: String, timeout: Long = 12_000, test: () -> Boolean) {
        val end = SystemClock.elapsedRealtime() + timeout
        do {
            if (test()) return
            Thread.sleep(60)
        } while (SystemClock.elapsedRealtime() < end)
        fail("$reason, session=" + main { PocketSpeechPlayer.active?.session?.message } +
            ", " + Shell.run("dumpsys media_session").lineSequence().firstOrNull { "Media button session is" in it })
    }

    private fun click(label: String) {
        val match = hasText(label) and hasClickAction() and isEnabled()
        ui.waitUntil(30_000) { ui.onAllNodes(match).fetchSemanticsNodes().isNotEmpty() }
        val node = ui.onAllNodes(match)[0]
        if (label == "耳机与锁屏听读") node.performScrollTo()
        node.performClick()
    }

    @Before fun setup() {
        check(Shell.run("getprop ro.boot.qemu.avd_name").trim().startsWith("Speech051_Pocket125"))
        book.create()
        val dir = File(ctx.filesDir, "runtime/books/${book.bookKey}")
        val long = "After the sun had set behind the hill the keeper walked across the wooden bridge " +
            "and quietly recorded the evening temperature beside the old river station."
        dir.listFiles()!!.single { it.extension == "cache" }.writeText(
            listOf("First stop.", "Second stop.", "River station. $long $long", "End of the local chapter.").joinToString("\n"))
        ui.activityRule.scenario.recreate()
        ui.openCachedShelf()
        click(book.title)
        click("开始阅读")
        click("朗读")
        click("耳机与锁屏听读")
        await("未创建系统媒体会话") {
            main { PocketSpeechPlayer.active?.key == book.bookKey } &&
                "PocketSpeech" in Shell.run("cmd media_session list-sessions")
        }
        player = main { PocketSpeechPlayer.active!! }
    }

    @After fun cleanup() {
        if (!book.exists()) return
        main { PocketSpeechPlayer.active?.stop() }
        Shell.run("input keyevent KEYCODE_WAKEUP")
        Shell.run("wm dismiss-keyguard")
        previousKeyguardDisabled?.let { Shell.run("locksettings set-disabled $it") }
        ui.activityRule.scenario.close()
        book.cleanupFixtureOnly()
        ctx.getSharedPreferences("novel_speech", 0).edit().remove("place:${book.bookKey}").commit()
    }

    private fun dispatch(key: String) { Shell.run("cmd media_session dispatch $key") }
    private fun audible() = Shell.run("dumpsys audio").lineSequence().any {
        it.trimStart().startsWith("AudioPlaybackConfiguration") && "state:started" in it && "CONTENT_TYPE_SPEECH" in it &&
            "u/pid:${ctx.applicationInfo.uid}/" in it
    }
    private fun inSentence() = main {
        player.session.run { state == SpeechState.Playing && paragraph == 2 && chunkStart >= "River station.".length }
    }

    private fun pausedCursor(): Int {
        await("应暂停并停止语音输出") { main { player.session.state == SpeechState.Paused } && !audible() }
        assertEquals(2, library.position()?.paragraph)
        return main { player.session.cursor }
    }

    private fun continueAt(cursor: Int) {
        dispatch("play")
        await("按播放后应从同段同一语音位置重新出声") {
            main { player.session.run { state == SpeechState.Playing && paragraph == 2 && chunkStart == cursor } } && audible()
        }
        Log.i("Pocket125", "system play resumed paragraph=2 at UTF16 offset=$cursor")
    }

    @Test fun homeLockMediaKeysAndCompetingFocusPreserveSentence() {
        previousKeyguardDisabled = Shell.run("locksettings get-disabled").trim().toBooleanStrict()
        Shell.run("locksettings set-disabled false")
        val keyguard = ctx.getSystemService(KeyguardManager::class.java)
        Shell.run("input keyevent KEYCODE_HOME")
        Shell.run("input keyevent KEYCODE_SLEEP")
        val power = ctx.getSystemService(PowerManager::class.java)
        await("屏幕关闭后应自动读到第三段", 30_000) { !power.isInteractive && keyguard.isKeyguardLocked && inSentence() && audible() }
        val service = Shell.run("dumpsys activity services ${ctx.packageName}/com.webnovel.mobile.PocketSpeechService")
        assertTrue("媒体前台服务应持有朗读通知", service.contains("isForeground=true foregroundId=125051"))
        assertTrue("按键应路由至阅读器", Shell.run("dumpsys media_session").lineSequence().any {
            "Media button session is ${ctx.packageName}/PocketSpeech/" in it
        })
        dispatch("pause")
        val paused = pausedCursor()
        assertTrue(paused >= 10)
        Shell.run("input keyevent KEYCODE_WAKEUP")
        await("唤醒后仍须处于系统锁屏") { power.isInteractive && keyguard.isKeyguardLocked }
        continueAt(paused)
        assertTrue(keyguard.isKeyguardLocked)
        Log.i("Pocket125", "screen-off pause and illuminated keyguard play verified")

        val other = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
            .setOnAudioFocusChangeListener { }
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE).build())
            .build()
        val lost = try {
            assertEquals(AudioManager.AUDIOFOCUS_REQUEST_GRANTED, audio.requestAudioFocus(other))
            pausedCursor()
        } finally { audio.abandonAudioFocusRequest(other) }
        Thread.sleep(700)
        assertEquals(lost, pausedCursor())
        continueAt(lost)
        dispatch("headsethook")
        val hook = pausedCursor()
        dispatch("headsethook")
        await("耳机单键应恢复同句") { main { player.session.state == SpeechState.Playing && player.session.chunkStart == hook } && audible() }
        dispatch("stop")
        await("停止应释放系统媒体会话") { main { PocketSpeechPlayer.active == null } &&
            "PocketSpeech" !in Shell.run("cmd media_session list-sessions") && !audible() }
        dispatch("play")
        Thread.sleep(500)
        assertNull(main { PocketSpeechPlayer.active })
        assertFalse(audible())
        val saved = requireNotNull(library.position())
        val catalog = library.catalog()
        val source = requireNotNull(diskSpeechSource(catalog, library.row(catalog, saved.url)))
        assertEquals(2, saved.verify(catalog.speechEdition, source.chapter, source.lines, source.markers))
    }

    @Test fun recreatedReaderDoesNotRestartOrDropBackgroundChapter() {
        await("应已朗读到长句", 30_000) { inSentence() && audible() }
        dispatch("pause")
        val cursor = pausedCursor()
        ui.activityRule.scenario.recreate()
        assertSame(player, main { PocketSpeechPlayer.active })
        assertEquals(cursor, pausedCursor())
        continueAt(cursor)
    }

    @Test fun stoppingDuringForegroundServiceStartupNeverRestartsSpeech() {
        main { player.stop() }
        await("初次服务应停止") {
            "PocketSpeech" !in Shell.run("cmd media_session list-sessions") && !audible()
        }
        main {
            player.play(pocket = true)
            assertSame(player, PocketSpeechPlayer.active)
            player.stop()
        }
        // Cross the OS foreground-promotion deadline after cancelling in the same main-loop turn.
        Thread.sleep(6_000)
        val service = Shell.run("dumpsys activity services ${ctx.packageName}/com.webnovel.mobile.PocketSpeechService")
        assertFalse(service.contains("ServiceRecord{"))
        dispatch("play")
        assertNull(main { PocketSpeechPlayer.active })
        assertFalse(audible())
    }

    // Exercise the receiver with a synthetic callback. The AVD has no headphone audio port.
    @Test fun interruptedRouteKeepsPositionAndIgnoresReconnect() {
        await("应已朗读到长句", 30_000) { inSentence() && audible() }
        val receiver = PocketRouteReceiver { player.session }
        main { receiver.onReceive(ctx, Intent(AudioManager.ACTION_AUDIO_BECOMING_NOISY)) }
        val cursor = pausedCursor()
        main { receiver.onReceive(ctx, Intent(Intent.ACTION_HEADSET_PLUG).putExtra("state", 1)) }
        Thread.sleep(700)
        assertEquals(cursor, pausedCursor())
        continueAt(cursor)
    }

    // The host harness injects and hangs up an emulator console call only on this named AVD.
    @Test fun virtualModemInterruptsAndHangupWaitsForExplicitPlay() {
        assumeTrue(InstrumentationRegistry.getArguments().getString("virtualModem") == "true")
        await("应已朗读到长句", 30_000) { inSentence() && audible() }
        val runId = InstrumentationRegistry.getArguments().getString("runId")
        Log.i("Pocket125", "$runId ring")
        val cursor = pausedCursor()
        await("系统未进入通话音频模式") { callAudioMode(audio.mode) }
        Log.i("Pocket125", "$runId answer")
        await("模拟调制解调器未接通") { audio.mode == AudioManager.MODE_IN_CALL }
        dispatch("play")
        Thread.sleep(400)
        assertEquals(cursor, pausedCursor())
        Log.i("Pocket125", "$runId hangup")
        await("系统未退出通话模式") { !callAudioMode(audio.mode) }
        Thread.sleep(800)
        assertEquals(cursor, pausedCursor())
        continueAt(cursor)
    }
}
