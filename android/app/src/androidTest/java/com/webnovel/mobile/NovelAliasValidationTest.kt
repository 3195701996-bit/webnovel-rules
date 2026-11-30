package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NovelAliasValidationTest {
    @Test fun bothFieldsCountUnicodeScalarsAndRejectMalformedOrMultilineText() {
        val limit = "𠮷".repeat(79) + "📐"
        // The limit value occupies 160 UTF-16 code units.
        val valid = listOf("𠮷", "  北岸  ", limit)
        val invalid = listOf("", "　 ", limit + "点", "甲\uD800乙", "甲\uDC00乙", "\uDC00\uD800") +
            ((0..31) + listOf(0x7F, 0x85, 0x2028, 0x2029)).map { "甲${it.toChar()}乙" }
        for (field in valid) {
            assertTrue(validNovelAliasField(field))
            NovelAliases(true, listOf(NovelAlias(field, "测站"), NovelAlias("水尺", field)))
        }
        for (field in invalid) {
            val units = field.map { it.code.toString(16) }
            assertFalse("Unexpectedly accepted UTF-16 $units", validNovelAliasField(field))
            expectInvalid("source $units") { NovelAliases(true, listOf(NovelAlias(field, "北岸"))) }
            expectInvalid("display $units") { NovelAliases(true, listOf(NovelAlias("北岸", field))) }
        }
    }

    @Test fun allows32DistinctLiteralSourcesIncludingCaseVariantsAndRepeatedDisplays() {
        val rules = (1..30).map { NovelAlias("测站 $it", "基点", enabled = false) } +
            listOf(NovelAlias("Lin.Q", "基点"), NovelAlias("lin.Q", "基点"))
        for (enabled in listOf(false, true)) {
            NovelAliases(enabled, rules)
            expectInvalid("33 rules, enabled=$enabled") {
                NovelAliases(enabled, rules + NovelAlias("南岸", "界桩"))
            }
            expectInvalid("two identical sources, enabled=$enabled") {
                NovelAliases(enabled, listOf(NovelAlias("测站", "北岸"), NovelAlias("测站", "南岸", enabled = false)))
            }
        }
    }

    @Test fun overlappingLiteralAtEarlierPositionWinsOverLongerLaterName() {
        val transform = NovelDisplayTransform(listOf(
            NovelAlias("A.", "图"),
            NovelAlias(".line", "界桩"),
            NovelAlias("图", "水尺"),
        ), han = null)
        // At A.line, A. starts first. At x.line, only .line is present.
        assertEquals("图line／x界桩／A-line／水尺", transform.paragraph("A.line／x.line／A-line／图").text)
    }

    @Test fun enabledBookWithNoActiveRulesUsesLegacyGetAndRetainsDisabledRules() {
        val settings = NovelAliases(true, listOf(NovelAlias("北岸", " 𠮷📐 ", enabled = false)))
        val restored = NovelAliases.decode(settings.encode())
        assertEquals(settings, restored)
        assertNull(restored.searchBody("水尺", "", NovelHanMode.Original))
        assertNull(NovelAliases(enabled = true).searchBody("水尺", "", NovelHanMode.Original))
        assertNull(restored.copy(enabled = false).searchBody("水尺", "", NovelHanMode.Original))
    }

    private fun expectInvalid(description: String, action: () -> Unit) {
        try {
            action()
        } catch (_: IllegalArgumentException) {
            return
        }
        throw AssertionError("Accepted invalid alias configuration: $description")
    }
}
