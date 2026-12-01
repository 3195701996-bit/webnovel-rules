package com.webnovel.mobile

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.compose.runtime.*
import org.json.JSONObject
import kotlin.math.roundToInt

internal data class PublicationCue(val id: String, val anchor: String, val text: String, val src: String,
    val begin: Int, val end: Int?, val chapter: String)

internal class PublicationTrack(data: JSONObject, book: String, document: String) {
    val edition = data.getString("edition")
    val previous = data.opt("previous_chapter_url") as? String
    val next = data.opt("next_chapter_url") as? String
    val skipped = data.getInt("skipped")
    val cues: List<PublicationCue>

    init {
        check(data.getString("document") == document && edition.isNotBlank()) { "旁白版本已变化，请重新打开。" }
        val rows = data.getJSONArray("cues")
        cues = List(rows.length()) {
            val row = rows.getJSONObject(it)
            val src = row.getString("src")
            val path = Uri.parse(src)
            check(src.startsWith("/") && path.scheme == null && path.encodedAuthority == null &&
                path.pathSegments.size == 6 && path.pathSegments.take(5) == listOf("api", "books", book, "narration", "audio") &&
                path.pathSegments.last() !in listOf(".", "..") && path.fragment == null) { "音轨地址与本书不符。" }
            fun ms(field: String): Int {
                val number = row.getDouble(field) * 1000
                check(number.isFinite() && number in 0.0..Int.MAX_VALUE.toDouble()) { "旁白时间无效。" }
                return number.roundToInt()
            }
            val begin = ms("begin")
            val end = if (row.isNull("end")) null else ms("end")
            check(end == null || end > begin) { "旁白片段时间无效。" }
            PublicationCue(row.getString("id"), row.getString("anchor"), row.getString("text"),
                src, begin, end, row.opt("chapter_url") as? String ?: "")
        }
        check(cues.distinctBy { it.id }.size == cues.size) { "旁白句段标识重复。" }
    }
}

