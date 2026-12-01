package com.webnovel.mobile

import android.os.SystemClock
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import android.view.ViewTreeObserver
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.withContext

import org.json.JSONObject

internal data class SpeechSource(val chapter: ChapterContent, val lines: List<String>, val markers: Set<String>)

internal class SpeechNavigation(
    val read: suspend (OfflineStore.OfflineNovelCatalog, OfflineStore.OfflineNovelRow) -> SpeechSource?,
    val jump: ((ChapterContent, Int) -> Unit)?,
    val segments: (suspend (ChapterContent) -> JSONObject)? = null,
    val narration: (() -> Unit)? = null,
    val close: () -> Unit,
)

internal fun diskSpeechSource(catalog: OfflineStore.OfflineNovelCatalog, row: OfflineStore.OfflineNovelRow) =
    catalog.read(row)?.let { SpeechSource(it.chapter,
        NovelReadingTime.bodyParagraphs(it.chapter.content, it.chapter.name), it.imageMarkers) }

@Composable
internal fun SpeechButton(enabled: Boolean = true, open: () -> Unit) {
    TextButton(enabled = enabled, onClick = open, contentPadding = PaddingValues(horizontal = 4.dp),
        modifier = Modifier.testTag("novel_speech_open")) { Text("朗读") }
}

