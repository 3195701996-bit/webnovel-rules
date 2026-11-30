package com.webnovel.mobile

import android.content.Context

/** 阅读主题：正文与纸张配色成对出现，避免只改背景不改字色导致看不清 */
enum class ReaderTheme(val label: String) {
    Light("白"),
    Paper("护眼"),
    Dark("夜间"),
}

/**
 * 阅读设置。持久化在应用私有空间（SharedPreferences），
 * 因此引擎未就绪或重启都不会丢失用户的排版偏好。
 */
data class ReaderPrefs(
    val fontSizeSp: Int = 18,
    val lineHeightMul: Float = 1.9f,
    val theme: ReaderTheme = ReaderTheme.Paper,
    /** 漫画阅读方向：false=纵向连续（默认），true=横向翻页 */
    val horizontalPaging: Boolean = false,
    val wideSpreads: Boolean = false,
    val paragraphGapQuarters: Int = 2,
    val marginDp: Int = 20,
    val bodyWeight: Int = 400,
    val justified: Boolean = false,
    val mangaPrefetchPages: Int = DEFAULT_MANGA_PREFETCH,
) {
    companion object {
        const val MIN_FONT = 14
        const val MAX_FONT = 26
        const val MIN_LINE = 1.3f
        const val MAX_LINE = 2.6f

        private const val FILE = "reader_prefs"

        internal fun novelHanMode(ctx: Context): NovelHanMode {
            val key = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getString("novel_han_mode", null)
            return NovelHanMode.entries.firstOrNull { it.key == key } ?: NovelHanMode.Original
        }

        internal fun setNovelHanMode(ctx: Context, mode: NovelHanMode) {
            ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putString("novel_han_mode", mode.key).apply()
        }

        internal fun mangaImageSettings(ctx: Context): MangaImageSettings {
            val sp = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE)
            val defaults = MangaImageSettings.Default
            return MangaImageSettings(
                contrast = sp.getInt("manga_image_contrast", defaults.contrast),
                saturation = sp.getInt("manga_image_saturation", defaults.saturation),
                inverted = sp.getBoolean("manga_image_invert", defaults.inverted),
            ).bounded()
        }

        internal fun setMangaImageSettings(ctx: Context, value: MangaImageSettings) {
            val settings = value.bounded()
            ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit()
                .putInt("manga_image_contrast", settings.contrast)
                .putInt("manga_image_saturation", settings.saturation)
                .putBoolean("manga_image_invert", settings.inverted)
                .apply()
        }

        internal fun mangaBackground(ctx: Context): MangaPageBackground {
            val stored = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getString("manga_background", null)
            return MangaPageBackground.entries.firstOrNull { it.name == stored } ?: MangaPageBackground.Default
        }

        internal fun setMangaBackground(ctx: Context, value: MangaPageBackground) {
            val edit = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit()
            if (value == MangaPageBackground.Default) edit.remove("manga_background")
            else edit.putString("manga_background", value.name)
            edit.apply()
        }

        private fun directionKey(source: String, comicId: String) =
            "direction:${OfflineStore.canonicalMangaSource(source)}:$comicId"

        fun bookDirection(ctx: Context, source: String, comicId: String): String =
            ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE)
                .getString(directionKey(source, comicId), "auto") ?: "auto"

        fun setBookDirection(ctx: Context, source: String, comicId: String, value: String) {
            val edit = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit()
            val key = directionKey(source, comicId)
            if (value == "auto") edit.remove(key) else edit.putString(key, value)
            edit.apply()
        }

        fun load(ctx: Context): ReaderPrefs {
            val sp = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE)
            val theme = runCatching {
                ReaderTheme.valueOf(sp.getString("theme", ReaderTheme.Paper.name)!!)
            }.getOrDefault(ReaderTheme.Paper)
            return ReaderPrefs(
                fontSizeSp = sp.getInt("font", 18).coerceIn(MIN_FONT, MAX_FONT),
                lineHeightMul = sp.getFloat("line", 1.9f).coerceIn(MIN_LINE, MAX_LINE),
                theme = theme,
                horizontalPaging = sp.getBoolean("manga_paged", false),
                wideSpreads = sp.getBoolean("manga_wide_spreads", false),
                paragraphGapQuarters = sp.getInt("paragraph_gap_quarters", 2).coerceIn(0, 8),
                marginDp = sp.getInt("text_margin_dp", 20).coerceIn(8, 40),
                bodyWeight = sp.getInt("body_weight", 400).coerceIn(400, 700),
                mangaPrefetchPages = mangaPrefetchDepth(sp.getInt("manga_prefetch_pages", DEFAULT_MANGA_PREFETCH)),
                justified = sp.getBoolean("justify_body", false),
            )
        }

        fun save(ctx: Context, p: ReaderPrefs) {
            ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit()
                .putInt("font", p.fontSizeSp.coerceIn(MIN_FONT, MAX_FONT))
                .putFloat("line", p.lineHeightMul.coerceIn(MIN_LINE, MAX_LINE))
                .putString("theme", p.theme.name)
                .putBoolean("manga_paged", p.horizontalPaging)
                .putBoolean("manga_wide_spreads", p.wideSpreads)
                .putInt("paragraph_gap_quarters", p.paragraphGapQuarters.coerceIn(0, 8))
                .putInt("text_margin_dp", p.marginDp.coerceIn(8, 40))
                .putInt("body_weight", p.bodyWeight.coerceIn(400, 700))
                .putInt("manga_prefetch_pages", mangaPrefetchDepth(p.mangaPrefetchPages))
                .putBoolean("justify_body", p.justified)
                .apply()
        }
    }
}
