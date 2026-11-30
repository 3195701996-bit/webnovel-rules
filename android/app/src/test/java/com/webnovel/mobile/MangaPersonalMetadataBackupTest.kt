package com.webnovel.mobile

import java.io.IOException
import java.util.Base64
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class MangaPersonalMetadataBackupTest {
    private val directory = "manga/_personal_metadata/"
    // Python record_path("copymanga_web", "资料😀") uses the canonical "copymanga" identity.
    private val hash = "e2a1b8dc4baedcb3653b1f199d8c95377f845742ccf83433d3f0f878ddd58a78"
    private val path = "$directory$hash.json"

    private fun record(source: String = "copymanga", id: String = "资料😀") =
        JSONObject().put("source", source).put("comic_id", id).put("revision", 1)
            .put("title", "").put("description", "").put("cover_b64", "")

    @Test fun matchesPythonIdentityAndUnicodeTextLimits() {
        val row = record().put("revision", (1L shl 53) - 1).put("title", "📙".repeat(256))
            .put("description", "\r\n\t" + "🌙".repeat(7997))
        assertEquals("", validatePersonalMetadataSchema(path, row))
        for ((digest, other) in listOf(
            "af6ff0a58757cea981cca4e5a9719f4be565f5118ad9a6e770a14d3147dcd94a" to record("钩\"子", "段\u2028落"),
            "0e49eb012327a4cdf45ae5101b16fc7c9df7d356eef2eec75078c9888d2d548c" to record("fixture", "卷/二"),
            "d9dbab0321c415229c7bcce7fffe104a7f82c17c135d357c70ad85b67e6ec7aa" to record("jm", "123"),
        )) assertEquals("", validatePersonalMetadataSchema("$directory$digest.json", other))
    }

    @Test fun rejectsNoncanonicalOrSwappedEditionsEvenUnderHashShapedNames() {
        for ((digest, bad) in listOf(
            hash to record("other"), hash to record(id = "different"),
            "6dcc4f585604c5f530e0b7851f24855817d604136db6172314385d88da271266" to record("copymanga_web"),
            "07432376341c1fce564ce2e843d2c0415419c6346bcef118266f4e85414bc7d1" to record("jm", "JM123"),
        )) assertThrows(IllegalArgumentException::class.java) { validatePersonalMetadataSchema("$directory$digest.json", bad) }
    }

    @Test fun rejectsMissingExtraAndInvalidFields() {
        val invalid = listOf(
            "revision" to 0, "revision" to -1, "revision" to (1L shl 53), "revision" to true,
            "revision" to "1", "revision" to 1.0, "source" to 4, "comic_id" to false,
            "title" to 0, "title" to "x\ny", "title" to "📙".repeat(257), "description" to JSONObject.NULL,
            "description" to "x\u000by", "description" to "🌙".repeat(8001), "other" to "", "cover_b64" to 0,
            "cover_b64" to "Zg", "cover_b64" to "!!!!", "cover_b64" to "Zg==\r\n  ", "cover_b64" to "====",
        )
        for ((key, value) in invalid) assertThrows(key, IllegalArgumentException::class.java) {
            validatePersonalMetadataSchema(path, record().put(key, value))
        }
        for (field in record().keys()) assertThrows(IllegalArgumentException::class.java) {
            validatePersonalMetadataSchema(path, record().apply { remove(field) })
        }
    }

    @Test fun enforcesDecodedCoverLimitEvenWhenBase64LengthsMatch() {
        val limit = 4 * 1024 * 1024
        fun encoded(bytes: ByteArray) = record().put("cover_b64", Base64.getEncoder().encodeToString(bytes))
        val atLimit = ByteArray(limit) { 42 }
        val row = encoded(atLimit)
        assertEquals(row.getString("cover_b64"), validatePersonalMetadataSchema(path, row))
        // Python b64decode(validate=True) accepts nonzero unused pad bits.
        assertEquals("AB==", validatePersonalMetadataSchema(path, record().put("cover_b64", "AB==")))
        for (size in limit + 1..limit + 3) assertThrows(IllegalArgumentException::class.java) {
            validatePersonalMetadataSchema(path, encoded(ByteArray(size)))
        }
    }

    @Test fun onlyDirectLowercaseHashJsonRecordsAreAllowed() {
        assertTrue(Backup.isAllowedPath(path))
        for (bad in listOf(
            "$directory${hash.uppercase()}.json", "$directory${hash.drop(1)}.json",
            "${directory}g${hash.drop(1)}.json", "$path.bak", "${directory}sub/$hash.json",
            "${directory}../$hash.json", path.replace('/', '\\'), "/$path",
            "manga/downloads/$hash.json", "manga/_cache/$hash.json", "${directory}cover.png",
        )) assertFalse(bad, Backup.isAllowedPath(bad))
    }

    @Test fun personalFilesHaveTheirOwnQuotaAtFullSubscriptionAndConfigCapacity() {
        val counts = Backup.EntryCounts()
        counts.add(Backup.MANIFEST)
        repeat(127) { counts.add("sources/$it.json") }
        repeat(2048) {
            val leaf = it.toString(16).padStart(64, '0') + ".json"
            counts.add(directory + leaf)
            counts.add("manga/_subscriptions/$leaf")
        }
        for (extra in listOf(path, path.replace("_personal_metadata", "_subscriptions"), "sources/extra.json"))
            assertThrows(IOException::class.java) { counts.add(extra) }
    }
}
