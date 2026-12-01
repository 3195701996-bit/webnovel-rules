package com.webnovel.mobile

import android.content.Context
import android.content.SharedPreferences
import android.view.KeyEvent
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext

internal enum class MangaTapMode(val label: String) { Default("默认"), Custom("自定义热区"), Swipe("仅滑动") }
internal enum class MangaEdge(val label: String) { Direction("跟随页序"), Previous("上一页"), Next("下一页"), None("无动作") }

internal enum class MangaShortcut(val label: String, val action: ReaderKeyAction, val defaultCode: Int = 0) {
    Previous("上一页", ReaderKeyAction.PREVIOUS_PAGE, KeyEvent.KEYCODE_PAGE_UP),
    Next("下一页", ReaderKeyAction.NEXT_PAGE, KeyEvent.KEYCODE_PAGE_DOWN),
    PreviousChapter("上一话", ReaderKeyAction.PREVIOUS_CHAPTER, KeyEvent.KEYCODE_MOVE_HOME),
    NextChapter("下一话", ReaderKeyAction.NEXT_CHAPTER, KeyEvent.KEYCODE_MOVE_END),
    Menu("显示阅读工具", ReaderKeyAction.MENU),
}

internal data class MangaTurnSettings(
    val mode: MangaTapMode = MangaTapMode.Default,
    val left: MangaEdge = MangaEdge.Direction,
    val right: MangaEdge = MangaEdge.Direction,
    val widthPercent: Int = 30,
    val shortcuts: Map<MangaShortcut, Int> = emptyMap(),
) {
    fun key(slot: MangaShortcut) = shortcuts[slot] ?: slot.defaultCode

    fun keyAction(code: Int, paged: Boolean, rtl: Boolean, controller: Boolean): ReaderKeyAction? {
        if (code == 0) return null
        MangaShortcut.entries.firstOrNull { key(it) == code }?.let { return it.action }
        if (MangaShortcut.entries.any { it.defaultCode == code }) return null
        return readerKeyAction(code, paged, rtl, controller)
    }

    fun tap(x: Float, y: Float, w: Float, h: Float, density: Float, paged: Boolean, rtl: Boolean): ReaderKeyAction? {
        if (isReaderControlHotZone(x, y, w, h, density)) return ReaderKeyAction.MENU
        if (mode == MangaTapMode.Swipe || (!paged && mode == MangaTapMode.Default)) return null
        if (w <= 0 || h <= 0 || x !in 0f..w || y !in 0f..h) return null
        val band = if (mode == MangaTapMode.Default) w / 3f else w * widthPercent / 100f
        val isLeft = when {
            x < band -> true
            x > w - band -> false
            else -> return null
        }
        val edge = if (mode == MangaTapMode.Default) MangaEdge.Direction else if (isLeft) left else right
        return when (edge) {
            MangaEdge.None -> null
            MangaEdge.Previous -> ReaderKeyAction.PREVIOUS_PAGE
            MangaEdge.Next -> ReaderKeyAction.NEXT_PAGE
            MangaEdge.Direction -> if (isLeft xor (paged && rtl)) ReaderKeyAction.PREVIOUS_PAGE else ReaderKeyAction.NEXT_PAGE
        }
    }
}

internal fun mangaTurnNavigationKey(code: Int): Boolean = when (code) {
    KeyEvent.KEYCODE_PAGE_UP, KeyEvent.KEYCODE_PAGE_DOWN, KeyEvent.KEYCODE_MOVE_HOME,
    KeyEvent.KEYCODE_MOVE_END, KeyEvent.KEYCODE_BUTTON_X, KeyEvent.KEYCODE_BUTTON_Y,
    KeyEvent.KEYCODE_BUTTON_L2, KeyEvent.KEYCODE_BUTTON_R2 -> true
    else -> false
}

internal fun mangaBindableKey(code: Int): Boolean = mangaTurnNavigationKey(code) ||
    code in KeyEvent.KEYCODE_A..KeyEvent.KEYCODE_Z || code in KeyEvent.KEYCODE_0..KeyEvent.KEYCODE_9 ||
    code in KeyEvent.KEYCODE_F1..KeyEvent.KEYCODE_F12

internal fun mangaKeyLabel(code: Int) = when (code) {
    0 -> "未绑定"
    KeyEvent.KEYCODE_MOVE_HOME -> "Home"
    KeyEvent.KEYCODE_MOVE_END -> "End"
    KeyEvent.KEYCODE_PAGE_UP -> "Page Up"
    KeyEvent.KEYCODE_PAGE_DOWN -> "Page Down"
    else -> KeyEvent.keyCodeToString(code).removePrefix("KEYCODE_").replace("BUTTON_", "手柄 ")
}

internal class MangaTurnPreferences(context: Context) {
    private val store = context.getSharedPreferences("manga_turn_controls", Context.MODE_PRIVATE)
    private inline fun <reified T : Enum<T>> choice(key: String, fallback: T) =
        enumValues<T>().firstOrNull { it.name == store.getString(key, null) } ?: fallback

    private fun read() = MangaTurnSettings(choice("mode", MangaTapMode.Default), choice("left", MangaEdge.Direction),
        choice("right", MangaEdge.Direction), store.getInt("width", 30).coerceIn(10, 40),
        MangaShortcut.entries.associateWith { store.getInt(it.name, it.defaultCode) })
    var settings by mutableStateOf(read())
        private set
    private val listener = SharedPreferences.OnSharedPreferenceChangeListener { _, _ -> settings = read() }
    fun listen() { store.registerOnSharedPreferenceChangeListener(listener); settings = read() }
    fun stop() = store.unregisterOnSharedPreferenceChangeListener(listener)
    fun mode(value: MangaTapMode) = store.edit().putString("mode", value.name).apply()
    fun edge(left: Boolean, value: MangaEdge) = store.edit().putString(if (left) "left" else "right", value.name).apply()
    fun width(value: Int) = store.edit().putInt("width", value.coerceIn(10, 40)).apply()
    fun reset() {
        store.edit().apply {
            listOf("mode", "left", "right", "width").forEach(::remove)
            MangaShortcut.entries.forEach { remove(it.name) }
        }.apply()
    }

    fun bind(slot: MangaShortcut, code: Int): String? {
        if (code != 0) {
            if (!mangaBindableKey(code)) return "此键保留给系统或导航，请换一个键。"
            val current = read()
            val owner = MangaShortcut.entries.firstOrNull { it != slot && current.key(it) == code }
            if (owner != null) return "${mangaKeyLabel(code)} 已用于「${owner.label}」，请先解绑或换键。"
        }
        store.edit().putInt(slot.name, code).apply()
        return null
    }
}

@Composable
internal fun rememberMangaTurnPreferences(): MangaTurnPreferences {
    val context = LocalContext.current.applicationContext
    val preferences = remember(context) { MangaTurnPreferences(context) }
    DisposableEffect(preferences) { preferences.listen(); onDispose { preferences.stop() } }
    return preferences
}
