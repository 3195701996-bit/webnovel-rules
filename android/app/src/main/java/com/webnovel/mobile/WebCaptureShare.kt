package com.webnovel.mobile

import android.app.Application
import android.content.Intent
import android.net.Uri
import android.text.Html
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.runtime.*
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONObject

internal enum class WebCaptureScope(val wire: String, val label: String) {
    Link("link", "仅链接"), Selection("selection", "网页选段"), Article("article", "本页全文"), Range("range", "按首末章")
}

internal data class SharedPage(val url: String, val title: String, val text: String) {
    companion object {
        private val urlLine = Regex("""https?://[^\s<>]+""", RegexOption.IGNORE_CASE)
        private fun web(value: String) = urlLine.matches(value) && !Uri.parse(value).host.isNullOrEmpty()

        fun read(intent: Intent): SharedPage? {
            val mime = intent.type?.substringBefore(';')?.trim()?.lowercase()
            if (intent.action != Intent.ACTION_SEND || mime !in
                setOf("text/plain", "text/html", "text/uri-list")) return null
            val clip = intent.clipData
            val items = (0 until (clip?.itemCount ?: 0)).map { clip!!.getItemAt(it) }
            val title = (intent.getCharSequenceExtra(Intent.EXTRA_SUBJECT)
                ?: intent.getCharSequenceExtra(Intent.EXTRA_TITLE))?.toString().orEmpty().trim()
            val plain = intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString()
                ?: items.firstNotNullOfOrNull { it.text }?.toString()
            val html = intent.getStringExtra(Intent.EXTRA_HTML_TEXT)
                ?: items.firstNotNullOfOrNull { it.htmlText }
            // Never coerce a content URI to text. Browsers can provide the text and its URL separately.
            val raw = if (!plain.isNullOrBlank()) {
                if (mime == "text/html" && plain.trimStart().startsWith("<"))
                    Html.fromHtml(plain, Html.FROM_HTML_MODE_COMPACT).toString() else plain
            } else html?.let { Html.fromHtml(it, Html.FROM_HTML_MODE_COMPACT).toString() }.orEmpty()
            val text = raw.trim()
            if (mime == "text/uri-list") {
                val urls = (text.lineSequence().map(String::trim).filter(::web).toList() +
                    items.mapNotNull { it.uri?.toString()?.takeIf(::web) } + listOfNotNull(intent.dataString?.takeIf(::web))).distinct()
                return SharedPage(urls.singleOrNull().orEmpty(), title, "")
            }
            val explicit = (listOfNotNull(intent.dataString) + items.mapNotNull { it.uri?.toString() })
                .firstOrNull(::web)
            val last = text.substringAfterLast('\n').trim()
            val first = text.substringBefore('\n').trim()
            val url = explicit ?: when {
                web(last) -> last
                web(first) -> first
                else -> text.substringAfterLast(' ').takeIf(::web).orEmpty()
            }
            val passage = when {
                url.isEmpty() -> text
                text == url || text.endsWith(url) && text.getOrNull(text.length - url.length - 1)?.isWhitespace() == true -> text.removeSuffix(url).trimEnd()
                first == url -> text.substringAfter('\n', "").trimStart()
                else -> text
            }
            return SharedPage(url, title, passage.takeUnless { it == title }.orEmpty())
        }
    }
}

internal data class CapturePreview(val url: String, val title: String, val scope: WebCaptureScope,
    val text: String, val revision: String, val existing: Boolean, val versions: Int,
    val rangeBook: JSONObject? = null, val complete: Boolean = true)

internal class WebCaptureSession(application: Application) : AndroidViewModel(application) {
    val gateway = EngineGateway(application)
    var input by mutableStateOf<SharedPage?>(null)
        private set
    lateinit var url: TextFieldState
        private set
    lateinit var title: TextFieldState
        private set
    lateinit var passage: TextFieldState
        private set
    val article = TextFieldState()
    val endUrl = TextFieldState()
    var scope by mutableStateOf(WebCaptureScope.Link)
    var preview by mutableStateOf<CapturePreview?>(null)
        private set
    var busy by mutableStateOf(false)
        private set
    var problem by mutableStateOf("")
        private set
    var bookKey by mutableStateOf("")
        private set
    var saved by mutableStateOf(false)
        private set
    var created by mutableStateOf(false)
        private set

