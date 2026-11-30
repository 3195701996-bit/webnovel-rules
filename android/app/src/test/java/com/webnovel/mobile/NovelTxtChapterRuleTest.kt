package com.webnovel.mobile

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class NovelTxtChapterRuleTest {
    private val pattern = """^测线\s+[0-9]+$"""
    private fun detail(local: Boolean, format: String?, rule: JSONObject? = null): BookDetail {
        val data = JSONObject("""{"chapters":[],"name":"水准复测手记"}""").put("local_import", local)
            .put("original_format", format).put("txt_chapter_rule", rule)
        return requireNotNull(EngineData.bookDetail(data.toString()))
    }

    @Test fun existingTxtDefaultsAndOtherFormatsKeepTheirTools() {
        val txt = detail(true, "txt")
        assertTrue(txt.canAdjustTxtChapters)
        assertEquals(TxtChapterRule(), txt.txtChapterRule)
        assertFalse(detail(false, "txt").canAdjustTxtChapters)
        assertFalse(detail(true, null).canAdjustTxtChapters)
        val epub = detail(true, "epub")
        assertFalse(epub.canAdjustTxtChapters)
        assertEquals("epub", epub.originalFormat)
    }

    @Test fun onlyApplyIncludesTheOpaqueRevisionAndBothSendTheSameRule() {
        val stored = JSONObject().put("kind", "custom").put("pattern", pattern)
        val rule = detail(true, "txt", stored).txtChapterRule
        val preview = JSONObject(EngineData.txtChapterPreviewBody(rule))
        val apply = JSONObject(EngineData.txtChapterApplyBody(rule, "版本 / 2"))
        assertEquals(1, preview.length())
        assertEquals(2, apply.length())
        for (request in listOf(preview, apply)) {
            assertEquals("custom", request.getJSONObject("rule").getString("kind"))
            assertEquals(pattern, request.getJSONObject("rule").getString("pattern"))
        }
        assertEquals("版本 / 2", apply.getString("revision"))
        val defaultRule = JSONObject(EngineData.txtChapterPreviewBody(TxtChapterRule())).getJSONObject("rule")
        assertEquals("default", defaultRule.getString("kind"))
        assertFalse(defaultRule.has("pattern"))
    }

    @Test fun partialPreviewKeepsTotalAndRejectsIncompleteResponses() {
        val data = JSONObject("""{"ok":true,"count":3,"truncated":true,"revision":"图幅一",
            "chapters":[{"name":"测线 02","line":9,"excerpt":"沿北岸复测。"}]}""")
        val preview = TxtChapterPreview.parse(data)
        assertTrue(preview.truncated)
        assertEquals(3, preview.count)
        assertEquals(TxtChapterSample("测线 02", 9, "沿北岸复测。"), preview.chapters.single())
        for ((key, value) in listOf("revision" to "", "count" to -1, "truncated" to false)) {
            val broken = JSONObject(data.toString()).put(key, value)
            assertThrows(IllegalArgumentException::class.java) { TxtChapterPreview.parse(broken) }
        }
        data.getJSONArray("chapters").getJSONObject(0).remove("line")
        assertThrows(IllegalArgumentException::class.java) { TxtChapterPreview.parse(data) }
    }

    @Test fun httpAndApplicationFailuresAreRecoverableErrors() {
        val errorBody = """{"ok":false,"error":"标题规则无效"}"""
        assertEquals("标题规则无效", assertThrows(IllegalStateException::class.java) {
            HttpText(200, errorBody).txtChapterResult()
        }.message)
        assertEquals("标题规则无效", assertThrows(IllegalStateException::class.java) {
            HttpText(422, errorBody).txtChapterResult()
        }.message)
        assertTrue(assertThrows(IllegalStateException::class.java) {
            HttpText(409, "{}").txtChapterResult()
        }.message.orEmpty().contains("重新预览"))
    }
}
