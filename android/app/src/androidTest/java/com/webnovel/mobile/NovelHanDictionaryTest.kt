package com.webnovel.mobile

import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Assert.assertEquals
import org.junit.Test

class NovelHanDictionaryTest {
    @Test fun embeddedWebRoutesServeTheSameWordTables() = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        try {
            val port = (gateway.connect() as EngineState.Ready).endpoint.port
            for (mode in listOf(NovelHanMode.Traditional, NovelHanMode.Simplified)) {
                val reply = gateway.httpText(port, "/api/reader/han/${mode.key}.tsv")
                assertEquals(200, reply.code)
                val convert = loadNovelHanConverter(ctx, mode)
                var count = 0
                for (row in reply.body.lineSequence().filter { it.isNotBlank() }) {
                    val word = row.substringBefore('\t')
                    val mapped = row.substringAfter('\t').substringBefore(' ')
                    assertEquals(word, mapped, convert(word))
                    count++
                }
                assertTrue("词表应包括常用字与词组", count > 4000)
            }
        } finally {
            gateway.close()
        }
    }

    @Test fun packagedDictionariesConvertPhrasesAndAstralCharactersBeforeEngineStartup() = runBlocking {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val simplified = "测站记录头发发展。皇后后来复查东西方向，干燥的岩层。㓆间。🧭"
        val traditional = "測站記錄頭髮發展。皇后後來複查東西方向，乾燥的岩層。𠗣間。🧭"
        assertEquals(simplified, loadNovelHanConverter(context, NovelHanMode.Original)(simplified))
        val start = android.os.SystemClock.elapsedRealtime()
        val convert = loadNovelHanConverter(context, NovelHanMode.Traditional)
        val loaded = android.os.SystemClock.elapsedRealtime()
        assertEquals(traditional, convert(simplified))
        val text = simplified.repeat(600)
        val result = convert(text)
        val end = android.os.SystemClock.elapsedRealtime()
        assertEquals(traditional.repeat(600), result)
        assertEquals(text.codePointCount(0, text.length), result.codePointCount(0, result.length))
        assertEquals(simplified, loadNovelHanConverter(context, NovelHanMode.Simplified)(traditional))
        println("OpenCC s2t table ${loaded - start} ms; ${text.codePointCount(0, text.length)} characters ${end - loaded} ms")
    }
}
