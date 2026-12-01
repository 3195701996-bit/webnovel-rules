package com.webnovel.mobile

import android.content.Context
import android.graphics.drawable.Drawable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp

private val stripTags = setOf("条漫", "條漫", "长条漫", "長條漫", "webtoon", "long strip")

internal class MangaStripPreferences(ctx: Context, source: String, comicId: String) {
    private val store = ctx.getSharedPreferences("reader_prefs", Context.MODE_PRIVATE)
    private val bookKey = "strip_paged:${OfflineStore.canonicalMangaSource(source)}:$comicId"
    private val geometryKey = "strip_geometry:${OfflineStore.canonicalMangaSource(source)}:$comicId"
    var confirmedChapter = store.getString(geometryKey, null)
        private set

    fun rememberGeometry(chapter: String) {
        if (chapter == confirmedChapter) return
        confirmedChapter = chapter
        store.edit().putString(geometryKey, chapter).apply()
    }

    var automatic by mutableStateOf(store.getBoolean("manga_strip_auto", false))
        private set
    var fixedPaged by mutableStateOf(if (store.contains(bookKey)) store.getBoolean(bookKey, false) else null)
        private set

    fun useAutomatic(value: Boolean) {
        automatic = value
        store.edit().putBoolean("manga_strip_auto", value).apply()
    }

    fun fixLayout(paged: Boolean?) {
        fixedPaged = paged
        val edit = store.edit()
        if (paged == null) edit.remove(bookKey) else edit.putBoolean(bookKey, paged)
        edit.apply()
    }
}

@Composable
internal fun MangaStripSettings(prefs: MangaStripPreferences, onBookChoice: () -> Unit, close: () -> Unit) {
    AlertDialog(onDismissRequest = close, title = { Text("条漫识别") }, text = {
        Column {
            Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).toggleable(value = prefs.automatic, role = Role.Checkbox,
                onValueChange = prefs::useAutomatic), verticalAlignment = Alignment.CenterVertically) {
                Checkbox(checked = prefs.automatic, onCheckedChange = null)
                Text("识别条漫后自动连续阅读", Modifier.padding(8.dp))
            }
            Text(if (prefs.automatic) "手动切换排版时，会记住本书的选择。" else "识别后提示，可选择仅本次连续阅读。",
                style = MaterialTheme.typography.bodySmall)
            val label = when (prefs.fixedPaged) {
                true -> "本书已固定翻页 · 恢复跟随"
                false -> "本书已固定连续 · 恢复跟随"
                null -> "固定本书当前排版"
            }
            TextButton(onClick = onBookChoice) { Text(label) }
        }
    }, confirmButton = { TextButton(onClick = close) { Text("完成") } })
}

internal class MangaStripEvidence(tags: List<String>) {
    val tagged = tags.any { it.trim().lowercase() in stripTags }
    private val sampled = mutableSetOf<Int>()
    private var tall = 0
    var geometryConfirmed by mutableStateOf(false)
        private set
    val reason get() = when {
        tagged -> "本书标为条漫"
        geometryConfirmed -> "多页正文为长图"
        else -> ""
    }

    private val displayed = mutableStateMapOf<Int, Boolean>()
    fun isDisplayed(original: Int) = original in displayed
    fun isTallBody(original: Int) = displayed[original] == true

    @Composable
    fun TrackPage(original: Int, drawable: Drawable) {
        DisposableEffect(original, drawable) {
            val width = drawable.intrinsicWidth
            val height = drawable.intrinsicHeight
            val tallBody = original > 1 && width > 0 && height >= 3L * width
            if (original > 1 && width > 0 && height > 0 && sampled.add(original)) {
                if (tallBody) tall++
                geometryConfirmed = tall >= 3 && tall * 4 >= sampled.size * 3
            }
            if (width > 0 && height > 0) displayed[original] = tallBody
            onDispose { displayed.remove(original) }
        }
    }

}

@Composable
internal fun MangaStripHint(reason: String, modifier: Modifier, choose: (Boolean) -> Unit) {
    Surface(modifier = modifier, shape = MaterialTheme.shapes.small) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(reason, Modifier.weight(1f, fill = false).padding(start = 8.dp),
                style = MaterialTheme.typography.labelMedium)
            TextButton(onClick = { choose(true) }) { Text("本次连续阅读") }
            TextButton(onClick = { choose(false) }) { Text("保持翻页") }
        }
    }
}
