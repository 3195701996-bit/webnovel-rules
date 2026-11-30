package com.webnovel.mobile

import java.text.DateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class RssApiTest {
    private val feed = JSONObject().put("id", "meter + 4").put("title", "Calibration bulletin")
        .put("url", "https://engineering.invalid/calibration.atom").put("unread", 1).put("count", 2)
        .put("updated_at", "2026-11-26T07:30:00Z").put("last_checked", "").put("error", "")
    private val entry = JSONObject().put("id", "gauge#5").put("title", "Strain gauge calibration")
        .put("published", "").put("author", "Instrumentation group")
        .put("link", "https://engineering.invalid/reports/5").put("read", false)
    private val body = "Reference load applied.\n\nBridge output verified."

    // No socket or Android context. Every request must be explicitly expected.
    private class FixtureGateway : MangaSearchGateway {
        lateinit var response: HttpText
        private val calls = mutableListOf<Triple<String, String, String?>>()
        fun reply(json: JSONObject, code: Int = 200) {
            response = HttpText(code, json.toString())
        }
        private fun request(method: String, path: String, body: String?, auth: Boolean): HttpText {
            assertTrue(auth)
            calls.add(Triple(method, path, body))
            return response
        }
        fun expect(method: String, path: String, body: JSONObject? = null) {
            val call = calls.single()
            assertEquals(method, call.first)
            assertEquals(path, call.second)
            assertEquals(body?.toMap(), call.third?.let { JSONObject(it).toMap() })
            calls.clear()
        }
        override suspend fun httpText(port: Int, path: String, auth: Boolean) = request("GET", path, null, auth)
        override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean) = request("POST", path, json, auth)
        override suspend fun httpDelete(port: Int, path: String, auth: Boolean) = request("DELETE", path, null, auth)
        override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int, onEvent: (JSONObject) -> Unit): Int =
            error("Unexpected event stream")
    }

    @Test fun emptyLibraryAddDuplicateRefreshAndUnsubscribe() = runBlocking {
        val wire = FixtureGateway()
        val api = RssApi(wire, 1)
        wire.reply(JSONObject().put("feeds", JSONArray()))
        assertTrue(api.feeds().isEmpty())
        wire.expect("GET", "/api/rss")

        val url = feed.getString("url")
        for (added in listOf(true, false)) {
            wire.reply(JSONObject().put("feed", feed).put("added", added), if (added) 201 else 200)
            val (saved, inserted) = api.add(" $url ")
            assertEquals(added, inserted)
            assertEquals("meter + 4", saved.id)
            wire.expect("POST", "/api/rss", JSONObject().put("url", url))
        }
        wire.reply(JSONObject().put("feeds", JSONArray().put(feed)))
        val cached = api.feeds().single()
        wire.expect("GET", "/api/rss")
        val path = "/api/rss/meter%20%2B%204"
        wire.reply(JSONObject().put("feed", feed))
        assertEquals(RssRefresh(cached, ""), api.refresh(cached.id))
        wire.expect("POST", "$path/refresh")

        feed.put("last_checked", "2026-11-26T09:00:00Z").put("error", "Publisher timed out")
        wire.reply(JSONObject().put("error", feed.getString("error")).put("feed", feed), 502)
        val failure = api.refresh(cached.id)
        assertEquals("Publisher timed out", failure.error)
        assertEquals(cached.copy(lastChecked = feed.getString("last_checked"), error = failure.error), failure.feed)
        wire.expect("POST", "$path/refresh")
        wire.reply(JSONObject().put("ok", true))
        api.delete(cached.id)
        wire.expect("DELETE", path)
    }

    @Test fun onlyExplicitMarksWriteAndTheDetailContainsPlainParagraphs() = runBlocking {
        val wire = FixtureGateway()
        val api = RssApi(wire, 1)
        val fid = feed.getString("id")
        val eid = entry.getString("id")
        val path = "/api/rss/meter%20%2B%204/entries"
        val result = JSONObject().put("feed", feed)
        wire.reply(result.put("items", JSONArray().put(entry)).put("next_offset", JSONObject.NULL))
        val (_, page) = api.entries(fid, 29, true)
        assertNull(page.nextOffset)
        assertEquals(eid, page.items.single().id)
        wire.expect("GET", "$path?offset=29&limit=30&unread=1")
        wire.reply(JSONObject().put("error", "Bulletin removed"), 404)
        assertEquals("Bulletin removed", runCatching { api.article(fid, eid) }.exceptionOrNull()?.message)
        wire.expect("GET", "$path/gauge%235")

        wire.reply(result.put("entry", JSONObject(entry.toString()).put("text", body)))
        val article = api.article(fid, eid)
        assertEquals(body, article.text)
        assertEquals(page.items.single(), article.entry)
        wire.expect("GET", "$path/gauge%235")
        for (read in listOf(true, false)) {
            wire.reply(result.put("entry", entry.put("read", read)))
            assertEquals(read, api.mark(fid, eid, read).second.read)
            wire.expect("POST", "$path/gauge%235/read", JSONObject().put("read", read))
        }
    }

    @Test fun unreadPageBoundaryFollowsConfirmedReadChangesAndTheirReversals() {
        val all = (1..32).map { RssEntry("pump-$it", "Pump inspection $it", "", "", "", false) }
        val initial = RssPage(all.take(30), 30)
        val index = 24
        val read = all[index].copy(read = true)
        val updated = initial.update(read, unreadOnly = true, openedIndex = index)
        assertEquals(29, updated.nextOffset)
        assertEquals(updated, updated.update(read, unreadOnly = true, openedIndex = index))
        assertEquals(initial, updated.update(all[index], unreadOnly = true, openedIndex = index))
        val eligible = all.filterNot { it.id == read.id }
        val last = updated.append(RssPage(eligible.drop(updated.nextOffset!!), null))
        assertEquals(eligible, last.items)
        assertNull(last.nextOffset)
        val unfiltered = initial.update(read, unreadOnly = false, openedIndex = index)
        assertEquals(30, unfiltered.nextOffset)
        assertTrue(unfiltered.items[index].read)
    }

    @Test fun timestampsUseReaderLocaleAndZoneAndAvoidDuplicateChecks() {
        val zone = TimeZone.getTimeZone("GMT+08:00")
        val row = RssFeed("station", "", "Engineering bulletin", 0, 0, "1970-01-01T20:30:00Z",
            "1970-01-01T20:30:00.123456+00:00", "")
        for (locale in listOf(Locale.CHINA, Locale.US)) {
            val dates = RssDates(locale, zone)
            val localDay = DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT, locale)
                .apply { timeZone = zone }.format(Date(73_800_000L))
            val updated = dates.label(row.updatedAt)
            assertEquals(localDay, updated)
            assertEquals("", dates.lastCheck(row, updated))
            assertEquals(localDay, dates.lastCheck(row.copy(error = "Gauge bulletin unavailable"), updated))
            assertNotEquals("", dates.lastCheck(row.copy(lastChecked = "1970-01-02T05:00:00Z"), updated))
            assertEquals("", dates.label(""))
            assertEquals("", dates.label("invalid"))
        }
    }

    @Test fun longBulletinKeepsParagraphsAndSupplementaryCharactersIntact() {
        val report = body + "\n\n" + "A".repeat(4095) + "🔧" + "B".repeat(6000)
        val blocks = rssTextBlocks(report)
        assertEquals(report, blocks.joinToString(""))
        assertTrue(blocks.all { it.length <= 4096 && !it.last().isHighSurrogate() })
        assertEquals(listOf(body), rssTextBlocks(body))
    }

    @Test fun originalActionAcceptsAbsoluteWebLinksWithoutUserInfo() {
        for (scheme in listOf("http", "https")) {
            val link = "$scheme://engineering.invalid:8080/pump%20station?team=ops@example.invalid#test"
            assertEquals(link, rssOriginalUrl(link))
        }
        for (link in listOf("", "/pump-test", "//engineering.invalid/test", "https:///report",
            "javascript:void(0)", "file:///report", "content://engineering/report", "intent://engineering/report",
            "https://@engineering.invalid/report", "https://user@engineering.invalid/report",
            "https://user:password@engineering.invalid/report", "https://engineering.invalid:bad/report")) {
            assertNull(link, rssOriginalUrl(link))
        }
    }
}
