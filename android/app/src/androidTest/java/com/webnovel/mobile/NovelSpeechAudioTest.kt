package com.webnovel.mobile

import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import org.junit.Assert.*
import org.junit.Test

/** Capability acceptance on a dedicated offline emulator with a provisioned system voice. */
class NovelSpeechAudioTest {
    @Test fun installedVoiceProducesNonSilentWave() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val ready = CountDownLatch(1)
        var init = -1
        val tts = TextToSpeech(context) { init = it; ready.countDown() }
        val target = File(context.cacheDir, "speech051-evidence.wav")
        try {
            assertTrue(ready.await(20, TimeUnit.SECONDS))
            assertEquals(TextToSpeech.SUCCESS, init)
            val voice = tts.voices.orEmpty().filter { !it.isNetworkConnectionRequired &&
                TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features.orEmpty() }
                .sortedBy { it.locale.language != "en" }.firstOrNull()
            assertNotNull("引擎 ${tts.defaultEngine} 缺少本机声音：${tts.voices?.size}", voice)
            assertEquals(TextToSpeech.SUCCESS, tts.setVoice(voice!!))
            val done = CountDownLatch(1)
            var ok = false
            tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                override fun onStart(id: String) {}
                override fun onDone(id: String) { ok = true; done.countDown() }
                override fun onError(id: String) { done.countDown() }
            })
            assertEquals(TextToSpeech.SUCCESS, tts.synthesizeToFile(
                "At sunrise the keeper opened the observatory and recorded the tide.", null, target, "evidence"))
            assertTrue(done.await(25, TimeUnit.SECONDS))
            assertTrue("真实引擎合成失败", ok)
            val bytes = target.readBytes()
            assertEquals("RIFF", String(bytes, 0, 4, Charsets.US_ASCII))
            assertEquals("WAVE", String(bytes, 8, 4, Charsets.US_ASCII))
            val header = ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
            var i = 12
            var data = 0
            while (i + 8 <= bytes.size) {
                val size = header.getInt(i + 4)
                require(size >= 0 && size <= bytes.size - i - 8)
                if (String(bytes, i, 4, Charsets.US_ASCII) == "data") {
                    data = size
                    assertTrue("音频数据没有波形变化", bytes.sliceArray(i + 8 until i + 8 + size).toSet().size > 16)
                    break
                }
                i += 8 + size + size % 2
            }
            assertTrue(data > 4096)
            Log.i("Speech051", "engine=${tts.defaultEngine} voice=${voice.name} network=false wave=${bytes.size} pcm=$data")
        } finally { tts.shutdown() }
    }
}
