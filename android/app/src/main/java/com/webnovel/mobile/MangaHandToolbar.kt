package com.webnovel.mobile

import android.content.Context
import kotlin.math.roundToInt
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.Settings
import androidx.compose.runtime.*
import androidx.compose.ui.AbsoluteAlignment
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.input.key.onPreviewKeyEvent
import android.view.KeyEvent

internal enum class MangaToolbarHand(val key: String, val label: String) {
    Default("default", "默认"), Left("left", "左手"), Right("right", "右手")
}

internal class MangaHandPreferences(context: Context) {
    private val store = context.getSharedPreferences("manga_hand_toolbar", Context.MODE_PRIVATE)
    var hand by mutableStateOf(MangaToolbarHand.entries.firstOrNull { it.key == store.getString("hand", null) }
        ?: MangaToolbarHand.Default)
        private set
    var compact by mutableStateOf(store.getBoolean("compact", false))
        private set

    fun choose(value: MangaToolbarHand) {
        hand = value
        store.edit().putString("hand", value.key).apply()
    }

    fun resize(compact: Boolean) {
        this.compact = compact
        store.edit().putBoolean("compact", compact).apply()
    }
}

@Composable
internal fun rememberMangaHandPreferences(): MangaHandPreferences {
    val context = LocalContext.current.applicationContext
    return remember(context) { MangaHandPreferences(context) }
}

@Composable
private fun LayoutOption(label: String, selected: Boolean, choose: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().heightIn(min = 48.dp)
            .selectable(selected, role = Role.RadioButton, onClick = choose),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        RadioButton(selected, onClick = null)
        Text(label, Modifier.padding(start = 12.dp))
    }
}

@Composable
internal fun MangaToolbarDialog(prefs: MangaHandPreferences, dismiss: () -> Unit, onTurnSettings: () -> Unit,
                               layoutActions: @Composable () -> Unit = {}, tools: @Composable () -> Unit = {}) {
    AlertDialog(onDismissRequest = dismiss, modifier = Modifier.testTag("manga_reader_tools_panel"),
        title = { Text("阅读工具") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState())) {
                ReaderPagesEntry(dismiss)
                TextButton(onClick = onTurnSettings) { Text("翻页与快捷键") }
                tools()
                layoutActions()
                HorizontalDivider(Modifier.padding(vertical = 8.dp))
                Text("操作栏布局", style = MaterialTheme.typography.titleSmall)
                Column(Modifier.selectableGroup()) {
                    MangaToolbarHand.entries.forEach {
                        LayoutOption(it.label, prefs.hand == it) { prefs.choose(it) }
                    }
                }
                if (prefs.hand != MangaToolbarHand.Default) {
                    Text("操作栏大小", style = MaterialTheme.typography.titleSmall)
                    Column(Modifier.selectableGroup()) {
                        LayoutOption("紧凑", prefs.compact) { prefs.resize(true) }
                        LayoutOption("展开", !prefs.compact) { prefs.resize(false) }
                    }
                }
            }
        },
        confirmButton = { TextButton(onClick = dismiss) { Text("完成") } })
}

/** The canvas keeps only chapter navigation, progress and one tools entry. */
@Composable
internal fun MangaDefaultToolbar(requestToolsFocus: Boolean = false, openTools: () -> Unit,
                                 chapters: @Composable () -> Unit, slider: @Composable () -> Unit,
                                 positionText: String = "", openTimeline: () -> Unit = {}) {
    val shortWindow = LocalConfiguration.current.screenHeightDp < 480
    Surface(color = WnColors.surface) {
        Column(Modifier.fillMaxWidth().windowInsetsPadding(
            WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Bottom))
            .padding(horizontal = WnSpace.sm, vertical = WnSpace.xs).testTag("manga_primary_toolbar")) {
            HorizontalDivider(color = WnColors.line)
            if (!shortWindow) chapters()
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                if (shortWindow) TextButton(onClick = openTimeline, modifier = Modifier.testTag("reader_progress_label")) {
                    Text(positionText, style = MaterialTheme.typography.labelMedium)
                }
                Box(Modifier.weight(1f)) { slider() }
                TextButton(onClick = openTools, modifier = Modifier.heightIn(min = 48.dp)
                    .testTag("manga_reader_tools").readerInitialFocus(requestToolsFocus)) { Text("更多") }
            }
        }
    }
}

