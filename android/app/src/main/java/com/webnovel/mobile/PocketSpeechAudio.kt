package com.webnovel.mobile

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.os.Handler
import android.os.PowerManager
import android.speech.tts.TextToSpeech
import java.io.File
import java.io.FileInputStream

/**
 * Media buttons are routed to the UID actually playing audio. Ordinary TTS.speak plays
 * under the engine UID. In pocket mode the same engine renders one bounded utterance
 * and the reader plays its PCM with its own media attributes.
 */
internal class PocketSpeechAudio(private val context: Context, private val main: Handler,
                                 private val attributes: AudioAttributes) {
    private class Clip(val id: String, val source: FileInputStream) {
        var player: MediaPlayer? = null
        var sampleRate = 0
        val ranges = mutableListOf<Pair<Int, Int>>() // PCM frame, UTF-16 offset
        var next = 0
    }

    private var current: Clip? = null
    private var report: Runnable? = null
    fun owns(id: String) = current?.id == id

    fun synthesize(tts: TextToSpeech, id: String, text: String): Boolean {
        clear()
        val file = File.createTempFile("pocket-tts-", ".wav", context.cacheDir)
        try {
            current = Clip(id, FileInputStream(file))
            // Android opens the output descriptor synchronously. From here on only the
            // open descriptors are needed, even if the Activity or process is destroyed.
            if (tts.synthesizeToFile(text, null, file, id) == TextToSpeech.SUCCESS) return true
            clear()
            return false
        } finally {
            file.delete()
        }
    }

    fun format(id: String, rate: Int) { current?.takeIf { it.id == id }?.sampleRate = rate }

    fun range(id: String, frame: Int, start: Int) {
        current?.takeIf { it.id == id && frame >= 0 }?.ranges?.add(frame to start)
    }

    fun play(id: String, events: SpeechEvents) {
        val clip = current?.takeIf { it.id == id } ?: return
        val player = MediaPlayer()
        clip.player = player
        try {
            player.setAudioAttributes(attributes)
            player.setWakeMode(context, PowerManager.PARTIAL_WAKE_LOCK)
            player.setDataSource(clip.source.fd)
            player.setOnErrorListener { _, _, _ ->
                if (current === clip) { clear(); events.failed(id, "无法播放合成语音。") }
                true
            }
            player.setOnPreparedListener {
                if (current !== clip) return@setOnPreparedListener
                player.start()
                events.started(id)
                // File synthesis can report ranges before playback begins. Advance the
                // cursor against the audio clock, never against the synthesis callbacks.
                if (current !== clip || clip.ranges.isEmpty() || clip.sampleRate <= 0) return@setOnPreparedListener
                val poll = object : Runnable {
                    override fun run() {
                        if (current !== clip) return
                        val frame = player.currentPosition.toLong() * clip.sampleRate / 1000
                        while (clip.next < clip.ranges.size && clip.ranges[clip.next].first <= frame) {
                            events.range(id, clip.ranges[clip.next++].second)
                        }
                        main.postDelayed(this, 60)
                    }
                }
                report = poll
                poll.run()
            }
            player.setOnCompletionListener {
                if (current === clip) { clear(); events.done(id) }
            }
            player.prepareAsync()
        } catch (_: Exception) {
            clear()
            events.failed(id, "无法打开合成语音，请重新播放。")
        }
    }

    fun clear() {
        val clip = current ?: return
        current = null
        report?.let(main::removeCallbacks)
        report = null
        clip.player?.release()
        clip.source.close()
    }
}
