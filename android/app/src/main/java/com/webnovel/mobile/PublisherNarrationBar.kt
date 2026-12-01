package com.webnovel.mobile

import android.net.Uri
import android.text.format.DateUtils
import android.view.ViewTreeObserver
import android.webkit.WebView
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.suspendCancellableCoroutine
import org.json.JSONArray
import org.json.JSONObject
import kotlin.coroutines.resume

@Composable
internal fun PublisherNarrationBar(gateway: EngineGateway, ep: EngineEndpoint, book: String,
    view: WebView, document: String, chapter: String, catalog: List<OfflineStore.OfflineNovelRow>,
    onCueChapter: (String) -> Unit, resumePlayback: Boolean, consumeResume: () -> Unit,
    move: (String, Boolean) -> Unit, listen: (((String) -> Unit)?) -> Unit, close: () -> Unit) {
    val ctx = LocalContext.current.applicationContext
    val owner = LocalLifecycleOwner.current
    val privateReading = LocalPrivateReading.current
    var track by remember { mutableStateOf<PublicationTrack?>(null) }

    var error by remember { mutableStateOf("") }
    var attempt by remember { mutableIntStateOf(0) }
    val doc = JSONObject.quote(document)
    LaunchedEffect(attempt) {
        error = ""
        try {
            val response = gateway.httpText(ep.port, bookPath(book, "/narration?document=" + Uri.encode(document))).parsed()
            val found = PublicationTrack(response, book, document)

            val anchors = JSONArray(found.cues.map { it.anchor }.distinct())
            val matched = withContext(Dispatchers.Main.immediate) {
                suspendCancellableCoroutine { wait ->
                    view.evaluateJavascript("window.bindNarration($doc,$anchors)") { if (wait.isActive) wait.resume(it == "true") }
                }
            }
            check(matched) { "旁白句段与当前出版正文不符，请重新打开。" }
            track = found
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "旁白信息无法读取"; consumeResume() }
    }
    val latestMove by rememberUpdatedState(move)
    val p = track?.let { t -> remember(t) {
        PublicationPlayer(ctx, ep, t, book, document, chapter, privateReading) {
            t.next?.takeIf { it != chapter }?.let { latestMove(it, true) }
        }
    } }
    DisposableEffect(p, owner) {
        val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_PAUSE) p?.pause() }
        owner.lifecycle.addObserver(observer)
        val focus = ViewTreeObserver.OnWindowFocusChangeListener { focused -> if (!focused) p?.pause() }
        view.viewTreeObserver.addOnWindowFocusChangeListener(focus)
        listen(if (p == null) null else { anchor ->
            val index = p.track.cues.indexOfFirst { it.anchor == anchor }
            if (index >= 0 && owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) p.select(index)
        })
        onDispose {
            listen(null)
            owner.lifecycle.removeObserver(observer)
            if (view.viewTreeObserver.isAlive) view.viewTreeObserver.removeOnWindowFocusChangeListener(focus)
            p?.pause()
            if (p != null) view.evaluateJavascript("window.bindNarration($doc,[])", null)
        }
    }
    val cue = p?.cue
    LaunchedEffect(cue?.chapter) { onCueChapter(cue?.chapter.orEmpty()) }
    LaunchedEffect(cue?.id) {
        if (cue != null) withContext(Dispatchers.Main.immediate) {
            view.evaluateJavascript("window.markNarration($doc,${JSONObject.quote(cue.anchor)})", null)
        }
    }
    LaunchedEffect(p) {
        if (p != null && resumePlayback) {
            consumeResume()
            withContext(Dispatchers.Main.immediate) {
                if (view.hasWindowFocus() && owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) {
                    p.select(p.track.cues.indexOfFirst { it.chapter == chapter }.coerceAtLeast(0))
                }
            }
        }
    }
    Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp).testTag("publisher_narration")) {
        if (error.isNotEmpty()) {
            Text(error, color = MaterialTheme.colorScheme.error)
            Row {
                TextButton(onClick = { attempt++ }) { Text("重试") }
                TextButton(onClick = close) { Text("收起旁白") }
            }
        } else if (p == null) Text("正在读取旁白…")
        else {
            if (cue == null) Text("本出版文档没有可播放的旁白。")
            else {
                Text(cue.text, maxLines = 2, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.testTag("narration_sentence"))
                val seconds by remember(p) { derivedStateOf { p.position / 1000 } }
                Text("${p.status} · ${p.index + 1}/${p.track.cues.size} · ${DateUtils.formatElapsedTime(seconds.toLong())}",
                    style = MaterialTheme.typography.bodySmall, modifier = Modifier.testTag("narration_status"))
                val end = cue.end ?: p.duration
                if (end > cue.begin) LinearProgressIndicator(progress = {
                    ((p.position - cue.begin).toFloat() / (end - cue.begin)).coerceIn(0f, 1f)
                }, modifier = Modifier.fillMaxWidth().testTag("narration_clip_progress"))
            }
            if (p.track.skipped > 0) Text("已略过 ${p.track.skipped} 个无效片段", style = MaterialTheme.typography.bodySmall)
            Row {
                val cues = p.track.cues
                val previous = (p.index - 1 downTo 0).firstOrNull { cues[it].chapter != cue?.chapter }
                val next = (p.index + 1 until cues.size).firstOrNull { cues[it].chapter != cue?.chapter }
                // Older timelines omit adjacent URLs on silent covers. Match the current edition's saved chapter.
                val silent = remember(catalog, p) {
                    val row = if (cues.isEmpty() && p.track.previous == null && p.track.next == null)
                        catalog.withIndex().singleOrNull { it.value.url == chapter }?.index else null
                    fun neighbor(step: Int) = row?.let { catalog.getOrNull(it + step)?.url }?.takeIf { url ->
                        url.startsWith("urn:webnovel:local:${p.track.edition}:") && catalog.count { it.url == url } == 1
                    }
                    neighbor(-1) to neighbor(1)
                }
                val previousUrl = p.track.previous ?: silent.first
                val nextUrl = p.track.next ?: silent.second
                TextButton(enabled = previous != null || previousUrl != null, onClick = {
                    if (previous != null) p.select(cues.indexOfFirst { it.chapter == cues[previous].chapter }, p.busy)
                    else previousUrl?.let { move(it, p.busy) }
                }) { Text("上一章") }
                TextButton(enabled = cue != null, onClick = { if (p.busy) p.pause() else p.play() }) {
                    Text(if (p.busy) "暂停" else "播放")
                }
                TextButton(enabled = next != null || nextUrl != null, onClick = {
                    if (next != null) p.select(next, p.busy) else nextUrl?.let { move(it, p.busy) }
                }) { Text("下一章") }
                TextButton(onClick = close) { Text("收起") }
            }
        }
    }
}
