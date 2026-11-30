package com.webnovel.mobile

import android.content.Context
import java.io.BufferedReader
import java.io.IOException
import java.util.zip.ZipInputStream
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

internal enum class NovelHanMode(val key: String, val label: String) {
    Original("original", "原文"), Simplified("t2s", "简体"), Traditional("s2t", "繁體"),
}

/** Keep identity phrases as well: 皇后 must not become 皇後 in traditional. */
internal class NovelHanDictionary {
    private val words = HashMap<String, String>()
    private val longest = IntArray(Char.MAX_VALUE.code + 1)

    fun addRows(reader: BufferedReader) {
        var count = 0
        while (true) {
            val line = reader.readLine() ?: break
            if (line.isEmpty()) continue
            val tab = line.indexOf('\t')
            if (tab <= 0) throw IOException("字形词典格式有误")
            val source = line.substring(0, tab)
            val target = line.substring(tab + 1).substringBefore(' ')
            if (target.isEmpty() || source.codePointCount(0, source.length) != target.codePointCount(0, target.length)) continue
            words[source] = target
            val first = source[0].code
            longest[first] = maxOf(longest[first], source.length)
            count++
        }
        if (count == 0) throw IOException("字形词典为空")
    }

    fun convert(text: String): String {
        var result: StringBuilder? = null
        var unchangedFrom = 0
        var at = 0
        while (at < text.length) {
            var length = minOf(longest[text[at].code], text.length - at)
            while (length > 0) {
                val key = text.substring(at, at + length)
                val value = words[key]
                if (value != null) {
                    if (key != value) {
                        if (result == null) result = StringBuilder(text.length)
                        result.append(text, unchangedFrom, at).append(value)
                        unchangedFrom = at + length
                    }
                    break
                }
                length--
            }
            at += if (length > 0) length else Character.charCount(text.codePointAt(at))
        }
        return result?.append(text, unchangedFrom, text.length)?.toString() ?: text
    }
}

private val dictionaries = mutableMapOf<NovelHanMode, NovelHanDictionary>()
private val dictionaryLock = Mutex()

internal suspend fun loadNovelHanConverter(ctx: Context, mode: NovelHanMode): (String) -> String {
    if (mode == NovelHanMode.Original) return { it }
    val dictionary = withContext(Dispatchers.IO) {
        dictionaryLock.withLock {
            dictionaries.getOrPut(mode) {
                val prefix = if (mode == NovelHanMode.Traditional) "ST" else "TS"
                val needed = mutableSetOf("opencc/dictionary/${prefix}Characters.txt", "opencc/dictionary/${prefix}Phrases.txt")
                val table = NovelHanDictionary()
                // Read the wheel resources directly so offline reading can start without Python.
                ZipInputStream(ctx.assets.open("chaquopy/requirements-common.imy").buffered()).use { zip ->
                    while (needed.isNotEmpty()) {
                        val entry = zip.nextEntry ?: throw IOException("本机缺少字形词典")
                        if (needed.remove(entry.name)) table.addRows(zip.bufferedReader(Charsets.UTF_8))
                    }
                }
                table
            }
        }
    }
    return dictionary::convert
}
