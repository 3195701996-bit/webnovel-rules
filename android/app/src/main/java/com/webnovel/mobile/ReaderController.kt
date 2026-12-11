package com.webnovel.mobile

import android.app.Activity
import android.content.ContextWrapper
import android.view.InputDevice
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.Window
import androidx.activity.compose.LocalOnBackPressedDispatcherOwner
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.LocalWindowInfo
import kotlinx.coroutines.launch
import kotlin.math.abs
import kotlin.math.max

internal enum class ReaderKeyAction { PREVIOUS_PAGE, NEXT_PAGE, PREVIOUS_CHAPTER, NEXT_CHAPTER, MENU, BACK }

internal fun readerKeyAction(code: Int, paged: Boolean, rtl: Boolean = false, controller: Boolean = false): ReaderKeyAction? =
    when (code) {
        KeyEvent.KEYCODE_PAGE_UP -> ReaderKeyAction.PREVIOUS_PAGE
        KeyEvent.KEYCODE_PAGE_DOWN -> ReaderKeyAction.NEXT_PAGE
        KeyEvent.KEYCODE_BUTTON_L1, KeyEvent.KEYCODE_MOVE_HOME -> ReaderKeyAction.PREVIOUS_CHAPTER
        KeyEvent.KEYCODE_BUTTON_R1, KeyEvent.KEYCODE_MOVE_END -> ReaderKeyAction.NEXT_CHAPTER
        KeyEvent.KEYCODE_BUTTON_B -> ReaderKeyAction.BACK
        KeyEvent.KEYCODE_BACK -> if (controller) ReaderKeyAction.BACK else null
        KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_BUTTON_A -> ReaderKeyAction.MENU
        KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT -> when {
            !controller && !paged -> null
            (code == KeyEvent.KEYCODE_DPAD_LEFT) xor (paged && rtl) -> ReaderKeyAction.PREVIOUS_PAGE
            else -> ReaderKeyAction.NEXT_PAGE
        }
        KeyEvent.KEYCODE_DPAD_UP -> if (controller || !paged) ReaderKeyAction.PREVIOUS_PAGE else null
        KeyEvent.KEYCODE_DPAD_DOWN -> if (controller || !paged) ReaderKeyAction.NEXT_PAGE else null
        else -> null
    }

/** One turn per deflection, even when a controller streams reports or jitters near the threshold. */
private class ReaderStick {
    private val heldDevices = mutableSetOf<Int>()

    fun move(event: MotionEvent, turn: (Int) -> Unit) {
        fun sample(x: Float, y: Float) {
            val distance = max(abs(x), abs(y))
            if (distance <= 0.35f) {
                heldDevices.remove(event.deviceId)
            } else if (distance >= 0.65f && heldDevices.add(event.deviceId)) {
                turn(if (abs(x) >= abs(y)) {
                    if (x < 0) KeyEvent.KEYCODE_DPAD_LEFT else KeyEvent.KEYCODE_DPAD_RIGHT
                } else {
                    if (y < 0) KeyEvent.KEYCODE_DPAD_UP else KeyEvent.KEYCODE_DPAD_DOWN
                })
            }
        }
        // Android may batch neutral and a new deflection in the same delivery.
        for (i in 0..event.historySize) {
            fun axis(id: Int) = if (i == event.historySize) event.getAxisValue(id)
                else event.getHistoricalAxisValue(id, i)
            val hatX = axis(MotionEvent.AXIS_HAT_X)
            val hatY = axis(MotionEvent.AXIS_HAT_Y)
            if (hatX != 0f || hatY != 0f) sample(hatX, hatY)
            else sample(axis(MotionEvent.AXIS_X), axis(MotionEvent.AXIS_Y))
        }
    }
}

@Composable
internal fun Modifier.readerInitialFocus(active: Boolean = true): Modifier {
    val requester = remember { FocusRequester() }
    var positioned by remember { mutableStateOf(false) }
    val windowFocused = LocalWindowInfo.current.isWindowFocused
    // A new canvas or toolbar may be composed while its predecessor's modal is
    // closing. Request only after the target has joined the layout/focus tree.
    LaunchedEffect(requester, active, positioned, windowFocused) {
        if (active && positioned && windowFocused) requester.requestFocus()
    }
    return focusRequester(requester).onGloballyPositioned { positioned = it.isAttached }
}

/** Keep the activity's toolbar and the covered reading surface outside the overlay's focus traversal. */
@OptIn(ExperimentalComposeUiApi::class)
internal fun Modifier.readerPanelFocus(): Modifier =
    focusProperties { exit = { FocusRequester.Cancel } }.focusGroup()

