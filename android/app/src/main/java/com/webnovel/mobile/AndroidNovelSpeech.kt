package com.webnovel.mobile

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.Voice
import android.speech.tts.UtteranceProgressListener
import java.util.Locale

internal data class SpeechVoice(val id: String, val language: Locale, val online: Boolean) {
    val label get() = "${language.displayName} · $id · ${if (online) "联网声音" else "本机"}"
}

internal interface SpeechEvents {
    fun ready(voices: List<SpeechVoice>, reason: String)
    fun started(id: String)
    fun range(id: String, start: Int)
    fun done(id: String)
    fun failed(id: String, reason: String)
    fun focusLost()
}

internal interface SpeechOutput {
    fun open(events: SpeechEvents)
    fun focus(): Boolean
    fun say(id: String, text: String, voice: SpeechVoice, rate: Float): Boolean
    fun silence()
    fun close()
}

@Suppress("DEPRECATION")
internal class AndroidNovelSpeech(private val context: Context) : SpeechOutput {
    private val main = Handler(Looper.getMainLooper())
    private val audio = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
    private val attributes = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
    var pocketOutput = false
    private val pocket = PocketSpeechAudio(context, main, attributes)
    private var focusListener: AudioManager.OnAudioFocusChangeListener? = null
    private var request: AudioFocusRequest? = null
    private var engine: TextToSpeech? = null
    private var callback: SpeechEvents? = null
    private var installed = emptyMap<String, Voice>()
    private var appliedRate = 0f
    private var appliedVoice: String? = null

    override fun open(events: SpeechEvents) {
        callback = events
        engine = TextToSpeech(context.applicationContext) { status ->
            main.post {
                val tts = engine ?: return@post
                if (status != TextToSpeech.SUCCESS) {
                    events.ready(emptyList(), "系统语音引擎无法启动，请检查系统文字转语音设置。")
                    return@post
                }
                val listener = object : UtteranceProgressListener() {
                    override fun onStart(id: String) { main.post { if (!pocket.owns(id)) callback?.started(id) } }
                    override fun onDone(id: String) { main.post {
                        callback?.let { if (pocket.owns(id)) pocket.play(id, it) else it.done(id) }
                    } }
                    override fun onBeginSynthesis(id: String, sampleRateInHz: Int, audioFormat: Int, channelCount: Int) {
                        main.post { pocket.format(id, sampleRateInHz) }
                    }
                    override fun onRangeStart(id: String, start: Int, end: Int, frame: Int) {
                        main.post { if (pocket.owns(id)) pocket.range(id, frame, start) else callback?.range(id, start) }
                    }
                    override fun onStop(id: String, interrupted: Boolean) {
                        main.post { callback?.failed(id, "系统已中断朗读") }
                    }
                    override fun onError(id: String) = onError(id, TextToSpeech.ERROR)
                    override fun onError(id: String, code: Int) {
                        val reason = when (code) {
                            TextToSpeech.ERROR_NETWORK, TextToSpeech.ERROR_NETWORK_TIMEOUT -> "联网声音不可用，请检查网络或改选本机声音。"
                            TextToSpeech.ERROR_NOT_INSTALLED_YET -> "声音数据尚未安装。"
                            else -> "系统语音播放失败（$code）。"
                        }
                        main.post { callback?.failed(id, reason) }
                    }
                }
                if (tts.setOnUtteranceProgressListener(listener) != TextToSpeech.SUCCESS ||
                    tts.setAudioAttributes(attributes) != TextToSpeech.SUCCESS) {
                    events.ready(emptyList(), "系统语音引擎无法建立播放通道。")
                    return@post
                }
                loadVoices(tts, events, 0)
            }
        }
    }

    private fun loadVoices(tts: TextToSpeech, events: SpeechEvents, attempt: Int) {
        if (engine !== tts || callback !== events) return
        installed = tts.voices.orEmpty().filter {
            TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features.orEmpty()
        }.associateBy { it.name }
        // Some engines bind successfully before their installed voice catalog is ready.
        if (installed.isEmpty() && attempt < 4) {
            main.postDelayed({ loadVoices(tts, events, attempt + 1) }, 700)
            return
        }
        val defaultId = tts.defaultVoice?.name
        val voices = installed.values.map { SpeechVoice(it.name, it.locale, it.isNetworkConnectionRequired) }
            .sortedWith(compareBy({ it.online }, { it.id != defaultId },
                { it.language.language != Locale.getDefault().language }, { it.id }))
        events.ready(voices, if (voices.isEmpty()) "系统暂未提供已安装的声音，请重新检测或在系统设置中安装。" else "")
    }

    override fun focus(): Boolean {
        if (callAudioMode(audio.mode)) return false
        if (focusListener != null) return true
        val listener = object : AudioManager.OnAudioFocusChangeListener {
            override fun onAudioFocusChange(change: Int) {
                if (change < 0) main.post { if (focusListener === this) callback?.focusLost() }
            }
        }
        val result = if (Build.VERSION.SDK_INT >= 26) {
            val next = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN).setAudioAttributes(attributes)
                .setWillPauseWhenDucked(true).setOnAudioFocusChangeListener(listener, main).build()
            request = next
            audio.requestAudioFocus(next)
        } else audio.requestAudioFocus(listener, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN)
        if (result != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) { request = null; return false }
        focusListener = listener
        return true
    }

    override fun say(id: String, text: String, voice: SpeechVoice, rate: Float): Boolean {
        val tts = engine ?: return false
        val selected = installed[voice.id]?.takeIf { it.isNetworkConnectionRequired == voice.online } ?: return false
        if (appliedVoice != selected.name) {
            if (tts.setVoice(selected) != TextToSpeech.SUCCESS || tts.voice?.name != selected.name) return false
            appliedVoice = selected.name
        }
        if (appliedRate != rate) {
            if (tts.setSpeechRate(rate) != TextToSpeech.SUCCESS) return false
            appliedRate = rate
        }
        if (pocketOutput) return try { pocket.synthesize(tts, id, text) }
            catch (_: java.io.IOException) { pocket.clear(); false }
        return tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, id) == TextToSpeech.SUCCESS
    }

    override fun silence() {
        pocket.clear()
        engine?.stop()
        val listener = focusListener
        focusListener = null
        if (Build.VERSION.SDK_INT >= 26) request?.let(audio::abandonAudioFocusRequest)
        else if (listener != null) audio.abandonAudioFocus(listener)
        request = null
    }

    override fun close() { callback = null; silence(); engine?.shutdown(); engine = null }
}
