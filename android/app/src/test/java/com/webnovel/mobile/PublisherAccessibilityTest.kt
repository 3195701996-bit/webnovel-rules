package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Test

class PublisherAccessibilityTest {
    private fun parse(json: String) = requireNotNull(EngineData.bookDetail(json)).publisherAccessibility

    @Test fun declaredFeaturesAndSummaryAreReadFromTheDetailResponse() {
        val json = """{"chapters":[],"publisher_accessibility":{"summary":"部分插图含说明。",
            "features":[{"code":"alternativeText","label":"替代文本"},{"code":"futureFeature","label":"futureFeature"}]}}"""
        assertEquals(PublisherAccessibility("部分插图含说明。", listOf("替代文本", "futureFeature")), parse(json))
    }

    @Test fun noDeclarationAndUnreadableOriginalRemainDistinct() {
        for (json in listOf("""{"chapters":[]}""", """{"chapters":[],"publisher_accessibility":null}""",
            """{"chapters":[],"publisher_accessibility":{"summary":"","features":[]}}""")) {
            assertEquals(PublisherAccessibility(), parse(json))
        }
        assertEquals(PublisherAccessibility(unavailable = true),
            parse("""{"chapters":[],"publisher_accessibility":{"unavailable":true}}"""))
    }
}