@Suppress("DEPRECATION")
internal class PublicationPlayer(private val context: Context, private val ep: EngineEndpoint,
    val track: PublicationTrack, book: String, document: String, entry: String, privateReading: Boolean,
    private val finished: () -> Unit) {
    private val prefs = if (privateReading) null else context.getSharedPreferences("publication_narration", Context.MODE_PRIVATE)
    private val key = org.json.JSONArray(listOf(book, track.edition, document, entry)).toString()
    private val saved = runCatching { JSONObject(prefs?.getString(key, null).orEmpty()) }.getOrNull()
    var index by mutableIntStateOf(track.cues.indexOfFirst { it.id == saved?.optString("id") }.takeIf { it >= 0 }
        ?: track.cues.indexOfFirst { it.chapter == entry }.coerceAtLeast(0))
        private set
    val cue get() = track.cues.getOrNull(index)
    var position by mutableIntStateOf(cue?.let { c -> saved?.takeIf { it.optString("id") == c.id }?.optInt("ms")
        ?.takeIf { it >= c.begin && (c.end == null || it < c.end) } ?: c.begin } ?: 0)
        private set
    var duration by mutableIntStateOf(0)
        private set
    var status by mutableStateOf("已暂停")
        private set
    var busy by mutableStateOf(false)
        private set
    private val audio = context.getSystemService(AudioManager::class.java)
    private val attributes = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
    private val main = Handler(Looper.getMainLooper())
    private val focus = AudioManager.OnAudioFocusChangeListener { change -> if (change < 0 && busy) pause() }
    private val focusRequest = if (Build.VERSION.SDK_INT >= 26) AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
        .setAudioAttributes(attributes).setWillPauseWhenDucked(true).setOnAudioFocusChangeListener(focus, main).build() else null
    private var focused = false
    private var media: MediaPlayer? = null
    private var started = false
    private var lastSave = 0L
    private var ended = false
    private val prepareTimeout = Runnable { if (media != null && !started) failed() }

    private fun save() {
        val current = cue ?: return
        prefs?.edit()?.putString(key, JSONObject().put("id", current.id).put("ms", position).toString())?.apply()
        lastSave = SystemClock.elapsedRealtime()
    }
    private fun release() {
        main.removeCallbacks(tick)
        main.removeCallbacks(prepareTimeout)
        val old = media
        media = null
        started = false
        old?.release()
    }
    fun pause() {
        if (started) {
            position = runCatching { media?.currentPosition }.getOrNull() ?: position
            save()
        }
        if (busy) status = "已暂停"
        busy = false
        release()
        if (focused) {
            if (Build.VERSION.SDK_INT >= 26) audio.abandonAudioFocusRequest(requireNotNull(focusRequest))
            else audio.abandonAudioFocus(focus)
            focused = false
        }
    }
    private fun failed() {
        pause()
        status = "音轨无法播放，请检查原件后重试。"
    }
    fun select(i: Int, playNow: Boolean = true) {
        val c = track.cues.getOrNull(i) ?: return
        release()
        index = i
        duration = 0
        position = c.begin
        ended = false
        if (playNow) play() else { pause(); status = "已暂停" }
    }
    private fun advance() {
        val following = track.cues.getOrNull(index + 1)
        if (following == null) {
            pause()
            position = cue?.begin ?: 0
            ended = true
            status = "本段旁白已结束"
            save()
            finished()
        } else select(index + 1)
    }
    private val tick = object : Runnable {
        override fun run() {
            val p = media ?: return
            val current = cue ?: return
            if (!started) return
            try {
                position = p.currentPosition
                var segment = current
                while (segment.end?.let { position >= it } == true) {
                    val next = track.cues.getOrNull(index + 1)
                    if (next == null || next.src != segment.src || next.begin != segment.end) { advance(); return }
                    index++
                    segment = next
                    save()
                }
                if (SystemClock.elapsedRealtime() - lastSave > 1500) save()
                main.postDelayed(this, 50)
            } catch (_: IllegalStateException) { failed() }
        }
    }
    fun play() {
        if (ended) { select(0); return }
        val c = cue ?: return
        release()
        if (!focused) {
            val grant = if (Build.VERSION.SDK_INT >= 26) audio.requestAudioFocus(requireNotNull(focusRequest))
                else audio.requestAudioFocus(focus, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN)
            if (grant != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) { status = "暂时无法取得音频焦点，请重试。"; return }
            focused = true
        }
        status = "正在准备音轨…"
        busy = true
        try {
            val p = MediaPlayer()
            media = p
            p.setAudioAttributes(attributes)
            fun start() {
                if (media !== p) return
                try {
                    p.start()
                    main.removeCallbacks(prepareTimeout)
                    started = true
                    status = "正在播放"
                    main.post(tick)
                } catch (_: IllegalStateException) { failed() }
            }
            p.setOnPreparedListener {
                if (media === p) {
                    duration = p.duration
                    if (duration > 0 && c.begin >= duration) { failed(); return@setOnPreparedListener }
                    val ms = position.takeIf { it >= c.begin && (c.end == null || it < c.end) && (p.duration <= 0 || it < p.duration) } ?: c.begin
                    if (ms == 0) start()
                    else if (Build.VERSION.SDK_INT >= 26) p.seekTo(ms.toLong(), MediaPlayer.SEEK_CLOSEST) else p.seekTo(ms)
                }
            }
            p.setOnSeekCompleteListener { start() }
            p.setOnInfoListener { _, info, _ ->
                if (media === p && started) when (info) {
                    MediaPlayer.MEDIA_INFO_BUFFERING_START -> status = "正在缓冲…"
                    MediaPlayer.MEDIA_INFO_BUFFERING_END -> status = "正在播放"
                }
                false
            }
            p.setOnCompletionListener { if (media === p) advance() }
            p.setOnErrorListener { _, _, _ -> if (media === p) failed(); true }
            p.setDataSource(context, Uri.parse(ep.origin + c.src), mapOf("X-Mobile-Token" to ep.token,
                "android-allow-cross-domain-redirect" to "0"))
            p.prepareAsync()
            main.postDelayed(prepareTimeout, 10_000)
        } catch (_: Exception) { failed() }
    }
}
