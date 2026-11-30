package com.webnovel.mobile

import android.content.Context

/** Local reading speeds shared by the reader and the offline chapter duration filter. */
data class NovelReadingPace(val cjkCpm: Int = 300, val wpm: Int = 200) {
    init {
        require(cjkCpm in MIN..MAX && wpm in MIN..MAX)
    }

    fun save(context: Context) {
        persist(context, measured = null)
    }

    internal fun persist(context: Context, measured: NovelReadingUnits?) {
        val prefs = store(context)
        val edit = prefs.edit().putInt("cjk_cpm", cjkCpm).putInt("wpm", wpm)
        if (cjkCpm != prefs.getInt("cjk_cpm", 300) || (measured?.cjkChars ?: 0) > 0)
            edit.putBoolean("measured_cjk", (measured?.cjkChars ?: 0) > 0)
        if (wpm != prefs.getInt("wpm", 200) || (measured?.words ?: 0) > 0)
            edit.putBoolean("measured_words", (measured?.words ?: 0) > 0)
        edit.apply()
    }

    internal fun calibrationNote(context: Context): String {
        val prefs = store(context)
        val cjk = prefs.getBoolean("measured_cjk", false)
        val words = prefs.getBoolean("measured_words", false)
        return when {
            cjk && words -> "两项速度均已实测校准。"
            cjk -> "中日韩字速已校准，其他文字按设定词速估算。"
            words -> "其他文字词速已校准，中日韩文字按设定字速估算。"
            else -> "尚无校准样本，当前按设定速度估算。"
        }
    }

    companion object {
        const val MIN = 50
        const val MAX = 1500

        private fun store(context: Context) =
            context.getSharedPreferences("novel_reading_pace", Context.MODE_PRIVATE)

        fun load(context: Context): NovelReadingPace {
            val prefs = store(context)
            return NovelReadingPace(prefs.getInt("cjk_cpm", 300).coerceIn(MIN, MAX),
                prefs.getInt("wpm", 200).coerceIn(MIN, MAX))
        }
    }
}
