package com.webnovel.mobile

import android.content.Context
import android.os.Looper
import android.view.Display
import android.view.View
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.input.KeyboardType
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import java.lang.reflect.Modifier as JavaModifier

internal fun interface EinkPanel {
    fun fullRefresh(root: View)
}

// MobiScribe eNote SDK 2.0 publishes these public members of the device's View.
// Resolve them on the platform class, never on an app subclass or from a bundled vendor JAR.
internal fun mobiscribePanel(view: Class<out View> = View::class.java): EinkPanel? = try {
    fun flag(name: String): Int {
        val field = view.getField(name)
        require(field.type == Int::class.javaPrimitiveType && JavaModifier.isStatic(field.modifiers))
        return field.getInt(null)
    }
    val full = flag("EINK_UPDATE_MODE_FULL")
    val gc16 = flag("EINK_WAVEFORM_MODE_GC16")
    val invalidate = view.getMethod("invalidate", Int::class.javaPrimitiveType)
    if (full == 0 || gc16 == 0 || invalidate.returnType != Void.TYPE || JavaModifier.isStatic(invalidate.modifiers)) null
    else EinkPanel { root -> invalidate.invoke(root, full or gc16) }
} catch (_: ReflectiveOperationException) { null }
catch (_: SecurityException) { null }
catch (_: IllegalArgumentException) { null }
catch (_: LinkageError) { null }

internal val LocalEinkPanel = staticCompositionLocalOf { mobiscribePanel() }

private const val OFF = 0
private const val CHAPTER = -1
private val intervals = 1..99

internal class MangaEinkRefresh(context: Context, private val panel: EinkPanel?) {
    private val prefs = context.getSharedPreferences("manga_eink_refresh", Context.MODE_PRIVATE)
    var policy by mutableIntStateOf(prefs.getInt("interval", OFF).takeIf { it == CHAPTER || it in intervals } ?: OFF)
        private set
    var rejected by mutableStateOf(false)
        private set
    val supported get() = panel != null && !rejected
    private var lastChapter: String? = null
    private var lastPage = 0
    private var turns = 0

    fun select(value: Int) {
        require(value == OFF || value == CHAPTER || value in intervals)
        if (!supported || value == policy) return
        policy = value
        // Keep the last confirmed page when closing settings and turning immediately.
        turns = 0
        prefs.edit().putInt("interval", value).apply()
    }

    fun displayed(view: View, chapter: String, page: Int) {
        if (!supported || page < 1 || chapter.isBlank()) return
        val root = view.rootView
        if (Looper.myLooper() != Looper.getMainLooper() || !root.isAttachedToWindow || !root.isShown ||
            !root.hasWindowFocus() || root.display?.displayId != Display.DEFAULT_DISPLAY) return
        val previous = lastChapter
        if (previous == chapter && lastPage == page) return
        lastChapter = chapter
        lastPage = page
        if (previous == null || policy == OFF) return // Opening or restoring a book establishes the starting page.
        val due = if (policy == CHAPTER) previous != chapter else ++turns >= policy
        if (!due) return
        turns = 0
        try {
            panel?.fullRefresh(root)
        } catch (_: ReflectiveOperationException) { rejected = true }
        catch (_: RuntimeException) { rejected = true }
        catch (_: LinkageError) { rejected = true }
    }
}

@Composable
internal fun EinkPageDisplayed(refresh: MangaEinkRefresh, chapter: String, page: Int?) {
    if (page == null || !refresh.supported) return
    val view = LocalView.current
    val focused = LocalWindowInfo.current.isWindowFocused
    val state by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    if (focused && state == Lifecycle.State.RESUMED) LaunchedEffect(refresh, refresh.policy, chapter, page) {
        withFrameNanos { }
        refresh.displayed(view, chapter, page)
    }
}

@Composable
internal fun EinkRefreshSettings(refresh: MangaEinkRefresh) {
    val builtIn = LocalView.current.display?.displayId == Display.DEFAULT_DISPLAY
    Text("墨水屏整屏刷新", style = MaterialTheme.typography.titleSmall)
    if (!refresh.supported || !builtIn) {
        Text(if (refresh.rejected) "固件拒绝了整屏刷新，本次阅读已停止调用。" else
            "当前屏幕未提供兼容的 GC16 整屏刷新接口。", style = MaterialTheme.typography.bodySmall)
        return
    }
    val value = refresh.policy
    var editing by remember { mutableStateOf(false) }
    val label = when (value) { OFF -> "关闭"; CHAPTER -> "每次换章"; else -> "每翻 $value 页" }
    TextButton(onClick = { editing = !editing }, modifier = Modifier.testTag("eink_refresh_options")) {
        Text("整屏刷新频率 · $label")
    }
    if (!editing) return
    var number by remember { mutableStateOf(if (value in intervals) value.toString() else "3") }
    Column {
        TextButton(onClick = { refresh.select(OFF); editing = false }) { Text("关闭整屏刷新") }
        TextButton(onClick = { refresh.select(CHAPTER); editing = false }) { Text("每次换章刷新") }
        OutlinedTextField(value = number, onValueChange = { number = it }, singleLine = true,
            label = { Text("翻页间隔（1–99 页）") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
        val interval = number.toIntOrNull()
        TextButton(enabled = interval != null && interval in intervals, onClick = {
            interval?.let(refresh::select)
            editing = false
        }) { Text("应用翻页间隔") }
    }
}
