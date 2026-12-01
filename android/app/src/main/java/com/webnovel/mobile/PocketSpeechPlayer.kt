package com.webnovel.mobile

import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import androidx.compose.runtime.*
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import java.util.UUID

/** Owns the verified chapter and TTS cursor independently of an Activity or Compose viewport. */
internal class PocketSpeechPlayer(
    private val context: Context, val key: String, val chapter: ChapterContent, val edition: String,
    private val bodyRevision: String, private val raw: List<String>, val script: SpeechScript,
    val privateReading: Boolean, first: Int,
) {
    val id = UUID.randomUUID().toString()
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val library = SpeechLibrary(context, key)
    var saved by mutableStateOf(library.position())
        private set
    var reveal: ((Int) -> Unit)? = null
    private var opened = false
    private val output = AndroidNovelSpeech(context)
    val session = NovelSpeechSession(output, scope, script, first, { row ->
        val place = SpeechPosition.at(edition, chapter, bodyRevision, row, raw[row])
        if (saved != place) {
            if (!privateReading) library.save(place)
            saved = place
        }
    }, { reveal?.invoke(it) }, { context.getSystemService(ConnectivityManager::class.java).activeNetwork != null })

    fun open() {
        if (!opened) { opened = true; session.open() }
    }

    fun play(pocket: Boolean = false) {
        val previous = active
        if (previous != null && previous !== this) previous.stop()
        if (!pocket || active === this) {
            session.play()
            return
        }
        if (session.busy) session.pause()
        session.sentenceChunks = true
        output.pocketOutput = true
        active = this
        session.onStopped = ::releasePocket
        try {
            ContextCompat.startForegroundService(context,
                Intent(context, PocketSpeechService::class.java).putExtra("player", id))
        } catch (_: IllegalStateException) {
            releasePocket()
            session.pause("请回到阅读器前台重新开启锁屏听读。")
        }
    }

    fun stop() {
        session.stop()
    }

    fun releasePocket() {
        if (active !== this) return
        session.onStopped = null
        active = null
        output.pocketOutput = false
        session.sentenceChunks = false
        if (reveal == null) close()
    }

    fun detach() {
        reveal = null
        if (active !== this) close() else if (privateReading) stop()
    }

    private fun close() {
        session.close()
        scope.cancel()
    }

    companion object {
        var active by mutableStateOf<PocketSpeechPlayer?>(null)
            private set
    }
}