/** Physical left/right edges are independent of UI language and the book's page order. */
@Composable
internal fun MangaHandToolbar(prefs: MangaHandPreferences, page: Int, count: Int,
                              requestTocFocus: Boolean, openToc: () -> Unit,
                              seek: (Int) -> Unit, openTools: () -> Unit,
                              openTimeline: () -> Unit, requestToolsFocus: Boolean = false, slider: @Composable () -> Unit) {
    val icons = LocalConfiguration.current.screenHeightDp < 480 || LocalDensity.current.fontScale >= 1.5f
    Box(Modifier.fillMaxWidth().windowInsetsPadding(
        WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal + WindowInsetsSides.Bottom)),
        contentAlignment = if (prefs.hand == MangaToolbarHand.Left) AbsoluteAlignment.BottomLeft else AbsoluteAlignment.BottomRight) {
        Surface(Modifier.width(if (prefs.compact) 224.dp else 304.dp).testTag("manga_hand_toolbar"),
            shape = MaterialTheme.shapes.medium, tonalElevation = 4.dp) {
            Column(Modifier.padding(horizontal = if (prefs.compact) 4.dp else 8.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (count > 0) Box(Modifier.clickable(onClickLabel = "阅读时间线", onClick = openTimeline)
                        .widthIn(max = if (prefs.compact) 96.dp else 120.dp)
                        .heightIn(min = 48.dp).padding(horizontal = 4.dp).testTag("reader_progress_label"),
                        contentAlignment = Alignment.Center) {
                        Text("$page/${count}页", style = MaterialTheme.typography.labelMedium,
                            maxLines = 1, overflow = TextOverflow.Ellipsis,
                            color = MaterialTheme.colorScheme.primary,
                            textDecoration = androidx.compose.ui.text.style.TextDecoration.Underline)
                    }
                    Box(Modifier.weight(1f)) { slider() }
                }
                Row(Modifier.fillMaxWidth()) {
                    DockButton("目录", openToc, Modifier.readerInitialFocus(requestTocFocus), icons = icons)
                    DockButton("上一页", { seek(page - 1) }, enabled = page > 1 && page <= count, icons = icons)
                    DockButton("下一页", { seek(page + 1) }, enabled = page in 1 until count, icons = icons)
                    DockButton("工具", openTools, Modifier.readerInitialFocus(requestToolsFocus), icons = icons)
                }
            }
        }
    }
}

@Composable
private fun RowScope.DockButton(label: String, click: () -> Unit, modifier: Modifier = Modifier,
                                enabled: Boolean = true, icons: Boolean = false) {
    TextButton(onClick = click, modifier = modifier.weight(1f).heightIn(min = 48.dp),
        enabled = enabled, contentPadding = PaddingValues(0.dp)) {
        if (!icons) Text(label) else Icon(when (label) {
            "目录" -> Icons.AutoMirrored.Filled.List
            "上一页" -> Icons.AutoMirrored.Filled.KeyboardArrowLeft
            "下一页" -> Icons.AutoMirrored.Filled.KeyboardArrowRight
            else -> Icons.Filled.Settings
        }, contentDescription = label)
    }
}

@Composable
internal fun MangaToolbarSlider(page: Int, count: Int, seek: (Int) -> Unit, finished: () -> Unit = {}) {
    if (count <= 1) return
    Slider(value = (page - 1).coerceIn(0, count - 1).toFloat(),
        onValueChange = { seek(it.roundToInt().coerceIn(0, count - 1) + 1) },
        onValueChangeFinished = finished,
        valueRange = 0f..(count - 1).toFloat(), steps = count - 2,
        modifier = Modifier.fillMaxWidth().testTag("reader_progress_slider").semantics {
            contentDescription = "页码"
            stateDescription = "第 $page 页，共 $count 页"
        }.onPreviewKeyEvent { event ->
            val key = event.nativeKeyEvent
            val direction = when (key.keyCode) {
                KeyEvent.KEYCODE_DPAD_LEFT -> -1
                KeyEvent.KEYCODE_DPAD_RIGHT -> 1
                else -> return@onPreviewKeyEvent false
            }
            if (!key.hasNoModifiers()) return@onPreviewKeyEvent false
            if (key.action == KeyEvent.ACTION_DOWN) {
                seek((page + direction).coerceIn(1, count))
                finished()
            }
            true
        })
}
