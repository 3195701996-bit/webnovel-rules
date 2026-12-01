package com.webnovel.mobile

import org.junit.Assert.*
import org.junit.Test

class NovelPronunciationsTest {
    @Test fun longestDisplayedTermAtEachPositionConsumesOnce() {
        val short = Pronunciation("单", "善")
        val longer = Pronunciation("单𠮷", "单行")
        val rules = NovelPronunciations(listOf(short, longer, Pronunciation("单行", "丹"), Pronunciation(".*", "点")))
        val raw = "单𠮷.*单行单𠮷单"
        assertEquals("单行点丹单行善", rules.render(raw))
        assertEquals("善𠮷点丹善𠮷善", rules.replace(longer.source, longer.copy(enabled = false)).render(raw))
        assertEquals("单行点丹单行单", rules.remove(short.source).render(raw))
    }

    @Test fun matchesAfterDisplayAliasesAndHanConversion() {
        val raw = "朋友和单行𠮷同行"
        val display = NovelDisplayTransform(listOf(NovelAlias("单行𠮷", "小舟"))) { it.replace("朋", "鵬") }.paragraph(raw)
        val rules = NovelPronunciations(listOf(Pronunciation("单行𠮷", "不应读"), Pronunciation("小舟", "晓周"),
            Pronunciation("鵬友", "鹏有")))
        assertEquals("鹏有和晓周同行", rules.render(display.text))
        assertEquals("鵬友和小舟同行", display.text)
        assertEquals(raw, display.source)
    }

    @Test fun duplicateOriginalAndParagraphSeparatorsCannotBeSaved() {
        val first = Pronunciation("重", "虫")
        val rules = NovelPronunciations(listOf(first))
        assertNotNull(rules.issue(first, null))
        assertNull(rules.issue(first.copy(spoken = "仲"), "重"))
        for (s in listOf("", "  ", "跨\n段", "\u2028", "\uD800")) {
            assertNotNull(rules.issue(Pronunciation(s, "读作"), null))
            assertNotNull(rules.issue(Pronunciation("原名", s), null))
        }
    }
}
