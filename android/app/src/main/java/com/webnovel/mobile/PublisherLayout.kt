package com.webnovel.mobile

import android.net.Uri
import android.webkit.WebView
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.activity.compose.BackHandler
import androidx.compose.ui.layout.layout
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.semantics.clearAndSetSemantics
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.suspendCancellableCoroutine
import org.json.JSONObject
import java.io.Serializable
import kotlin.coroutines.resume

private data class Reference(val slot: Int, val top: Int, val left: Int, val document: String, val anchor: String) : Serializable {
    fun json() = JSONObject().put("slot", slot).put("top", top).put("left", left)
        .put("document", document).put("anchor", anchor)
}

private data class Place(val document: String = "", val anchor: String = "", val ref: Reference? = null) : Serializable
private data class Visit(val from: Place, val kind: String) : Serializable
private data class LayoutPath(val place: Place = Place(), val trail: List<Visit> = emptyList()) : Serializable {
    fun back(index: Int = trail.lastIndex) = LayoutPath(trail[index].from, trail.take(index))

    fun follow(url: Uri): LayoutPath? {
        if (url.getQueryParameter("from") != place.document) return null
        val kind = url.getQueryParameter("kind") ?: return null
        if (kind !in listOf("note", "backlink", "link")) return null
        if (kind == "backlink") {
            val note = trail.indexOfLast { it.kind == "note" }
            if (note >= 0) return back(note)
        }
        val document = url.getQueryParameter("document")?.takeIf(String::isNotEmpty) ?: return null
        val anchor = url.getQueryParameter("anchor").orEmpty()
        val slot = url.getQueryParameter("slot")?.toIntOrNull()?.takeIf { it >= 0 } ?: return null
        val top = url.getQueryParameter("top")?.toIntOrNull() ?: return null
        val left = url.getQueryParameter("left")?.toIntOrNull() ?: return null
        val reference = Reference(slot, top, left, document, anchor)
        return LayoutPath(Place(document, anchor), trail + Visit(place.copy(ref = reference), kind))
    }
}

private suspend fun WebView.present(page: JSONObject, ref: Reference?): Boolean = suspendCancellableCoroutine { waiting ->
    evaluateJavascript("window.openPublication($page,${ref?.json() ?: "null"})") {
        if (waiting.isActive) waiting.resume(it == "true")
    }
}

/** Keep the reader's exact scroll state while only the active surface participates in input and accessibility. */
@Composable
internal fun PublisherReaderScaffold(
    gateway: EngineGateway, ep: EngineEndpoint, bookKey: String, chapterUrl: String?, close: () -> Unit,
    topBar: @Composable () -> Unit, bottomBar: @Composable () -> Unit,
    content: @Composable (PaddingValues) -> Unit,
) {
    Box(Modifier.fillMaxSize()) {
        val semantics = if (chapterUrl == null) Modifier else Modifier.clearAndSetSemantics {}
        Scaffold(modifier = semantics.layout { measurable, constraints ->
            val reader = measurable.measure(constraints)
            layout(reader.width, reader.height) { if (chapterUrl == null) reader.placeRelative(0, 0) }
        }, topBar = topBar, bottomBar = bottomBar, content = content)
        if (chapterUrl != null) PublisherLayout(gateway, ep, bookKey, chapterUrl, close)
    }
}

@Composable
internal fun PublisherLayout(gateway: EngineGateway, ep: EngineEndpoint, bookKey: String, chapterUrl: String, close: () -> Unit) {
    var current by rememberSaveable(bookKey, chapterUrl) { mutableStateOf(LayoutPath()) }
    var requested by remember { mutableStateOf(current) }
    var attempt by remember { mutableIntStateOf(0) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var title by rememberSaveable { mutableStateOf("") }
    var browser by remember { mutableStateOf<WebView?>(null) }
    fun request(path: LayoutPath) {
        requested = path
        loading = true
        error = ""
        attempt++
    }
    fun back() {
        if (current.trail.isEmpty()) close() else request(current.back())
    }
    val follow by rememberUpdatedState<(Uri) -> Unit> { url ->
        if (!loading) current.follow(url)?.let(::request)
    }
    LaunchedEffect(browser, attempt) {
        val view = browser ?: return@LaunchedEffect
        val path = requested
        val place = path.place
        try {
            val query = Uri.Builder().apply {
                if (place.document.isEmpty()) appendQueryParameter("chapter_url", chapterUrl)
                else {
                    appendQueryParameter("document", place.document)
                    if (place.anchor.isNotEmpty()) appendQueryParameter("anchor", place.anchor)
                }
            }.build().encodedQuery
            val page = gateway.httpText(ep.port, bookPath(bookKey, "/publisher-layout?$query")).parsed()
            val document = page.getString("document")
            val anchor = page.getString("anchor")
            val heading = page.getString("title")
            val sameTarget = if (place.document.isEmpty()) page.getString("chapter_url") == chapterUrl
                else document == place.document && anchor == place.anchor
            check(document.isNotEmpty() && sameTarget) {
                "出版文档的位置已变化，请重新打开。"
            }
            // Only commit the native trail after the target has also been found in the rendered document.
            val payload = JSONObject().put("document", document).put("anchor", anchor).put("title", heading)
                .put("html", page.getString("html")).put("css", page.getString("css"))
            val displayed = withContext(Dispatchers.Main.immediate) { view.present(payload, place.ref) }
            check(displayed) { "无法定位出版正文中的目标，请重试或返回。" }
            current = path.copy(place = place.copy(document = document, anchor = anchor))
            title = heading
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "无法读取出版原件" }
        loading = false
    }
    BackHandler(onBack = ::back)
    Surface(Modifier.fillMaxSize().testTag("publisher_layout")) {
        Column(Modifier.fillMaxSize().safeDrawingPadding()) {
            Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = ::back) {
                    Text(when (current.trail.lastOrNull()?.kind) {
                        null -> "返回正文"
                        "note" -> "返回引用处"
                        else -> "返回上一处"
                    })
                }
                Text(title.ifBlank { "出版排版" }, Modifier.weight(1f).padding(horizontal = 6.dp),
                    maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.titleMedium)
                if (current.trail.isNotEmpty()) TextButton(onClick = close) { Text("关闭排版") }
            }
            Box(Modifier.fillMaxWidth().weight(1f)) {
                AndroidView(modifier = Modifier.fillMaxSize(), factory = { ctx ->
                    publisherDocumentView(ctx, ep, bookKey, { follow(it) }, { browser = it })
                }, onRelease = { it.stopLoading(); it.destroy() }, update = {})
                if (loading) LinearProgressIndicator(Modifier.fillMaxWidth().align(Alignment.TopCenter))
                if (error.isNotBlank()) Surface(Modifier.fillMaxWidth().align(Alignment.BottomCenter),
                    color = MaterialTheme.colorScheme.errorContainer) {
                    Row(Modifier.padding(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(error, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                        TextButton(onClick = { request(requested) }) { Text("重试") }
                    }
                }
            }
        }
    }
}
