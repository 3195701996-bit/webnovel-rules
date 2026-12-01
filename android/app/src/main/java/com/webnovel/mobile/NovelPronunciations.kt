package com.webnovel.mobile

import android.content.Context

internal data class Pronunciation(val source: String, val spoken: String, val enabled: Boolean = true)

internal data class NovelPronunciations(val rules: List<Pronunciation> = emptyList(), val enabled: Boolean = true) {
    // Reuse the literal, longest-prefix, non-cascading matcher. Its input here
    // is the already-displayed paragraph; its result is only sent to speech.
    private val literals = NovelAliases(enabled, rules.map { NovelAlias(it.source, it.spoken, it.enabled) })
    private val transform = NovelDisplayTransform(literals.active, null)
    fun encode() = literals.encode()

    fun render(displayed: String): String = transform.paragraph(displayed).text

    fun issue(rule: Pronunciation, previous: String?): String? = when {
        !validNovelAliasField(rule.source) || !validNovelAliasField(rule.spoken) ->
            "屏幕词和读法各需 1 至 80 个字符，且须为单行可读文字。"
        rule.source != previous && rules.any { it.source == rule.source } -> "此词已有读法，请编辑现有规则。"
        previous == null && rules.size >= MAX_NOVEL_ALIASES -> "每本书最多保存 ${MAX_NOVEL_ALIASES} 条读法。"
        else -> null
    }

    fun replace(previous: String?, rule: Pronunciation): NovelPronunciations {
        require(issue(rule, previous) == null)
        return copy(rules = if (previous == null) rules + rule else rules.map { if (it.source == previous) rule else it })
    }

    fun remove(source: String) = copy(rules = rules.filterNot { it.source == source })
}

internal class PronunciationStore(context: Context) {
    private val prefs = context.getSharedPreferences("novel_pronunciations", Context.MODE_PRIVATE)

    fun read(bookKey: String): NovelPronunciations {
        val stored = prefs.getString(bookKey, null) ?: return NovelPronunciations()
        val literals = runCatching { NovelAliases.decode(stored) }.getOrNull() ?: return NovelPronunciations()
        return NovelPronunciations(literals.rules.map { Pronunciation(it.source, it.display, it.enabled) }, literals.enabled)
    }

    fun save(bookKey: String, rules: NovelPronunciations) {
        require(bookKey.isNotBlank())
        val editor = prefs.edit()
        if (rules.rules.isEmpty() && rules.enabled) editor.remove(bookKey)
        else editor.putString(bookKey, rules.encode())
        editor.apply()
    }
}
