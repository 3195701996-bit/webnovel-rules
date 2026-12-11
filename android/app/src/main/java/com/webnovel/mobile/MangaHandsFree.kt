package com.webnovel.mobile

import android.content.Context
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.pager.PagerState
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.PointerEventType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.delay

private val scrollLabels = mapOf(30 to "慢速", 60 to "标准", 120 to "快速", 240 to "特快")
private val scrollSpeeds = scrollLabels.keys.toList()
private val turnIntervals = listOf(2, 5, 10, 20)

/** Only the two rates are durable. Each chapter and layout gets a new, idle session. */
internal class MangaHandsFree(context: Context) {
    private val prefs = context.getSharedPreferences("manga_hands_free", Context.MODE_PRIVATE)
    var speed by mutableIntStateOf(readChoice("dp_per_second", scrollSpeeds))
        private set
    var seconds by mutableIntStateOf(readChoice("seconds_per_screen", turnIntervals))
        private set
    var running by mutableStateOf(false)
        private set
    var atEnd by mutableStateOf(false)
        private set
    var menu by mutableStateOf(false)

    private fun readChoice(key: String, choices: List<Int>): Int =
        prefs.getInt(key, choices[1]).takeIf { it in choices } ?: choices[1]

    fun choose(paged: Boolean, value: Int) {
        if (paged) {
            require(value in turnIntervals)
            seconds = value
            prefs.edit().putInt("seconds_per_screen", value).apply()
        } else {
            require(value in scrollSpeeds)
            speed = value
            prefs.edit().putInt("dp_per_second", value).apply()
        }
    }

    fun start() {
        menu = false
        atEnd = false
        running = true
    }

    fun stop(end: Boolean = false) {
        running = false
        atEnd = end
    }
}

@Composable
internal fun rememberMangaHandsFree(vararg sessionKeys: Any?): MangaHandsFree {
    val context = LocalContext.current
    val owner = LocalLifecycleOwner.current
    val session = remember(owner, *sessionKeys) { MangaHandsFree(context) }
    DisposableEffect(owner, session) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE) {
                session.stop()
                session.menu = false
            }
        }
        owner.lifecycle.addObserver(observer)
        onDispose {
            session.stop()
            owner.lifecycle.removeObserver(observer)
        }
    }
    return session
}

@Composable
internal fun MangaHandsFreeMenu(
    session: MangaHandsFree, paged: Boolean, enabled: Boolean,
    showDialog: Boolean = true, onOpen: () -> Unit = {}, onStart: () -> Unit,
) {
    TextButton(enabled = enabled, onClick = { onOpen(); session.menu = true }) { Text("免手持") }
    if (showDialog) MangaHandsFreeDialog(session, paged, enabled, onStart)
}

@Composable
internal fun MangaHandsFreeDialog(session: MangaHandsFree, paged: Boolean, enabled: Boolean, onStart: () -> Unit) {
    if (!session.menu) return
    AlertDialog(onDismissRequest = { session.menu = false }, title = { Text("免手持阅读") },
        text = { Column(Modifier.verticalScroll(rememberScrollState())) {
            val selected = if (paged) session.seconds else session.speed
            for (value in if (paged) turnIntervals else scrollSpeeds) {
                val label = if (paged) "每 ${value} 秒翻屏" else scrollLabels.getValue(value)
                TextButton(onClick = { session.choose(paged, value) }) { Text(if (selected == value) "✓ $label" else label) }
            }
            Text("触摸画面或使用翻页按键可停止；离开章节后不会自动重新开始。")
        } },
        confirmButton = { TextButton(enabled = enabled, onClick = onStart) {
            Text(if (paged) "开始自动翻页" else "开始自动滚动")
        } }, dismissButton = { TextButton(onClick = { session.menu = false }) { Text("取消") } })
}

/** Observe before children handle the same event. The center tap, drag, or button still gets it. */
internal fun Modifier.interruptMangaHandsFree(session: MangaHandsFree): Modifier =
    pointerInput(session) {
        awaitPointerEventScope {
            while (true) {
                val event = awaitPointerEvent(PointerEventPass.Initial)
                if (event.type == PointerEventType.Press || event.type == PointerEventType.Scroll) {
                    session.stop()
                }
            }
        }
    }

internal fun mangaScrollDistance(pixelsPerSecond: Float, elapsedNanos: Long): Float =
    pixelsPerSecond * (elapsedNanos.coerceIn(0L, 100_000_000L) / 1_000_000_000f)

internal fun nextMangaAutoScreen(current: Int, screenCount: Int): Int? =
    if (screenCount > 0 && current in 0 until screenCount - 1) current + 1 else null

@Composable
internal fun MangaHandsFreeMotion(
    session: MangaHandsFree, paged: Boolean, list: LazyListState, pager: PagerState,
) {
    MangaHandsFreeMotion(session, list, if (paged) pager else null)
}

@Composable
internal fun MangaHandsFreeMotion(session: MangaHandsFree, list: LazyListState, pager: PagerState? = null) {
    val pixelsPerSecond = with(LocalDensity.current) { session.speed.dp.toPx() }
    LaunchedEffect(session, session.running, list, pager) {
        if (!session.running) return@LaunchedEffect
        try {
            if (pager != null) {
                while (session.running) {
                    val current = pager.currentPage
                    val next = nextMangaAutoScreen(current, pager.pageCount) ?: break
                    delay(session.seconds * 1000L)
                    if (!session.running || pager.isScrollInProgress || pager.currentPage != current) return@LaunchedEffect
                    pager.scrollToPage(next)
                }
            } else {
                var previous = withFrameNanos { it }
                while (session.running && list.canScrollForward) {
                    val frame = withFrameNanos { it }
                    if (!session.running || list.isScrollInProgress) return@LaunchedEffect
                    list.scrollBy(mangaScrollDistance(pixelsPerSecond, frame - previous))
                    previous = frame
                }
            }
            if (session.running) session.stop(end = true)
        } finally {
            // A higher priority scroll mutation can cancel this job before recomposition.
            if (session.running) session.stop()
        }
    }
}
