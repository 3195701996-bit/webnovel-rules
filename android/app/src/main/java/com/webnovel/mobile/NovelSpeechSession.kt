package com.webnovel.mobile

import android.os.SystemClock
import androidx.compose.runtime.*
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.UUID

internal enum class SpeechState { Idle, Waiting, Playing, Paused, Ended }

internal class NovelSpeechSession(
    private val output: SpeechOutput, private val scope: CoroutineScope,
    private val script: SpeechScript, first: Int,
    private val rememberParagraph: (Int) -> Unit, private val reveal: (Int) -> Unit,
    private val online: () -> Boolean, private val now: () -> Long = SystemClock::elapsedRealtime,
) : SpeechEvents {
    var state by mutableStateOf(SpeechState.Idle)
        private set
    var message by mutableStateOf("正在连接系统语音引擎…")
        private set
    var voices by mutableStateOf(emptyList<SpeechVoice>())
        private set
    var voice by mutableStateOf<SpeechVoice?>(null)
        private set
    var rate by mutableFloatStateOf(1f)
        private set
    var paragraph by mutableIntStateOf(first)
        private set
    var deadline by mutableLongStateOf(0)
        private set
    private var timer: Job? = null
    private var watchdog: Job? = null
    private var active: String? = null
    internal var cursor = 0
        private set
    var sentenceChunks = false
    var onStopped: (() -> Unit)? = null
    private var pronunciations = NovelPronunciations()
    private var utterance = ""
    private var example = false
    private var readingCursor = 0
    private var readingState = SpeechState.Idle
    private var readingMessage = ""
    var previewResult by mutableStateOf<String?>(null)
        private set
    internal var chunkStart = 0
        private set
    private var chunkEnd = 0
    private var closed = false
    private var initialized = false
    var retryEngine by mutableStateOf(false)
        private set

    val busy get() = state == SpeechState.Playing || state == SpeechState.Waiting
    fun open() {
        watchdog = scope.launch {
            delay(12_000)
            if (!initialized) { message = "系统语音引擎未响应。"; retryEngine = true }
        }
        try { output.open(this) } catch (_: RuntimeException) { ready(emptyList(), "系统语音引擎无法启动。") }
    }

    override fun ready(voices: List<SpeechVoice>, reason: String) {
        if (closed || initialized) return
        initialized = true
        watchdog?.cancel()
        retryEngine = voices.isEmpty()
        this.voices = voices
        voice = voices.firstOrNull { !it.online }
        message = reason.ifBlank { if (voice == null) "只发现联网声音，请主动选择后再播放。" else "就绪" }
    }

    fun choose(value: SpeechVoice) {
        if (value !in voices || value == voice) return
        if (busy) pause()
        voice = value
        message = if (value.online) "已选择联网声音，播放时会向语音服务发送所读正文。" else "已选择本机声音"
    }

    fun speed(value: Float) {
        if (value !in 0.5f..2f || value == rate) return
        if (busy) pause()
        rate = value
    }

    private var segment by mutableIntStateOf(0)
    private var enabledRoles by mutableStateOf(setOf(SpeechRole.Text))

    fun setRoles(value: Set<SpeechRole>) {
        if (value == enabledRoles) return
        enabledRoles = value
        if (busy && !example && !included(paragraph, segment)) {
            pause()
            play()
        }
    }

    private fun included(row: Int, part: Int): Boolean {
        val item = script.getOrNull(row)?.getOrNull(part) ?: return false
        return item.role in enabledRoles && item.text.isNotBlank()
    }

    fun playingText(): String = if (busy && !example) script[paragraph][segment].text else selectedText()

    fun selectedText() = script.getOrNull(paragraph).orEmpty().filter { it.role in enabledRoles }.joinToString("") { it.text }

    fun attachVisible(index: Int) {
        if (paragraph < 0 && index in script.indices) paragraph = index
    }

    fun neighbor(step: Int): Int? {
        var next = paragraph + step
        while (next in script.indices) {
            if (script[next].indices.any { included(next, it) }) return next
            next += step
        }
        return null
    }

    fun move(index: Int, continuePlaying: Boolean = busy) {
        if (closed || index !in script.indices) return
        invalidate()
        paragraph = index
        segment = 0
        cursor = 0
        state = SpeechState.Idle
        message = "已定位到第 ${index + 1} 段"
        reveal(index)
        if (continuePlaying) play()
    }

    fun setPronunciations(rules: NovelPronunciations) {
        if (pronunciations == rules) return
        if (busy) pause()
        pronunciations = rules
        cursor = 0
    }

    fun play() {
        if (closed || busy || expired()) return
        if (paragraph !in script.indices) { message = "当前视口没有可朗读的正文段落。"; return }
        if (!obtainVoiceFocus()) return
        queueSelected()
    }

    private fun queueSelected() {
        while (!included(paragraph, segment)) {
            cursor = 0
            segment++
            if (segment >= script[paragraph].size) {
                val next = neighbor(1)
                if (next == null) {
                    stop("本章朗读结束")
                    state = SpeechState.Ended
                    return
                }
                paragraph = next
                segment = 0
                reveal(next)
            }
        }
        utterance = pronunciations.render(script[paragraph][segment].text)
        queue()
    }

    fun preview(text: String) {
        previewResult = null
        if (closed || busy || text.isBlank() || expired() || !obtainVoiceFocus()) return
        readingState = state
        readingMessage = message
        readingCursor = cursor
        cursor = 0
        example = true
        utterance = text
        queue()
    }

    fun dismissPreview() {
        if (example) pause()
        previewResult = null
    }

    private fun obtainVoiceFocus(): Boolean {
        val selected = voice ?: return false
        if (selected.online && !online()) { pause("当前断网，请选择本机声音。"); return false }
        if (!output.focus()) { pause("未获得音频焦点，请回到前台后重试。"); return false }
        return true
    }

    private fun queue() {
        if (expired()) return
        val line = utterance
        chunkStart = cursor
        // Small chunks also bound how much older engines repeat when range callbacks are absent.
        var end = (cursor + 320).coerceAtMost(line.length)
        if (end < line.length && Character.isSurrogatePair(line[end - 1], line[end])) end--
        if (end < line.length) {
            val boundary = line.lastIndexOfAny(charArrayOf('。', '！', '？', '，', '.', '!', '?', ',', ' '), end - 1)
            if (boundary > cursor) end = boundary + 1
        }
        if (sentenceChunks) {
            val limit = end
            for (i in cursor until limit) {
                if (line[i] !in "。！？.!?…" || i == cursor) continue
                if (line[i] == '.' && line[i - 1].isDigit() && line.getOrNull(i + 1)?.isDigit() == true) continue
                end = i + 1
                while (end < limit && (line[end].isWhitespace() || line[end] in "。！？.!?…’”」』")) end++
                break
            }
        }
        chunkEnd = end
        val id = UUID.randomUUID().toString()
        active = id
        state = SpeechState.Waiting
        message = "正在等待语音输出"
        watchdog?.cancel()
        watchdog = scope.launch { delay(15_000); if (active == id) pause("系统语音未开始播放，请检查声音数据。") }
        val selected = voice ?: return
        if (selected.online && !online()) { pause("当前断网，请选择本机声音。"); return }
        if (!output.say(id, line.substring(cursor, end), selected, rate)) pause("系统未接受朗读请求，请重新选择可用声音。")
    }

    override fun started(id: String) {
        if (active != id || expired()) return
        watchdog?.cancel()
        state = SpeechState.Playing
        message = if (example) "正在试听" else "正在朗读"
        if (!example) rememberParagraph(paragraph)
    }

    override fun range(id: String, start: Int) {
        if (active != id || start !in 0 until chunkEnd - chunkStart) return
        val at = chunkStart + start
        if (at > 0 && Character.isSurrogatePair(utterance[at - 1], utterance[at])) return
        cursor = at
    }

    override fun done(id: String) {
        if (active != id || expired()) return
        if (state != SpeechState.Playing) { pause("系统未确认实际开始朗读。"); return }
        active = null
        cursor = chunkEnd
        if (cursor < utterance.length) { queue(); return }
        if (example) { pause("试听结束"); return }
        cursor = 0
        segment++
        queueSelected()
    }

    override fun failed(id: String, reason: String) { if (active == id) pause(reason) }
    override fun focusLost() { if (busy) pause("已失去音频焦点，朗读已暂停。") }

    private fun invalidate() {
        active = null
        watchdog?.cancel()
        output.silence()
        if (example) {
            cursor = readingCursor
            example = false
        }
    }

    fun pause(reason: String = "已暂停") {
        val wasExample = example
        invalidate()
        if (wasExample) {
            previewResult = reason
            state = readingState
            message = readingMessage
        } else {
            state = SpeechState.Paused
            message = reason
        }
    }

    fun stop(reason: String = "已停止") {
        invalidate()
        sleepFor(0)
        previewResult = null
        cursor = 0
        segment = 0
        state = SpeechState.Idle
        message = reason
        onStopped?.invoke()
    }

    fun sleepFor(millis: Long) {
        timer?.cancel()
        deadline = if (millis > 0) now() + millis else 0
        if (millis > 0) timer = scope.launch { delay(millis); expired() }
    }

    fun checkDeadline() { expired() }

    private fun expired(): Boolean {
        if (deadline == 0L || now() < deadline) return false
        stop("睡眠定时已到，朗读已停止。")
        return true
    }

    fun close() {
        closed = true
        active = null
        watchdog?.cancel()
        timer?.cancel()
        output.close()
    }
}
