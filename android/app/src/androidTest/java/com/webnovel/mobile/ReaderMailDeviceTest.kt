package com.webnovel.mobile

import android.view.View
import android.view.ViewGroup
import android.view.inspector.WindowInspector
import android.webkit.WebView
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.net.InetAddress
import java.net.ServerSocket
import java.util.UUID
import java.util.concurrent.ArrayBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test

class ReaderMailDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            val pkg = InstrumentationRegistry.getInstrumentation().targetContext.packageName
            val avd = Shell.run("getprop ro.boot.qemu.avd_name").trim()
            assumeTrue((pkg.endsWith(".readermailqa") && avd == "ReaderMail087") ||
                (pkg.endsWith(".missingqa") && avd == "ReaderExport120"))
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst = InstrumentationRegistry.getInstrumentation()
    private lateinit var web: WebView

    private fun js(code: String) = readerMailScript(web, code)

    private fun until(expr: String) = ui.waitUntil(expr, 25_000) { js(expr) == "true" }

    @Test fun confirmSelectedEditionReceivesOneReadableAttachment() {
        val book = SelfTestBook("mail087-" + UUID.randomUUID(), "浅湾观测记录")
        val evidence = File(inst.targetContext.filesDir, "reader087-received.eml")
        val messages = ArrayBlockingQueue<String>(2)
        ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { relay ->
            val receiver = thread(isDaemon = true) {
                val client = try { relay.accept() } catch (e: java.net.SocketException) {
                    if (relay.isClosed) return@thread else throw e
                }
                client.use { peer ->
                    peer.soTimeout = 20000
                    val reader = peer.getInputStream().bufferedReader(Charsets.US_ASCII)
                    val writer = peer.getOutputStream().bufferedWriter(Charsets.US_ASCII)
                    fun reply(line: String) { writer.write(line + "\r\n"); writer.flush() }
                    var recipient = ""
                    reply("220 loopback")
                    while (true) {
                        val line = reader.readLine() ?: break
                        when (line.substringBefore(' ').uppercase()) {
                            "EHLO", "HELO", "MAIL" -> reply("250 OK")
                            "RCPT" -> { recipient = line; reply("250 OK") }
                            "DATA" -> {
                                reply("354 send data")
                                evidence.bufferedWriter(Charsets.US_ASCII).use { output ->
                                    while (true) {
                                        val data = requireNotNull(reader.readLine())
                                        if (data == ".") break
                                        output.write(data.removePrefix(".") + "\r\n")
                                    }
                                }
                                messages.put(recipient)
                                reply("250 stored")
                            }
                            "QUIT" -> { reply("221 bye"); break }
                            else -> reply("502 unknown")
                        }
                    }
                }
            }
            try {
                book.create()
                ui.activityRule.scenario.recreate()
                ui.openCachedNovel(book.title)
                ui.novelTool(hasTestTag("reader_edition_button")).performClick()
                ui.onNodeWithTag("reader_edition_format_epub").performScrollTo().performClick()
                ui.onNodeWithTag("reader_edition_keep_missing").performScrollTo().performClick()
                ui.onNodeWithTag("reader_mail_open").performScrollTo().performClick()
                ui.waitUntil("本机投递确认页", 30000) {
                    val found = readerMailPage()
                    found?.let { web = it }
                    found != null
                }
                // JavaScript is enabled only by the test driver to operate the real HTML forms.
                until("document.querySelector('h2')?.textContent === '浅湾观测记录'")
                js("""(() => {const f=document.querySelector('input[value="transport"]').form;
                    f.host.value='127.0.0.1'; f.port.value='${relay.localPort}'; f.security.value='loopback';
                    f.sender.value='sender@fixture.invalid'; f.requestSubmit();})()""")
                until("document.querySelector('input[name=port]')?.defaultValue === '${relay.localPort}'")
                js("""(() => {const f=document.querySelector('input[value="address"]').form;
                    f.address.value='device@fixture.invalid'; f.requestSubmit();})()""")
                until("!!document.querySelector('input[value=send]')")
                assertTrue(js("document.body.innerText").contains("含 2 个缺章占位"))
                assertTrue(messages.isEmpty())
                js("document.querySelector('input[value=send]').form.requestSubmit()")
                until("document.body.innerText.includes('SMTP 已接收该副本')")
                assertEquals("rcpt TO:<device@fixture.invalid>".lowercase(), messages.take().lowercase())
                assertTrue(evidence.readText().contains("application/epub+zip"))
                val raw = evidence.readText()
                val encoded = raw.substringAfter("Content-Transfer-Encoding: base64").substringAfter("\r\n\r\n")
                    .substringBefore("\r\n--")
                val epub = android.util.Base64.decode(encoded, android.util.Base64.DEFAULT)
                val chapters = StringBuilder()
                java.util.zip.ZipInputStream(epub.inputStream()).use { zip ->
                    while (true) {
                        val entry = zip.nextEntry ?: break
                        if (entry.name.endsWith(".xhtml")) chapters.append(zip.readBytes().toString(Charsets.UTF_8))
                    }
                }
                assertTrue(chapters.contains(SelfTestBook.CHAPTER1_BODY_1))
                assertTrue(chapters.contains("本章下载失败"))
                assertTrue(chapters.contains("本章尚无已下载的正文"))
                assertFalse(chapters.contains(SelfTestBook.FAILED_REASON))
                js("document.body.replaceChildren(); location.reload()")
                until("document.body.innerText.includes('SMTP 已接收该副本') && !document.querySelector('input[value=send]')")
                receiver.join(3000)
                assertFalse(receiver.isAlive)
            } finally {
                book.cleanupFixtureOnly()
            }
        }
    }
}

internal fun readerMailPage(): WebView? {
    fun find(v: View): WebView? {
        if (v is WebView) return v
        if (v is ViewGroup) for (i in 0 until v.childCount) find(v.getChildAt(i))?.let { return it }
        return null
    }
    var web: WebView? = null
    InstrumentationRegistry.getInstrumentation().runOnMainSync {
        web = WindowInspector.getGlobalWindowViews().mapNotNull(::find)
            .firstOrNull { it.url.orEmpty().contains("/reader-mail/") }
        web?.settings?.javaScriptEnabled = true
    }
    return web
}

internal fun readerMailScript(web: WebView, code: String): String {
    val result = ArrayBlockingQueue<String>(1)
    InstrumentationRegistry.getInstrumentation().runOnMainSync {
        web.evaluateJavascript(code) { result.offer(it) }
    }
    return requireNotNull(result.poll(5, TimeUnit.SECONDS))
}
