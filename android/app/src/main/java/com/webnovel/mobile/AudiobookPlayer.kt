package com.webnovel.mobile

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.os.Build
import androidx.compose.runtime.*
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject

/** One visit owns one decoder and one revision-checked writer. All decoder callbacks run on main. */
@Suppress("DEPRECATION")
internal class AudiobookPlayer(private val context: Context, private val gateway: EngineGateway, private val ep: EngineEndpoint,
                               val book: Audiobook) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val audio = context.getSystemService(AudioManager::class.java)
    private val attrs = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
    private val mutex = Mutex()
    private val focusListener = AudioManager.OnAudioFocusChangeListener { if (it < 0) pause() }
    private var focus: AudioFocusRequest? = null
    private var decoder: MediaPlayer? = null
    private var seeking = false
    private var wantedSeek: Long? = null
    private var revision = book.revision
    private data class Mark(val ms: Long, val speed: Float)
    private var saved = Mark(book.position, book.speed)
    private var dirty = false
    private var conflicted = false
    private var closed = false
    var position by mutableLongStateOf(book.position)
        private set
    var speed by mutableFloatStateOf(book.speed)
        private set
    var playing by mutableStateOf(false)
        private set
    var ready by mutableStateOf(false)
        private set
    var saveError by mutableStateOf("")
        private set
    var reload by mutableStateOf(false)
        private set
    var message by mutableStateOf("")
        private set

    fun open() {
        val media = MediaPlayer()
        decoder = media
        try {
            media.setAudioAttributes(attrs)
            media.setOnErrorListener { _, _, _ -> failDecoder(); true }
            media.setOnSeekCompleteListener {
                if (decoder !== media) return@setOnSeekCompleteListener
                seeking = false
                val next = wantedSeek
                wantedSeek = null
                if (next != null) seekDecoder(media, next) else ready = true
            }
            media.setOnPreparedListener {
                if (decoder !== media) return@setOnPreparedListener
                if (position > 0) seekDecoder(media, position) else ready = true
            }
            media.setOnCompletionListener {
                if (decoder !== media || seeking) return@setOnCompletionListener
                position = book.duration
                playing = false
                dirty = true
                abandonFocus()
                scope.launch { save() }
            }
            media.setDataSource(context, android.net.Uri.parse(ep.origin + "/api/audiobooks/${book.id}/audio"),
                mapOf("X-Mobile-Token" to ep.token, "android-allow-cross-domain-redirect" to "0"))
            media.prepareAsync()
        } catch (_: Exception) { failDecoder() }
        scope.launch {
            var ticks = 0
            while (!closed) {
                delay(200)
                if (playing && !seeking) {
                    sample()
                    if (++ticks >= 20) { ticks = 0; save() }
                }
            }
        }
    }

    private fun failDecoder() {
        playing = false
        ready = false
        decoder?.release()
        decoder = null
        abandonFocus()
        reload = true
        message = "无法解码这份音频，请重新加载。"
        if (dirty) scope.launch { save() }
    }

    private fun sample() {
        if (playing && !seeking) decoder?.let {
            position = it.currentPosition.toLong().coerceIn(0, book.duration)
            dirty = true
        }
    }

    private fun seekDecoder(media: MediaPlayer, target: Long) {
        seeking = true
        if (Build.VERSION.SDK_INT >= 26) media.seekTo(target, MediaPlayer.SEEK_CLOSEST)
        else media.seekTo(target.coerceAtMost(Int.MAX_VALUE.toLong()).toInt())
    }

    fun seek(ms: Long) {
        val media = decoder ?: return
        if (!ready || reload) return
        position = ms.coerceIn(0, book.duration)
        dirty = true
        if (seeking) wantedSeek = position else seekDecoder(media, position)
        scope.launch { save() }
    }

    fun chooseSpeed(value: Float) {
        if (!ready || reload || value == speed) return
        val media = decoder ?: return
        try {
            if (playing) media.playbackParams = media.playbackParams.setSpeed(value)
            speed = value
            dirty = true
            scope.launch { save() }
        } catch (_: IllegalArgumentException) { message = "系统解码器不支持这个倍速。" }
    }

    fun play() {
        val media = decoder ?: return
        if (!ready || playing || reload) return
        val granted = if (Build.VERSION.SDK_INT >= 26) {
            val req = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN).setAudioAttributes(attrs)
                .setWillPauseWhenDucked(true).setOnAudioFocusChangeListener(focusListener).build()
            focus = req
            audio.requestAudioFocus(req)
        } else audio.requestAudioFocus(focusListener, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN)
        if (granted != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
            message = "未获得音频焦点，请稍后点播放。"
            return
        }
        try {
            if (position >= book.duration) seek(0)
            media.playbackParams = media.playbackParams.setSpeed(speed)
            media.start()
            message = ""
            playing = true
            dirty = true
        } catch (_: RuntimeException) { failDecoder() }
    }

    private fun abandonFocus() {
        if (Build.VERSION.SDK_INT >= 26) focus?.let(audio::abandonAudioFocusRequest)
        else audio.abandonAudioFocus(focusListener)
        focus = null
    }

    private fun pauseDecoder() {
        if (playing) {
            sample()
            decoder?.pause()
            playing = false
        }
        abandonFocus()
    }
    fun pause() {
        pauseDecoder()
        if (dirty) scope.launch { save() }
    }

    suspend fun save(): Boolean = mutex.withLock {
        if (!dirty || conflicted) return@withLock true
        val mark = Mark(position, speed)
        if (mark == saved) { dirty = false; return@withLock true }
        try {
            val result = gateway.httpPost(ep.port, "/api/audiobooks/${book.id}/progress",
                JSONObject().put("position_ms", mark.ms).put("speed", mark.speed.toDouble())
                    .put("revision", revision).toString())
            if (result.code == 409) {
                pauseDecoder()
                conflicted = true
                reload = true
                dirty = false
                saveError = ""
                message = "其他端已更新续听位置，请重新加载。"
                return@withLock false
            }
            revision = result.parsed().getJSONObject("book").getLong("revision")
            saved = mark
            dirty = Mark(position, speed) != saved
            saveError = ""
            true
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { saveError = "续听位置保存失败：${e.message}"; false }
    }

    fun close() {
        if (closed) return
        closed = true
        pauseDecoder()
        decoder?.release()
        decoder = null
        scope.launch { try { save() } finally { scope.cancel() } }
    }
}
