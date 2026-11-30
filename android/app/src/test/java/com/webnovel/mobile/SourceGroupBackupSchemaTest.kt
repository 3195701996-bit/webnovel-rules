package com.webnovel.mobile

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test

class SourceGroupBackupSchemaTest {
    private fun group(revision: Any, name: Any): JSONObject = JSONObject()
        .put("revision", revision)
        .put("name", "旧分组")
        .put("members", JSONArray().put(JSONObject()
            .put("kind", "novel").put("key", "missing-source").put("name", name)))

    @Test fun acceptsMixedVersionsAndPreservesNumericMemberNames() {
        val store = JSONObject()
            .put("old", group(2147483648L, 123))
            .put("new", group("00000000000040008000000000000001", 1.25))
            .put("empty", group(0, "").put("members", JSONArray()))
        val before = store.toString()
        validateSourceGroupSchema(store)
        validateSourceGroupSchema(JSONObject())
        assertEquals(before, store.toString())
    }

    @Test fun rejectsRevisionCoercion() {
        for (revision in listOf("7", "a".repeat(31), "g".repeat(32), "A".repeat(32),
                                1.0, true, JSONObject.NULL)) {
            val store = JSONObject().put("id", group(revision, "来源"))
            assertThrows("revision=$revision", IllegalArgumentException::class.java) {
                validateSourceGroupSchema(store)
            }
        }
    }

    @Test fun rejectsIncompatibleGroupsAndMembers() {
        val normal = group(1, "来源")
        val member = normal.getJSONArray("members").getJSONObject(0)
        val invalidGroups = listOf(
            JSONObject.NULL, JSONArray(), JSONObject(), group(1, "").put("name", 42),
            group(1, "").put("members", JSONObject()),
            group(1, "").apply { remove("revision") },
            group(1, "").apply { remove("members") },
        )
        val invalidMembers = listOf(
            JSONObject.NULL, 1, JSONArray(), JSONObject(), JSONObject(member.toString()).put("kind", "book"),
            JSONObject(member.toString()).put("key", 7), JSONObject(member.toString()).apply { remove("name") },
            JSONObject(member.toString()).put("name", true), JSONObject(member.toString()).put("name", JSONObject.NULL),
            JSONObject(member.toString()).put("name", JSONArray()),
        )
        for (bad in invalidGroups + invalidMembers.map { group(1, "").put("members", JSONArray().put(it)) }) {
            assertThrows(bad.toString(), Exception::class.java) {
                validateSourceGroupSchema(JSONObject().put("valid", normal).put("bad", bad))
            }
        }
    }
}
