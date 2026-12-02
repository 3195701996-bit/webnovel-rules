package com.webnovel.mobile

import java.util.Locale
import org.junit.Assert.*
import org.junit.Test

class DialoguePlaybackTest {
    private class Voice : SpeechOutput {
        val calls = mutableListOf<Pair<String, String>>()
        lateinit var events: SpeechEvents
        var allowFocus = true

        override fun open(events: SpeechEvents) {
            this.events = events
        }

        override fun focus() = allowFocus

        override fun say(id: String, text: String, voice: SpeechVoice, rate: Float): Boolean {
            calls += id to text
            return true
        }

        override fun silence() {}

        override fun close() {}
    }

    private fun line(text: String) = DialogueLine(0f, 0f, .3f, .1f, text)

    private val english = SpeechVoice("local", Locale.ENGLISH, false)

    @Test
    fun onlyActiveUtteranceCanAdvanceAfterManualMoveAndClose() {
        val output = Voice()
        val player = DialoguePlayback(output)
        player.open()
        player.lines = listOf(line("Tide"), line("Moon"))
        output.events.ready(listOf(english), "")
        player.speak()
        val old = output.calls.single().first
        player.move(1)
        output.events.done(old)
        assertEquals(1, output.calls.size)
        player.speak()
        val current = output.calls.last().first
        output.events.failed(old, "late")
        assertTrue(player.active)
        output.events.done(current)
        assertEquals("本页朗读完毕", player.message)
        player.close()
        output.events.started(current)
        output.events.done(current)
        assertEquals(2, output.calls.size)
    }

    @Test
    fun unavailableLocalLanguageAndAudioFocusLeavePageReadable() {
        val output = Voice()
        val player = DialoguePlayback(output)
        player.open()
        player.lines = listOf(line("灯光"), line("Moon"))
        output.events.ready(listOf(english, SpeechVoice("online", Locale.CHINESE, true)), "")
        assertFalse(player.canRead)
        player.move(1)
        assertTrue(player.canRead)
        output.allowFocus = false
        player.speak()
        assertTrue(output.calls.isEmpty())
        assertFalse(player.active)
    }
}
