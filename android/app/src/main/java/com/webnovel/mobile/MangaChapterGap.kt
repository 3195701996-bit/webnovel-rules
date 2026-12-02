package com.webnovel.mobile

import androidx.compose.foundation.layout.Column
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import java.text.Normalizer
import java.util.Locale

private val extraEpisode = Regex("番外|特別|特别|附录|附錄|外传|外傳|序章|后记|後記|extra|special|omake", RegexOption.IGNORE_CASE)
private val volumePrefix = Regex("""^(第\s*[0-9一二三四五六七八九十百零〇]+\s*[卷巻]|vol(?:ume)?\.?\s*\d+)\s*[:·/-]?\s*""", RegexOption.IGNORE_CASE)
private val episodeNumber = Regex("""(?:第\s*(\d{1,8})\s*[话話章回集]|(?:ch(?:apter)?\.?|episode)\s*(\d{1,8})|(\d{1,8}))(?:\s*[:：]\s*.+|\s+[^\d\s.–—~/-].*)?""", RegexOption.IGNORE_CASE)
private val spaces = Regex("""\s+""")
private data class Episode(val group: String, val volume: String, val number: Int)

private fun MangaChapter.episode(): Episode? {
    if (id.isBlank()) return null
    val title = Normalizer.normalize(name, Normalizer.Form.NFKC).trim()
    val groupName = Normalizer.normalize(group, Normalizer.Form.NFKC).trim()
    if (extraEpisode.containsMatchIn(title) || extraEpisode.containsMatchIn(groupName)) return null
    val prefix = volumePrefix.find(title)
    val match = episodeNumber.matchEntire(title.removePrefix(prefix?.value.orEmpty())) ?: return null
    val volume = prefix?.groupValues?.get(1).orEmpty().lowercase(Locale.ROOT).replace(spaces, "")
    return Episode(groupName, volume, match.groupValues.drop(1).first(String::isNotEmpty).toInt())
}

internal fun mangaChapterGap(rows: List<MangaChapter>, from: Int, to: Int): String? {
    if (from !in rows.indices || to !in rows.indices || from >= to) return null
    var previous = rows[from].episode()
    for (index in from + 1..to) {
        val next = rows[index].episode()
        if (previous != null && next != null && previous.group == next.group && previous.volume == next.volume) {
            val first = previous.number + 1
            val last = next.number - 1
            if (first <= last) return if (first == last) first.toString() else "$first–$last"
        }
        previous = next
    }
    return null
}

internal data class MangaGapPrompt(val range: String, val destination: String, val proceed: () -> Unit)

@Composable
internal fun MangaGapDialog(prompt: MangaGapPrompt, local: Boolean, incomplete: Boolean,
                           dismiss: () -> Unit, catalog: () -> Unit, catalogLabel: String = "查看完整目录") {
    val reason = when {
        local -> "本地目录只列出可读章节。"
        incomplete -> "来源目录可能不完整。"
        else -> "当前目录的话号不连续。"
    }
    AlertDialog(onDismissRequest = dismiss, title = { Text("跨话前确认") },
        text = { Column {
            Text("${reason}可能缺少第 ${prompt.range} 话。要继续至「${prompt.destination}」吗？")
            TextButton(onClick = { dismiss(); catalog() }) { Text(catalogLabel) }
        } },
        confirmButton = { TextButton(onClick = { dismiss(); prompt.proceed() }) { Text("继续阅读") } },
        dismissButton = { TextButton(onClick = dismiss) { Text("取消") } })
}