@Composable
internal fun Modifier.readerController(
    enabled: Boolean, paged: Boolean = false, rtl: Boolean = false, requestFocus: Boolean = true,
    shortcuts: MangaTurnSettings? = null, onPage: (Int) -> Unit, onChapter: ((Int) -> Unit)? = null,
    onMenu: (() -> Unit)? = null, onBack: (() -> Unit)? = null,
): Modifier {
    if (!enabled) return this
    val view = LocalView.current
    val window = remember(view) {
        generateSequence(view.context) { (it as? ContextWrapper)?.baseContext }
            .filterIsInstance<Activity>().firstOrNull()?.window
    }
    val dispatcher = LocalOnBackPressedDispatcherOwner.current?.onBackPressedDispatcher
    var focused by remember { mutableStateOf(false) }
    val turn by rememberUpdatedState<(Int) -> Unit> { code ->
        val action = readerKeyAction(code, paged, rtl, controller = true)
        onPage(if (action == ReaderKeyAction.PREVIOUS_PAGE) -1 else 1)
    }
    // Compose exposes key events on focus targets, but joystick MOVE arrives at the Android window.
    // Delegate the entire event unchanged while a child button, toolbar, dialog or another window owns focus.
    DisposableEffect(window, focused) {
        val previous = window?.callback
        if (window == null || previous == null || !focused) return@DisposableEffect onDispose {}
        val stick = ReaderStick()
        val callback = object : Window.Callback by previous {
            override fun dispatchGenericMotionEvent(event: MotionEvent): Boolean {
                if (focused && view.hasWindowFocus() && event.isFromSource(InputDevice.SOURCE_JOYSTICK) &&
                    event.actionMasked == MotionEvent.ACTION_MOVE) {
                    stick.move(event, turn)
                    return true
                }
                return previous.dispatchGenericMotionEvent(event)
            }
        }
        window.callback = callback
        onDispose { if (window.callback === callback) window.callback = previous }
    }
    // A release can arrive after a dialog closed or focus moved. Only activate a press begun here.
    var pressedHere by remember { mutableStateOf<Pair<Int, Long>?>(null) }
    return readerInitialFocus(requestFocus).onFocusChanged {
        focused = it.isFocused
        if (!focused) pressedHere = null
    }.onPreviewKeyEvent {
        if (!focused) return@onPreviewKeyEvent false
        val key = it.nativeKeyEvent
        val code = key.keyCode
        val controller = key.isFromSource(InputDevice.SOURCE_GAMEPAD) || key.isFromSource(InputDevice.SOURCE_DPAD) ||
            key.isFromSource(InputDevice.SOURCE_JOYSTICK)
        if (shortcuts != null && (!view.hasWindowFocus() || !key.hasNoModifiers())) return@onPreviewKeyEvent false
        val action = if (shortcuts != null) shortcuts.keyAction(code, paged, rtl, controller)
            else readerKeyAction(code, paged, rtl, controller)
        // An unbound navigation key must end here. Android may otherwise synthesize
        // another action (e.g. gamepad X activating the focused canvas after reset).
        if (action == null) return@onPreviewKeyEvent shortcuts != null && mangaTurnNavigationKey(code)
        if (action == ReaderKeyAction.MENU && onMenu == null) return@onPreviewKeyEvent false
        val onRelease = action == ReaderKeyAction.MENU || action == ReaderKeyAction.BACK
        val initialDown = key.action == KeyEvent.ACTION_DOWN && key.repeatCount == 0
        val activate = if (onRelease) {
            val press = code to key.downTime
            if (initialDown) pressedHere = press
            val releasedHere = key.action == KeyEvent.ACTION_UP && pressedHere == press
            if (releasedHere) pressedHere = null
            releasedHere
        } else initialDown
        if (activate && !key.isCanceled) {
            when (action) {
                ReaderKeyAction.NEXT_PAGE -> onPage(1)
                ReaderKeyAction.PREVIOUS_PAGE -> onPage(-1)
                ReaderKeyAction.NEXT_CHAPTER -> onChapter?.invoke(1)
                ReaderKeyAction.PREVIOUS_CHAPTER -> onChapter?.invoke(-1)
                ReaderKeyAction.MENU -> onMenu?.invoke()
                ReaderKeyAction.BACK -> if (onBack != null) onBack() else dispatcher?.onBackPressed()
            }
        }
        true
    }.focusable()
}

@Composable
internal fun Modifier.scrollingReaderController(
    state: LazyListState, enabled: Boolean, onChapter: ((Int) -> Unit)? = null,
    onMenu: (() -> Unit)? = null, onBack: (() -> Unit)? = null,
    onTurn: () -> Unit = {}, shortcuts: MangaTurnSettings? = null, requestFocus: Boolean = true,
): Modifier {
    val scope = rememberCoroutineScope()
    return readerController(enabled, requestFocus = requestFocus, shortcuts = shortcuts, onPage = { direction ->
        onTurn()
        scope.launch { state.scrollReaderPage(direction) }
    }, onChapter = onChapter, onMenu = onMenu, onBack = onBack)
}

internal suspend fun LazyListState.scrollReaderPage(direction: Int) {
    // A paragraph or a tall technical plate may occupy several screens.
    scrollBy(layoutInfo.viewportSize.height * 0.85f * direction)
}
