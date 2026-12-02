package com.webnovel.mobile

import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.onLongClick
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextLayoutResult
import java.io.Serializable

/** A bounded window of the displayed paragraph. All selection offsets here are UTF-16. */
internal data class DictionarySelection(val text: String, val start: Int, val end: Int,
    val windowStart: Int = 0, val source: VocabularySource? = null,
) : Serializable {
    val word get() = text.substring(start,end)
    companion object {
        fun at(layout: TextLayoutResult, glyph: Int): DictionarySelection? {
            val text = layout.layoutInput.text.text
            if (text.isBlank()) return null
            val hit = glyph.coerceIn(0,text.lastIndex)
            val range = layout.getWordBoundary(hit)
            val start = range.min
            val end = range.max.coerceAtLeast(text.offsetByCodePoints(start,if (start == text.length) 0 else 1))
            val left = text.offsetByCodePoints(start,-minOf(192,text.codePointCount(0,start)))
            val boundedEnd = text.offsetByCodePoints(start,minOf(255,text.codePointCount(start,end)))
            val right = text.offsetByCodePoints(boundedEnd,minOf(192,text.codePointCount(boundedEnd,text.length)))
            return DictionarySelection(text.substring(left,right),start-left,boundedEnd-left,left)
        }
    }
}

internal fun Modifier.dictionarySelection(
    text: String, layout: () -> TextLayoutResult?, lookup: (DictionarySelection) -> Unit,
    reference: ((Int, DictionarySelection) -> Unit)? = null,
    reportPosition: (() -> Boolean)? = null,
): Modifier {
    fun choose(at: Int, direct: Boolean): Boolean {
        val measured = layout()?.takeIf { it.layoutInput.text.text == text } ?: return false
        val word = DictionarySelection.at(measured,at) ?: return false
        if (reference == null || direct) lookup(word) else reference(at,word)
        return true
    }
    return pointerInput(text,reference != null) {
        detectTapGestures(onLongPress = { point ->
            val measured = layout() ?: return@detectTapGestures
            if (text.isEmpty() || measured.layoutInput.text.text != text) return@detectTapGestures
            val edge = measured.getOffsetForPosition(point)
            val previous = if (edge == 0) 0 else text.offsetByCodePoints(edge,-1)
            val hit = if (edge > 0 && measured.getBoundingBox(previous).contains(point)) previous else edge
            choose(hit,false)
        })
    }.semantics {
        onLongClick(label = if (reference == null) "选择文字查词" else "引用、划线或查词") { choose(0,false) }
        customActions = buildList {
            add(CustomAccessibilityAction("选择文字查词") { choose(0,true) })
            if (reportPosition != null) add(CustomAccessibilityAction("播报当前位置", reportPosition))
        }
    }
}
