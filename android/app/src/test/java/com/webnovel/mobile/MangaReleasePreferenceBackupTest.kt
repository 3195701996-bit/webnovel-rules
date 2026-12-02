package com.webnovel.mobile

import org.json.JSONObject
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class MangaReleasePreferenceBackupTest {
    @Test fun acceptsStoredLanguagesAndRejectsAmbiguousGroupsBeforeRestore() {
        val preference = JSONObject().put("language", "zh-hk").put("group_id", "atlas")
            .put("allow_fallback", true)
        val work = JSONObject().put("revision", "0".repeat(32)).put("preference", preference)
        val store = JSONObject().put("my-book", work)
        assertTrue(Backup.isAllowedPath("manga/_release_preferences.json"))
        validateReleasePreferenceSchema(store)
        preference.put("language", "")
        assertThrows(IllegalArgumentException::class.java) { validateReleasePreferenceSchema(store) }
        preference.put("group_id", "").put("allow_fallback", "false")
        assertThrows(IllegalArgumentException::class.java) { validateReleasePreferenceSchema(store) }
    }
}
