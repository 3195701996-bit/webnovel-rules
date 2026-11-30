package com.webnovel.mobile

import kotlin.math.roundToInt

data class NovelReadingUnits(val cjkChars: Int, val words: Int) {
    init { require(cjkChars >= 0 && words >= 0) }

    fun estimatedSeconds(pace: NovelReadingPace): Long {
        val numerator = 60L * (cjkChars.toLong() * pace.wpm + words.toLong() * pace.cjkCpm)
        val denominator = pace.cjkCpm.toLong() * pace.wpm
        return (numerator + denominator - 1) / denominator
    }

    internal operator fun plus(other: NovelReadingUnits) =
        NovelReadingUnits(cjkChars + other.cjkChars, words + other.words)

    internal fun minusRead(other: NovelReadingUnits) =
        NovelReadingUnits((cjkChars - other.cjkChars).coerceAtLeast(0), (words - other.words).coerceAtLeast(0))

    internal fun intersection(other: NovelReadingUnits) =
        NovelReadingUnits(minOf(cjkChars, other.cjkChars), minOf(words, other.words))
}

object NovelReadingTime {
    internal val zero = NovelReadingUnits(0, 0)
    private val titlePrefix = Regex("^[0-9]+[、.\\s]*")
    private fun titleKey(s: String) = s.replaceFirst(titlePrefix, "").filterNot(Char::isWhitespace)

    internal fun isHeading(line: String, title: String): Boolean =
        line == title.trim() || titleKey(line).let {
            it.codePointCount(0, it.length) > 2 && it == titleKey(title.trim())
        }

    fun bodyParagraphs(content: String, chapterTitle: String): List<String> =
        content.lineSequence().map { line -> line.trim { it.isWhitespace() || it == '\u0085' } }
            .filter(String::isNotEmpty).dropWhile { isHeading(it, chapterTitle) }.toList()

    fun units(content: String, chapterTitle: String, imageMarkers: Set<String> = emptySet()): NovelReadingUnits =
        units(content.lineSequence(), chapterTitle, imageMarkers)

    fun units(lines: Sequence<String>, chapterTitle: String, imageMarkers: Set<String> = emptySet()): NovelReadingUnits {
        var inHeading = true
        var total = zero
        lines.forEach { raw ->
            val line = raw.trim { it.isWhitespace() || it == '\u0085' }
            if (line.isNotEmpty()) {
                val skip = inHeading && isHeading(line, chapterTitle)
                inHeading = skip
                if (!skip && line !in imageMarkers) total += countLine(line)
            }
        }
        return total
    }

    fun units(paragraphs: List<String>, imageMarkers: Set<String> = emptySet()): NovelReadingUnits =
        paragraphs.fold(zero) { sum, line -> if (line in imageMarkers) sum else sum + countLine(line) }

    private fun countLine(line: String): NovelReadingUnits {
        var cjk = 0
        var words = 0
        scan(line) { isCjk, _ -> if (isCjk) cjk++ else words++ }
        return NovelReadingUnits(cjk, words)
    }

    // Keep the range table in sync with engine/reading_time.py, independent of Android's Unicode version.
    private fun isCjkLetter(cp: Int): Boolean = when (cp) {
        in 0x3400..0x4dbf, in 0x4e00..0x9fff, in 0xf900..0xfaff, in 0x20000..0x2ee5f,
        in 0x2f800..0x2fa1f, in 0x30000..0x323af, in 0x3005..0x3007,
        in 0x3041..0x3096, in 0x309d..0x309f, in 0x30a1..0x30fa, in 0x30fc..0x30ff,
        in 0x31f0..0x31ff, in 0xff66..0xff9d, in 0x1100..0x11ff, in 0x3131..0x318e,
        in 0xa960..0xa97c, in 0xac00..0xd7a3, in 0xd7b0..0xd7fb -> true
        else -> false
    }

    private fun isWordLetter(cp: Int): Boolean = Character.isLetterOrDigit(cp) ||
        Character.getType(cp) == Character.LETTER_NUMBER.toInt() || Character.getType(cp) == Character.OTHER_NUMBER.toInt()

