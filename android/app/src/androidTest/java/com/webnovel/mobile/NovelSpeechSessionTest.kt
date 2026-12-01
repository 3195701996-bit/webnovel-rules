package com.webnovel.mobile

import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancel
import java.util.Locale
import org.junit.Assert.*
import org.junit.Test

class NovelSpeechSessionTest {
    private val local = SpeechVoice("local", Locale.US, false)
    private val remote = SpeechVoice("remote", Locale.US, true)

    private fun plain(lines: List<String>): SpeechScript = lines.map {
        if (it == "[图]") emptyList() else listOf(SpeechSegment(SpeechRole.Text, it))
    }

    private class Driver : SpeechOutput {
        lateinit var events: SpeechEvents
        val requests = mutableListOf<Pair<String, String>>()
        var stopped = 0
        var focusAvailable = true
        override fun open(events: SpeechEvents) { this.events = events }
        override fun focus() = focusAvailable
        override fun say(id: String, text: String, voice: SpeechVoice, rate: Float): Boolean {
            requests.add(id to text)
            return true
        }
        override fun silence() { stopped++ }
        override fun close() { stopped++ }
    }

    @Test fun explicitStartLocalVoicePauseLossSupersededCallbacksAndDeadline() {
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            val scope = CoroutineScope(Dispatchers.Main.immediate)
            val output = Driver()
            var now = 100L
            val heard = mutableListOf<Int>()
            val lines = listOf("第一段", "[图]", "ab𠀀".repeat(120), "末段")
            val session = NovelSpeechSession(output, scope, plain(lines), 0,
                { heard.add(it) }, {}, { false }, { now })
            try {
                session.open()
                output.events.ready(listOf(remote, local), "")
                assertEquals(local, session.voice)
                assertTrue(output.requests.isEmpty())
                session.play()
                val old = output.requests.last().first
                assertEquals(SpeechState.Waiting, session.state)
                assertTrue(heard.isEmpty())
                output.events.started(old)
                assertEquals(listOf(0), heard)
                output.events.done(old)
                val next = output.requests.last()
                assertEquals(2, session.paragraph)
                assertTrue(Character.isLowSurrogate(next.second.last()) || !Character.isSurrogate(next.second.last()))
                output.events.started(next.first)
                output.events.range(next.first, 4)
                output.events.focusLost()
                output.events.done(next.first)
                assertEquals(SpeechState.Paused, session.state)
                session.play()
                val resumed = output.requests.last()
                assertEquals(lines[2].substring(4, 324), resumed.second)
                session.choose(remote)
                session.play()
                assertEquals(resumed, output.requests.last())
                assertTrue(session.message.contains("断网"))
                session.choose(local)
                session.sleepFor(100)
                session.sleepFor(0)
                now += 120
                session.play()
                val last = output.requests.last().first
                output.events.started(last)
                assertEquals(SpeechState.Playing, session.state)
                session.sleepFor(100)
                now += 101
                output.events.done(last)
                output.events.started(old)
                assertEquals(SpeechState.Idle, session.state)
                assertEquals(0L, session.deadline)
                assertTrue(session.message.contains("定时已到"))
                assertEquals(last, output.requests.last().first)
                session.close()
                output.events.started(last)
                assertEquals(SpeechState.Idle, session.state)
            } finally { scope.cancel() }
        }
    }

    @Test fun pronunciationPreviewUsesSameVoiceWithoutMovingOrSavingAndIgnoresLateCallbacks() {
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            val scope = CoroutineScope(Dispatchers.Main.immediate)
            val output = Driver()
            val saved = mutableListOf<Int>()
            val moved = mutableListOf<Int>()
            val displayed = listOf("句".repeat(6) + "小舟", "[图]", "單行")
            val rules = NovelPronunciations(listOf(Pronunciation("單", "短"), Pronunciation("單行", "小舟"),
                Pronunciation("句", "J".repeat(53)), Pronunciation("小舟", "𠮷 sailor")))
            val session = NovelSpeechSession(output, scope, plain(displayed), 0,
                saved::add, moved::add, { false })
            try {
                session.open()
                output.events.ready(listOf(local), "")
                session.setPronunciations(rules)
                session.play()
                val first = output.requests.last()
                assertEquals("J".repeat(318) + "𠮷", first.second)
                output.events.started(first.first)
                output.events.range(first.first, 318)
                session.pause()
                session.preview(rules.render("單行"))
                val example = output.requests.last()
                assertEquals("小舟", example.second)
                output.events.started(example.first)
                output.events.done(example.first)
                assertEquals(SpeechState.Paused, session.state)
                assertEquals(listOf(0), saved)
                assertTrue(moved.isEmpty())
                session.play()
                val resumed = output.requests.last()
                assertEquals("𠮷 sailor", resumed.second)
                output.events.done(example.first)
                assertEquals(resumed, output.requests.last())
                output.events.started(resumed.first)
                output.events.done(resumed.first)
                val second = output.requests.last()
                assertEquals("小舟", second.second)
                assertEquals(listOf(2), moved)
                session.setPronunciations(rules.remove("單行"))
                output.events.started(second.first)
                output.events.done(second.first)
                assertEquals(SpeechState.Paused, session.state)
                session.play()
                assertEquals("短行", output.requests.last().second)
                assertEquals(displayed[2], session.selectedText())
                assertEquals(2, session.paragraph)
            } finally { session.close(); scope.cancel() }
        }
    }

    @Test fun changeRolesAtLiveSegmentKeepsOrdinaryCoordinatesAndIgnoresStoppedAudio() {
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            val scope = CoroutineScope(Dispatchers.Main.immediate)
            val out = Driver()
            val heard = mutableListOf<Int>()
            val moved = mutableListOf<Int>()
            val script = listOf(emptyList(), listOf(SpeechSegment(SpeechRole.Page, "15"),
                SpeechSegment(SpeechRole.Text, "正文𠮷"), SpeechSegment(SpeechRole.Note, "注释"),
                SpeechSegment(SpeechRole.Image, "插图")), emptyList(), listOf(SpeechSegment(SpeechRole.Text, "尾段")))
            val all = SpeechRole.entries.toSet()
            val session = NovelSpeechSession(out, scope, script, 0, heard::add, moved::add, { true })
            fun finish() {
                val id = out.requests.last().first
                out.events.started(id)
                out.events.done(id)
            }
            try {
                session.open()
                out.events.ready(listOf(local), "")
                session.play()
                val text = out.requests.single()
                assertEquals("正文𠮷", text.second)
                out.events.started(text.first)
                out.events.range(text.first, 2)
                session.setRoles(all)
                assertEquals(text, out.requests.single())
                session.pause()
                session.play()
                assertEquals("𠮷", out.requests.last().second)
                finish()
                val note = out.requests.last()
                assertEquals("注释", note.second)
                session.setRoles(all - SpeechRole.Note)
                assertEquals("插图", out.requests.last().second)
                out.events.done(note.first)
                assertEquals(1, session.paragraph)
                finish()
                assertEquals("尾段", out.requests.last().second)
                finish()
                assertEquals(listOf(1,3), moved)
                assertEquals(listOf(1,1,1,3), heard)
                assertEquals(SpeechState.Ended, session.state)
            } finally { session.close(); scope.cancel() }
        }
    }

    @Test fun missingEngineRemoteOnlyAndDeniedFocusNeverClaimPlayback() {
        InstrumentationRegistry.getInstrumentation().runOnMainSync {
            val scope = CoroutineScope(Dispatchers.Main.immediate)
            try {
                for (voices in listOf(emptyList(), listOf(remote))) {
                    val output = Driver()
                    val session = NovelSpeechSession(output,scope,plain(listOf("原文")),0,{}, {}, {true})
                    session.open()
                    output.events.ready(voices, if (voices.isEmpty()) "无声音" else "")
                    session.play()
                    assertNull(session.voice)
                    assertTrue(session.message.isNotBlank())
                    if (voices.isNotEmpty()) {
                        output.focusAvailable = false
                        session.choose(remote)
                        session.play()
                        assertTrue(session.message.contains("焦点"))
                    }
                    assertTrue(output.requests.isEmpty())
                    session.close()
                }
            } finally { scope.cancel() }
        }
    }
}
