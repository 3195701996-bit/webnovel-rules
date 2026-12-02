package com.webnovel.mobile

import org.json.JSONException
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class BuddyAttachmentTest {
    @Test fun selectedBytesSurvivePreviewAndImportAndRequireAllEnvelopeFields() {
        val raw = """ { "format":"webnovel-buddy-notes", "version":1, "edition":"甲𠀀", "notes":[] } """
        val file = BuddyAttachment(raw)
        assertEquals(raw, file.body())
        assertEquals(raw, file.body())
        for (key in listOf("format", "version", "edition", "notes")) {
            val incomplete = JSONObject(raw).apply { remove(key) }.toString()
            assertThrows(JSONException::class.java) { BuddyAttachment(incomplete).body() }
        }
    }
}