    // Report exclusive UTF-16 ends to match Compose TextLayoutResult, including surrogate pairs.
    internal inline fun scan(line: String, consume: (Boolean, Int) -> Unit) {
        var i = 0
        var wordEnd = -1
        while (i < line.length) {
            val cp = line.codePointAt(i)
            i += Character.charCount(cp)
            val type = Character.getType(cp)
            when {
                isCjkLetter(cp) -> {
                    if (wordEnd >= 0) consume(false, wordEnd)
                    wordEnd = -1
                    consume(true, i)
                }
                isWordLetter(cp) -> wordEnd = i
                wordEnd >= 0 && (type == Character.NON_SPACING_MARK.toInt() ||
                    type == Character.COMBINING_SPACING_MARK.toInt() || type == Character.ENCLOSING_MARK.toInt()) ->
                    wordEnd = i
                wordEnd >= 0 && (cp == 0x27 || cp == 0x2019) && i < line.length &&
                    line.codePointAt(i).let { isWordLetter(it) && !isCjkLetter(it) } -> Unit
                else -> {
                    if (wordEnd >= 0) consume(false, wordEnd)
                    wordEnd = -1
                }
            }
        }
        if (wordEnd >= 0) consume(false, wordEnd)
    }
}

/** Index once per displayed chapter. Looking up a wrapped line never rescans the chapter text. */
internal class NovelReadingIndex(paragraphs: List<String>, images: Set<String>, title: String? = null) {
    private data class Row(val before: NovelReadingUnits, val cjk: IntArray, val words: IntArray)
    private val rows: List<Row>
    val total: NovelReadingUnits
    init {
        var sum = NovelReadingTime.zero
        var heading = title != null
        rows = paragraphs.map { line ->
            heading = heading && title != null && NovelReadingTime.isHeading(line, title)
            val cjk = ArrayList<Int>()
            val words = ArrayList<Int>()
            if (!heading && line !in images) NovelReadingTime.scan(line) { isCjk, end ->
                if (isCjk) cjk.add(end) else words.add(end)
            }
            val row = Row(sum, cjk.toIntArray(), words.toIntArray())
            sum += NovelReadingUnits(cjk.size, words.size)
            row
        }
        total = sum
    }

    fun read(paragraph: Int, character: Int): NovelReadingUnits {
        if (paragraph < 0) return NovelReadingTime.zero
        val row = rows.getOrNull(paragraph) ?: return total
        fun IntArray.endsBefore(): Int {
            val found = binarySearch(character)
            return if (found >= 0) found + 1 else -found - 1
        }
        return row.before + NovelReadingUnits(row.cjk.endsBefore(), row.words.endsBefore())
    }
}

/** Count unique forward progress only, and exclude all time and motion between pause and resume. */
internal class NovelReadingSample {
    private var startedAt: Long? = null
    private var furthest: NovelReadingUnits? = null
    var elapsedMs = 0L
        private set
    var read = NovelReadingTime.zero
        private set

    val running: Boolean get() = startedAt != null

    fun update(now: Long, foreground: Boolean, remaining: NovelReadingUnits?) {
        if (foreground && remaining != null && remaining != NovelReadingTime.zero) {
            resume(now, remaining)
            observe(remaining)
        } else {
            pause(now, remaining)
        }
    }

    fun resume(now: Long, remaining: NovelReadingUnits) {
        if (startedAt != null) return
        startedAt = now
        furthest = furthest?.intersection(remaining) ?: remaining
    }

    fun observe(remaining: NovelReadingUnits) {
        if (startedAt == null) return
        val previous = furthest ?: return
        read += previous.minusRead(remaining)
        furthest = previous.intersection(remaining)
    }

    fun pause(now: Long, remaining: NovelReadingUnits? = null) {
        val start = startedAt ?: return
        if (remaining != null) observe(remaining)
        elapsedMs += (now - start).coerceAtLeast(0L)
        startedAt = null
    }

    fun suggestion(pace: NovelReadingPace): NovelReadingPace? {
        if (elapsedMs < 30_000 || read.cjkChars.toLong() + read.words < 30) return null
        val ratio = 60_000.0 * (read.cjkChars.toDouble() / pace.cjkCpm + read.words.toDouble() / pace.wpm) / elapsedMs
        fun adjusted(rate: Int, count: Int) = if (count == 0) rate else
            (rate * ratio).roundToInt().coerceIn(NovelReadingPace.MIN, NovelReadingPace.MAX)
        return NovelReadingPace(adjusted(pace.cjkCpm, read.cjkChars), adjusted(pace.wpm, read.words))
    }
}