@Composable
internal fun NovelSpeechPanel(bookKey: String, chapter: ChapterContent, raw: List<String>, display: NovelHanParagraphs,
                              markers: Set<String>, list: LazyListState, layouts: Map<Int, TextLayoutResult>,
                              firstBodyItem: Int, nav: SpeechNavigation, han: NovelHanSettings, rules: List<NovelAlias>) {
    val context = LocalContext.current.applicationContext
    val privateReading = LocalPrivateReading.current
    val library = remember(context, bookKey) { SpeechLibrary(context, bookKey) }
    val preferences = remember(context) { SpeechRolePreferences(context) }
    var roles by remember { mutableStateOf(preferences.read()) }
    val transform = remember(rules, han.request.convert) { NovelDisplayTransform(rules, han.request.convert) }
    var script by remember(chapter, transform) { mutableStateOf<SpeechScript?>(null) }
    fun firstVisible(): Int {
        val layout = list.layoutInfo
        return layout.visibleItemsInfo.firstOrNull {
            val n = it.index - firstBodyItem
            val measured = layouts[it.index]
            // A previous item can still be laid out in the top content padding after
            // scrollToItem. Start at the reader's content edge, including partial text.
            it.index >= list.firstVisibleItemIndex && n in raw.indices &&
                (raw[n] in markers || measured?.layoutInput?.text?.text == display.paragraphs[n].text && display.paragraphs[n].text.isNotBlank()) &&
                it.offset < layout.viewportEndOffset && it.offset + (measured?.size?.height ?: it.size) > maxOf(0, layout.viewportStartOffset)
        }?.index?.minus(firstBodyItem) ?: -1
    }
    var edition by remember { mutableStateOf("") }
    var revision by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    var checking by remember { mutableStateOf(true) }
    val pronunciationStore = remember(context) { PronunciationStore(context) }
    var pronunciations by remember(bookKey) { mutableStateOf(pronunciationStore.read(bookKey)) }
    var showPronunciations by remember { mutableStateOf(false) }
    var voicePicker by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val owner = LocalLifecycleOwner.current
    var engineAttempt by remember { mutableIntStateOf(0) }
    val player = remember(bookKey, chapter, script, engineAttempt, privateReading) {
        PocketSpeechPlayer.active?.takeIf { script != null && it.key == bookKey && it.edition == edition &&
            it.chapter.url == chapter.url && it.chapter.revision == chapter.revision &&
            it.privateReading == privateReading && it.script == script } ?: PocketSpeechPlayer(
                context, bookKey, chapter, edition, revision, raw, script.orEmpty(), privateReading, firstVisible())
    }
    val session = player.session
    val pocket = PocketSpeechPlayer.active === player
    SideEffect { session.setRoles(roles); session.setPronunciations(pronunciations) }
    LaunchedEffect(session) {
        if (session.paragraph < 0) session.attachVisible(snapshotFlow { firstVisible() }.first { it >= 0 })
    }
    DisposableEffect(player, owner) {
        player.reveal = { list.requestScrollToItem(it + firstBodyItem) }
        if (script != null) player.open()
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                session.checkDeadline()
                if (PocketSpeechPlayer.active === player && session.paragraph >= 0) player.reveal?.invoke(session.paragraph)
            }
            if (event == Lifecycle.Event.ON_PAUSE && session.busy && PocketSpeechPlayer.active !== player)
                session.pause("阅读器已离开前台，朗读已暂停。")
        }
        owner.lifecycle.addObserver(observer)
        onDispose { owner.lifecycle.removeObserver(observer); player.detach() }
    }
    val navigation by rememberUpdatedState(nav)
    var loadAttempt by remember { mutableIntStateOf(0) }
    var epub by remember(bookKey) { mutableStateOf(false) }
    LaunchedEffect(chapter, transform, loadAttempt) {
        checking = true
        error = ""
        try {
            val catalog = withContext(Dispatchers.IO) { library.catalog() }
            epub = catalog.isEpub
            withContext(Dispatchers.IO) {
                check(chapter.downloaded && chapter.url.isNotBlank() && chapter.revision.isNotBlank()) { "当前章节没有可核对的本地正文。" }
                val source = navigation.read(catalog, library.row(catalog, chapter.url))
                check(source?.chapter?.url == chapter.url && source.chapter.revision == chapter.revision &&
                    source.lines == raw) { "当前正文已变化，请重新打开章节核对。" }
                val mapped = navigation.loadScript(context, bookKey, chapter, raw.size, transform)
                Triple(catalog.speechEdition, speechRevision(raw, markers), mapped)
            }.let { (version, body, mapped) -> edition = version; revision = body; script = mapped }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { error = e.message ?: "无法确认本机正文。" }
        finally { checking = false }
    }

    fun locate(place: SpeechPosition?) {
        if (checking) return
        if (session.busy) session.pause()
        checking = true
        error = ""
        scope.launch {
            try {
                val (fresh, paragraph) = withContext(Dispatchers.IO) {
                    val catalog = library.catalog()
                    check(catalog.speechEdition == (place?.edition ?: edition)) { "书籍版本已变化，请核对目录。" }
                    val row = if (place != null) library.row(catalog, place.url) else {
                        val current = library.row(catalog, chapter.url)
                        check(current.index < catalog.total) { "已读到本书末章。" }
                        catalog.downloaded[current.index + 1] ?: error("下一章尚未下载，本次朗读已结束。")
                    }
                    check(navigation.jump != null || row.url == chapter.url) { "停读位置在当前筛选范围以外，请从本书目录打开。" }
                    val source = navigation.read(catalog, row) ?: error("本地正文不可用，请核对目录。")
                    check(source.chapter.downloaded && source.chapter.url == row.url) { "章节身份已变化，请核对目录。" }
                    val n = place?.verify(catalog.speechEdition, source.chapter, source.lines, source.markers)
                        ?: source.lines.indexOfFirst { it.isNotBlank() }
                    check(n in source.lines.indices) { "该章没有可朗读的段落。" }
                    source.chapter to n
                }
                if (!owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)) return@launch
                if (fresh.url == chapter.url) {
                    check(fresh.revision == chapter.revision) { "当前正文已变化，请重新选章。" }
                    session.move(paragraph, continuePlaying = false)
                } else {
                    navigation.jump?.invoke(fresh, paragraph)
                    navigation.close()
                }
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "无法回到原段，请核对目录。" }
            finally { checking = false }
        }
    }

    if (showPronunciations) {
        NovelPronunciationDialog(session.selectedText(), pronunciations, session, save = {
            pronunciationStore.save(bookKey, it)
            pronunciations = it
        }, close = { showPronunciations = false })
        return
    }
    if (voicePicker) {
        AlertDialog(onDismissRequest = { voicePicker = false }, title = { Text("选择系统声音") }, text = {
            LazyColumn { items(session.voices, key = { it.id }) { voice ->
                TextButton(onClick = { session.choose(voice); voicePicker = false }) { Text(voice.label) }
            } }
        }, confirmButton = { TextButton(onClick = { voicePicker = false }) { Text("返回") } })
        return
    }
    var remaining by remember { mutableIntStateOf(0) }
    LaunchedEffect(session.deadline) {
        while (session.deadline > 0) {
            remaining = ((session.deadline - SystemClock.elapsedRealtime()).coerceAtLeast(0) / 1000).toInt()
            delay(1000)
        }
    }
    fun closePanel() { if (PocketSpeechPlayer.active === player) player.stop(); nav.close() }
    AlertDialog(onDismissRequest = ::closePanel, title = { Text("朗读") }, text = {
        SpeechWindowFocus(session) { PocketSpeechPlayer.active !== player }
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).testTag("speech_controls")) {
            if (epub) nav.narration?.let { open ->
                TextButton(onClick = { closePanel(); open() }) { Text("同步旁白") }
            }
            Text("${chapter.name} · ${if (session.paragraph >= 0) "第 ${session.paragraph + 1} 段" else "当前无可见正文"}")
            Text(session.playingText().ifBlank { if (script != null) "此段没有已选的朗读内容。" else "" }, modifier = Modifier.testTag("speech_passage"), maxLines = 3, overflow = TextOverflow.Ellipsis)
            Text(if (checking) "正在核对本地正文…" else if (script == null) "尚未开始朗读" else session.message, modifier = Modifier.testTag("speech_status"))
            if (error.isNotBlank()) Text(error, color = MaterialTheme.colorScheme.error)
            if (!checking && script == null) TextButton(onClick = { loadAttempt++ }) { Text("重新核对正文") }
            val available = !checking && edition.isNotBlank() && script != null
            Row {
                TextButton(enabled = available && session.voice != null && session.paragraph >= 0 && display.ready,
                    onClick = { if (session.busy) session.pause() else { error = ""; player.play() } }) {
                    Text(if (session.busy) "暂停" else if (session.state == SpeechState.Paused) "继续朗读" else "开始朗读")
                }
                TextButton(enabled = session.busy || session.state == SpeechState.Paused || session.deadline != 0L,
                    onClick = player::stop) { Text("停止") }
            }
            Row {
                for ((step, label) in listOf(-1 to "上一段", 1 to "下一段")) {
                    val n = if (session.paragraph >= 0) session.neighbor(step) else null
                    TextButton(enabled = available && n != null, onClick = { if (n != null) session.move(n) }) { Text(label) }
                }
            }
            if (session.state == SpeechState.Ended && nav.jump != null && chapter.index < chapter.total)
                TextButton(enabled = !checking, onClick = { locate(null) }) { Text("打开下一章") }
            player.saved?.let { place -> TextButton(enabled = available, onClick = { locate(place) }) {
                Text("回到停读段落 · ${place.title} 第 ${place.paragraph + 1} 段")
            } }
            HorizontalDivider()
            if (session.retryEngine) TextButton(onClick = { engineAttempt++ }) { Text("重新检测声音") }
            TextButton(enabled = session.voices.isNotEmpty(), onClick = { if (session.busy) session.pause(); voicePicker = true }) {
                Text(session.voice?.label ?: "选择系统声音", maxLines = 2, overflow = TextOverflow.Ellipsis)
            }
            TextButton(enabled = available && display.ready, onClick = {
                if (session.busy) session.pause()
                player.releasePocket()
                showPronunciations = true
            }) { Text("本书发音") }
            if (!pocket) {
                TextButton(enabled = available && session.voice != null && session.paragraph >= 0 && display.ready,
                    onClick = { player.play(pocket = true) }) { Text("耳机与锁屏听读") }
            } else {
                Text("后台听读已开启。通话或耳机断开时暂停，按播放键续听。")
            }
            Text("朗读内容", style = MaterialTheme.typography.titleSmall)
            for (role in SpeechRole.entries.filter { it != SpeechRole.Text }) {
                val enabled = role in roles
                Row(Modifier.fillMaxWidth().toggleable(value = enabled, role = Role.Checkbox) {
                    roles = if (it) roles + role else roles - role
                    session.setRoles(roles)
                    preferences.save(role, it)
                }.heightIn(min = 48.dp).padding(vertical = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(checked = enabled, onCheckedChange = null)
                    Text(role.label, modifier = Modifier.padding(start = 8.dp))
                }
            }
            Text("语速 ${session.rate} 倍")
            Slider(value = session.rate, onValueChange = session::speed, valueRange = 0.5f..2f, steps = 5,
                modifier = Modifier.testTag("speech_rate").semantics { contentDescription = "朗读语速" })
            Text(if (session.deadline == 0L) "睡眠定时" else "剩余 ${remaining / 60} 分 ${remaining % 60} 秒")
            Row { for (minutes in listOf(1, 5, 15, 30)) {
                TextButton(onClick = { session.sleepFor(minutes * 60_000L) }, modifier = Modifier.weight(1f),
                    contentPadding = PaddingValues(0.dp)) { Text("${minutes}分") }
            } }
            if (session.deadline > 0) TextButton(onClick = { session.sleepFor(0) }) { Text("取消定时") }
        }
    }, confirmButton = { TextButton(onClick = ::closePanel) { Text("关闭朗读") } })
}

@Composable
internal fun SpeechWindowFocus(session: NovelSpeechSession, pauseOnLoss: () -> Boolean = { true }) {
    val shouldPause by rememberUpdatedState(pauseOnLoss)
    val window = LocalView.current
    DisposableEffect(window, session) {
        val listener = ViewTreeObserver.OnWindowFocusChangeListener { focused ->
            if (!focused && session.busy && shouldPause()) session.pause("朗读窗口已失焦，朗读已暂停。")
        }
        window.viewTreeObserver.addOnWindowFocusChangeListener(listener)
        onDispose { if (window.viewTreeObserver.isAlive) window.viewTreeObserver.removeOnWindowFocusChangeListener(listener) }
    }
}
