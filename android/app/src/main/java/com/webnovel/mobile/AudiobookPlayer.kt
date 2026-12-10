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
    private var ducked = false
    private val focusListener = AudioManager.OnAudioFocusChangeListener { change ->
        when (change) {
            AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK -> {
                ducked = true
                decoder?.setVolume(0.2f, 0.2f)
            }
            AudioManager.AUDIOFOCUS_GAIN -> {
                ducked = false
                decoder?.setVolume(1f, 1f)
            }
            else -> if (change < 0) pause()
        }
    }
    private var focus: AudioFocusRequest? = null
    private var decoder: MediaPlayer? = null
    private var seeking = false
    private var wantedSeek: Long? = null
    private var revision = book.revision
    private data class Mark(val ms: Long, val speed: Float, val paused: Boolean? = null)
    private val settings = context.getSharedPreferences("audiobook_player", Context.MODE_PRIVATE)
    var rewindLimit by mutableIntStateOf(settings.getInt("rewind_ms", 0))
        private set
    private var manualStart = false
    private var pauseFlag: Boolean? = null
    private var playIntent = 0L
    private var starting = false
    private var startOnSeek = false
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

    private var clipIndex = -1
    private val clip get() = book.clips.getOrNull(clipIndex)
    private var boundary: kotlinx.coroutines.Job? = null

    fun open() {
        prepareAt(position, false)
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

    private fun prepareAt(target: Long, autoplay: Boolean) {
        boundary?.cancel()
        decoder?.release()
        clipIndex = book.clips.indexOfLast { it.start <= target }
        position = target
        ready = false
        playing = false
        seeking = false
        wantedSeek = null
        startOnSeek = autoplay
        val media = MediaPlayer()
        decoder = media
        try {
            media.setAudioAttributes(attrs)
            media.setOnErrorListener { _, _, _ -> if (decoder === media) failDecoder(); true }
            media.setOnSeekCompleteListener {
                if (decoder !== media) return@setOnSeekCompleteListener
                seeking = false
                val next = wantedSeek
                wantedSeek = null
                if (next != null) seekDecoder(media, next) else {
                    ready = true
                    if (startOnSeek) startDecoder(media) else if (playing) scheduleBoundary(media)
                }
            }
            media.setOnPreparedListener {
                if (decoder !== media) return@setOnPreparedListener
                if (trackPosition(position) > 0) seekDecoder(media, position)
                else {
                    ready = true
                    if (startOnSeek) startDecoder(media)
                }
            }
            media.setOnCompletionListener {
                if (decoder !== media || seeking) return@setOnCompletionListener
                finishClip()
            }
            val resource = clip?.let { "tracks/${it.track}" } ?: "audio"
            media.setDataSource(context, android.net.Uri.parse(ep.origin + "/api/audiobooks/${book.id}/$resource"),
                mapOf("X-Mobile-Token" to ep.token, "android-allow-cross-domain-redirect" to "0"))
            media.prepareAsync()
        } catch (_: Exception) { failDecoder() }
    }

    private fun finishClip() {
        if (clipIndex >= 0 && clipIndex + 1 < book.clips.size) {
            prepareAt(book.clips[clipIndex + 1].start, true)
            return
        }
        boundary?.cancel()
        decoder?.let { if (it.isPlaying) it.pause() }
        position = book.duration
        playing = false
        pauseFlag = false
        dirty = true
        abandonFocus()
        scope.launch { save() }
    }

    private fun trackPosition(ms: Long): Long = clip?.let { it.begin + ms - it.start } ?: ms

    private fun scheduleBoundary(media: MediaPlayer) {
        boundary?.cancel()
        val section = clip ?: return
        boundary = scope.launch {
            while (decoder === media && playing && !seeking) {
                val remaining = section.end - media.currentPosition
                if (remaining <= 0) { finishClip(); return@launch }
                delay((remaining / speed).toLong().coerceAtLeast(12))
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
            val now = it.currentPosition.toLong()
            position = clip?.let { c -> c.start + now.coerceIn(c.begin, c.end) - c.begin }
                ?: now.coerceIn(0, book.duration)
            dirty = true
        }
    }

    private fun seekDecoder(media: MediaPlayer, target: Long) {
        if (clip != null && clipIndex != book.clips.indexOfLast { it.start <= target }) {
            prepareAt(target, playing || startOnSeek)
            return
        }
        seeking = true
        val offset = trackPosition(target)
        if (Build.VERSION.SDK_INT >= 26) media.seekTo(offset, MediaPlayer.SEEK_CLOSEST)
        else media.seekTo(offset.coerceAtMost(Int.MAX_VALUE.toLong()).toInt())
    }

    fun seek(ms: Long) {
        val media = decoder ?: return
        if (!ready || reload) return
        if (starting) pauseDecoder()
        manualStart = !playing
        pauseFlag = false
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
            if (playing) scheduleBoundary(media)
            dirty = true
            scope.launch { save() }
        } catch (_: IllegalArgumentException) { message = "系统解码器不支持这个倍速。" }
    }

    fun chooseRewind(value: Int) {
        if (value !in listOf(0, 5000, 15000, 30000)) return
        rewindLimit = value
        settings.edit().putInt("rewind_ms", value).apply()
    }

    fun play() {
        val media = decoder ?: return
        if (!ready || playing || starting || reload || closed) return
        val granted = if (Build.VERSION.SDK_INT >= 26) {
            val req = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN).setAudioAttributes(attrs)
                .setWillPauseWhenDucked(false).setOnAudioFocusChangeListener(focusListener).build()
            focus = req
            audio.requestAudioFocus(req)
        } else audio.requestAudioFocus(focusListener, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN)
        if (granted != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
            message = "未获得音频焦点，请稍后点播放。"
            return
        }
        val intent = ++playIntent
        starting = true
        val limit = rewindLimit
        if (limit == 0 || manualStart || position >= book.duration) {
            playFrom(media, if (position >= book.duration) 0 else position)
            return
        }
        scope.launch {
            try {
                if (!save()) return@launch
                mutex.withLock {
                    if (intent != playIntent) return@withLock
                    val response = gateway.httpPost(ep.port, "/api/audiobooks/${book.id}/resume",
                        JSONObject().put("revision", revision).put("limit_ms", limit).toString())
                    if (response.code == 409) {
                        markConflict()
                        return@withLock
                    }
                    val result = response.parsed()
                    revision = result.getJSONObject("book").getLong("revision")
                    if (intent == playIntent) playFrom(media, result.getLong("start_ms"))
                }
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { if (intent == playIntent) message = "无法读取续听位置：${e.message}" }
            finally {
                if (intent == playIntent && !playing && !startOnSeek) pauseDecoder()
            }
        }
    }

    private fun playFrom(media: MediaPlayer, target: Long) {
        if (target != position) {
            position = target
            startOnSeek = true
            if (seeking) wantedSeek = target else seekDecoder(media, target)
        } else if (seeking) startOnSeek = true
        else startDecoder(media)
    }

    private fun startDecoder(media: MediaPlayer) {
        starting = false
        startOnSeek = false
        try {
            val volume = if (ducked) 0.2f else 1f
            media.setVolume(volume, volume)
            media.playbackParams = media.playbackParams.setSpeed(speed)
            media.start()
            message = ""
            manualStart = false
            pauseFlag = false
            playing = true
            scheduleBoundary(media)
            dirty = true
        } catch (_: RuntimeException) { failDecoder() }
    }

    private fun abandonFocus() {
        if (Build.VERSION.SDK_INT >= 26) focus?.let(audio::abandonAudioFocusRequest)
        else audio.abandonAudioFocus(focusListener)
        focus = null
        ducked = false
    }

    private fun pauseDecoder() {
        boundary?.cancel()
        playIntent++
        starting = false
        startOnSeek = false
        if (playing) {
            sample()
            decoder?.pause()
            playing = false
            pauseFlag = true
            dirty = true
        }
        abandonFocus()
    }
    fun pause() {
        pauseDecoder()
        if (dirty) scope.launch { save() }
    }

    private fun markConflict() {
        pauseDecoder()
        conflicted = true
        reload = true
        dirty = false
        saveError = ""
        message = "其他端已更新续听位置，请重新加载。"
    }

    suspend fun save(): Boolean = mutex.withLock {
        if (!dirty || conflicted) return@withLock true
        val mark = Mark(position, speed, pauseFlag)
        if (mark == saved) { dirty = false; return@withLock true }
        try {
            val result = gateway.httpPost(ep.port, "/api/audiobooks/${book.id}/progress", JSONObject()
                .put("position_ms", mark.ms).put("speed", mark.speed.toDouble()).put("revision", revision)
                .put("paused", mark.paused as Any?).toString())
            if (result.code == 409) {
                markConflict()
                return@withLock false
            }
            revision = result.parsed().getJSONObject("book").getLong("revision")
            saved = mark
            dirty = Mark(position, speed, pauseFlag) != saved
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