    fun receive(page: SharedPage) {
        if (input != null) return
        url = TextFieldState(page.url)
        title = TextFieldState(page.title)
        passage = TextFieldState(page.text)
        scope = if (page.text.isBlank()) WebCaptureScope.Link else WebCaptureScope.Selection
        input = page
    }

    fun edit() {
        if (busy) return
        problem = ""
        preview = null
        bookKey = ""
    }

    private fun run(action: suspend (Int) -> Unit) {
        if (busy) return
        busy = true
        problem = ""
        viewModelScope.launch {
            try {
                val ready = gateway.connect() as? EngineState.Ready ?: error("本机引擎尚未就绪，请重试。")
                action(ready.endpoint.port)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (e: Exception) {
                problem = e.message ?: "无法完成请求，请重试。"
            } finally { busy = false }
        }
    }

    private fun response(reply: HttpText): JSONObject {
        val data = runCatching { JSONObject(reply.body) }.getOrNull()
        if (!reply.ok || data?.optBoolean("ok") != true) {
            val reason = data?.optString("error").orEmpty().ifBlank { "本机引擎未返回有效结果" }
            error(if (reply.code > 0) "$reason（HTTP ${reply.code}）" else reason)
        }
        return data
    }

    fun inspect() {
        val selected = scope
        if (selected == WebCaptureScope.Range) {
            val body = JSONObject().put("start_url", url.text.toString().trim()).put("end_url", endUrl.text.toString().trim())
                .put("title", title.text.toString())
            run { port ->
                val reply = response(gateway.httpPost(port, "/api/chapter-ranges/preview", body.toString()))
                val book = reply.getJSONObject("book")
                val complete = reply.getBoolean("complete")
                preview = CapturePreview(book.getString("start_url"), book.getString("title"), selected, "",
                    reply.getString("revision"), false, 0, book, complete)
                if (!complete) problem = reply.getString("reason")
            }
            return
        }
        val text = when (selected) {
            WebCaptureScope.Link, WebCaptureScope.Range -> null
            WebCaptureScope.Selection -> passage.text.toString()
            WebCaptureScope.Article -> article.text.toString().takeIf { it.isNotBlank() }
        }
        val body = JSONObject().put("url", url.text.toString().trim()).put("title", title.text.toString())
            .put("scope", selected.wire).put("text", text)
        run { port ->
            val data = response(gateway.httpPost(port, "/api/web-captures/preview", body.toString()))
            require(data.getString("scope") == selected.wire) { "预览范围已变化，请重新选择。" }
            preview = CapturePreview(data.getString("url"), data.getString("title"), selected, data.getString("text"),
                data.getString("revision"), data.getBoolean("existing"), data.getInt("versions"))
        }
    }

    fun save() {
        val p = preview ?: return
        if (saved || !p.complete) return
        if (p.rangeBook != null) {
            val body = JSONObject().put("book", p.rangeBook).put("revision", p.revision)
            run { port ->
                val data = response(gateway.httpPost(port, "/api/chapter-ranges", body.toString()))
                val key = data.getString("key")
                require(data.getString("revision") == p.revision && key.matches(Regex("local_[0-9a-f]{64}"))) {
                    "保存结果与预览不匹配，请重试。"
                }
                created = data.getBoolean("created")
                bookKey = key
                saved = true
            }
            return
        }
        val body = JSONObject().put("url", p.url).put("title", p.title).put("scope", p.scope.wire)
            .put("text", p.text).put("revision", p.revision)
        run { port ->
            val reply = gateway.httpPost(port, "/api/web-captures", body.toString())
            if (reply.code == 409) {
                preview = null
                bookKey = ""
            }
            if (reply.code == 503) {
                val key = runCatching { JSONObject(reply.body).getString("key") }.getOrNull()
                if (key == "local_" + p.revision) bookKey = key
            }
            val data = response(reply)
            val key = data.getString("key")
            require(key == "local_" + p.revision && key.matches(Regex("local_[0-9a-f]{64}"))) { "本地版本标识不匹配，请重试。" }
            bookKey = key
            created = data.getBoolean("created")
            saved = true
        }
    }

    override fun onCleared() { gateway.close() }
}
