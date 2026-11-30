package com.webnovel.mobile

import androidx.lifecycle.SavedStateHandle
import java.net.InetAddress
import java.net.ServerSocket
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.NonCancellable
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class RssIssueTest {
    private val draft = RssIssueDraft(title = "  Metrology + QA  ", feeds = listOf("gauge & A", "lab#2"))
    private val sources = listOf(RssIssueSource("gauge & A", "Pressure laboratory", 2), RssIssueSource("lab#2", "Calibration", 1))
    private val preview = RssIssuePreview("Metrology + QA", 3, "b".repeat(64), sources)

    @Test fun queryKeepsFeedSequenceAndUsesIdenticalRulesForPreviewAndRevisionBoundExport() {
        val base = "feed=gauge%20%26%20A&feed=lab%232&title=Metrology%20%2B%20QA"
        assertEquals("/api/rss/issue/preview?$base&unread=0&order=feed&per_feed=20", draft.previewPath())
        for (order in RssIssueOrder.entries) {
            val rules = draft.copy(order = order, unread = true, since = "2024-02-29", until = "2024-02-29", limit = "1")
            val query = "$base&unread=1&order=${order.value}&per_feed=1&since=2024-02-29&until=2024-02-29"
            assertEquals("/api/rss/issue/preview?$query", rules.previewPath())
            assertEquals("/api/rss/issue.epub?$query&revision=rev%2B%2F", rules.exportPath("rev+/"))
        }
        assertThrows(IllegalArgumentException::class.java) { draft.exportPath("  ") }
    }

    @Test fun validatesCalendarDaysLimitsUnicodeNamesAndFeedSelectionBoundaries() {
        for (rules in listOf(draft.copy(feeds = emptyList()), draft.copy(feeds = (1..33).map(Int::toString)),
            draft.copy(feeds = listOf("gauge", "gauge")), draft.copy(title = "  "), draft.copy(title = "🔧".repeat(101)),
            draft.copy(title = "Pump\nstation"), draft.copy(since = "2026-02-29"), draft.copy(until = "2023-11-31"),
            draft.copy(since = "2026-1-01"), draft.copy(since = "0000-12-25"), draft.copy(until = "2026-01-01Z"),
            draft.copy(since = "2026-05-27", until = "2026-05-26"))) {
            assertNotNull(rules.validationError())
            assertThrows(IllegalArgumentException::class.java) { rules.previewPath() }
        }
        for (limit in listOf("", "+1", "0", "101", "1.5", "1000", "0010")) {
            assertNotNull(draft.copy(limit = limit).validationError())
        }
        for (rules in listOf(draft.copy(feeds = (1..32).map(Int::toString)), draft.copy(title = "🔧".repeat(100)),
            draft.copy(since = "0001-01-01", until = "1582-10-10"), draft.copy(until = "2024-02-29", limit = "100"))) {
            assertNull(rules.validationError())
        }
        val longName = "A".repeat(79) + "🔧"
        assertEquals("A".repeat(79), Export.safeFileName(longName, "Calibration"))
    }

    private suspend fun localPreview(code: Int, response: JSONObject): Result<RssIssuePreview> = coroutineScope {
        ServerSocket(0, 1, InetAddress.getByName("127.0.0.1")).use { server ->
            server.soTimeout = 5000
            val reply = async(Dispatchers.IO) {
                server.accept().use { socket ->
                    socket.soTimeout = 5000
                    val reader = socket.getInputStream().bufferedReader()
                    assertEquals("GET ${draft.previewPath()} HTTP/1.1", reader.readLine())
                    val headers = generateSequence { reader.readLine() }.takeWhile { it.isNotEmpty() }.toList()
                    assertTrue(headers.any { it.equals("X-Mobile-Token: fixture-session", ignoreCase = true) })
                    val body = response.toString().toByteArray(Charsets.UTF_8)
                    val header = "HTTP/1.1 $code Fixture\r\nContent-Length: ${body.size}\r\nConnection: close\r\n\r\n"
                    socket.getOutputStream().use { stream ->
                        stream.write(header.toByteArray(Charsets.US_ASCII))
                        stream.write(body)
                    }
                }
            }
            val ep = EngineEndpoint("offline-fixture", server.localPort, "fixture-session")
            val result = runCatching { previewRssIssue(ep, draft) }
            reply.await()
            result
        }
    }

    @Test fun authenticatedLoopbackPreviewKeepsSampleOrderAndLabelsAndAcceptsOlderOrEmptyResults() = runBlocking {
        val rows = JSONArray(sources.map { JSONObject().put("id", it.id).put("title", it.title).put("count", it.count) })
        val data = JSONObject().put("title", preview.title).put("total", 3).put("revision", preview.revision).put("sources", rows)
        assertEquals(preview, localPreview(200, data).getOrThrow())
        val sample = listOf("lab#2" to "Bridge calibration", "gauge & A" to "Pump baseline")
        data.put("sample", JSONArray(sample.mapIndexed { i, (id, title) ->
            JSONObject().put("feed", id).put("id", "entry-$i").put("title", title).put("published", "")
        }))
        assertEquals(listOf(RssIssueSample("Bridge calibration", "Calibration"),
            RssIssueSample("Pump baseline", "Pressure laboratory")), localPreview(200, data).getOrThrow().sample)
        for (i in sources.indices) rows.getJSONObject(i).put("count", 0)
        data.put("total", 0).put("sample", JSONArray())
        assertEquals(0, localPreview(200, data).getOrThrow().total)
        for (code in listOf(400, 404, 422)) {
            val failure = localPreview(code, JSONObject()).exceptionOrNull()
            assertEquals(code, (failure as ExportHttpException).code)
            assertEquals(rssIssueHttpMessage(code), failure.message)
        }
    }

    @Test fun everyEditDiscardsPreviousPreviewEvenIfEditedBackAndAnOldResponseArrivesLate() = runBlocking {
        val model = RssIssueBuilder(SavedStateHandle())
        model.edit(draft)
        for (changed in listOf(draft.copy(title = "Calibration manual"), draft.copy(feeds = draft.feeds.reversed()),
            draft.copy(since = "2026-10-03"), draft.copy(until = "2026-10-03"), draft.copy(limit = "5"),
            draft.copy(order = RssIssueOrder.Oldest), draft.copy(unread = true))) {
            model.loadPreview { preview }
            assertTrue(model.canSave)
            model.edit(changed)
            model.edit(draft)
            assertNull(model.preview)
            assertFalse(model.canSave)
        }
        val release = CompletableDeferred<Unit>()
        val old = launch(start = CoroutineStart.UNDISPATCHED) {
            model.loadPreview {
                withContext(NonCancellable) { release.await() }
                preview
            }
        }
        model.edit(draft.copy(unread = true))
        model.edit(draft)
        val fresh = preview.copy(revision = "c".repeat(64))
        model.loadPreview { fresh }
        release.complete(Unit)
        old.join()
        assertEquals(fresh, model.preview)
    }

    @Test fun emptyPreviewDisablesSaveAndPickerFreezesDraftUntilReturn() = runBlocking {
        val state = SavedStateHandle()
        val model = RssIssueBuilder(state)
        model.edit(draft)
        model.loadPreview { preview.copy(total = 0) }
        assertEquals(0, model.preview?.total)
        assertNull(model.beginPicker())
        model.loadPreview { preview }
        assertEquals("Metrology + QA.epub", model.beginPicker())
        model.edit(draft.copy(order = RssIssueOrder.Newest))
        assertEquals(draft, model.draft)
        assertNull(model.beginPicker())
        val restored = RssIssueBuilder(state)
        assertEquals(draft, restored.draft)
        assertTrue(restored.locked)
        assertEquals(preview.revision, state["pickerRevision"])
        restored.pickerUnavailable()
        assertFalse(restored.locked)
        assertFalse(state.contains("pickerRevision"))
        restored.loadPreview { throw ExportHttpException(404, "") }
        assertTrue(restored.missingFeed)
        assertEquals(rssIssueHttpMessage(404), restored.error)
        restored.leave()
        assertFalse(restored.missingFeed)
        assertTrue(restored.draft.feeds.isEmpty())
    }

    @Test fun pickerReturnUsesTheConfirmedRevisionOnceAndConflictRequiresANewPreview() = runBlocking {
        val model = RssIssueBuilder(SavedStateHandle())
        model.edit(draft)
        model.loadPreview { preview }
        model.beginPicker()
        model.exportPickedIssue { path ->
            assertEquals(draft.exportPath(preview.revision), path)
            throw ExportHttpException(409, "fixture")
        }
        assertFalse(model.canSave)
        assertEquals(rssIssueHttpMessage(409), model.error)
        assertNull(model.beginPicker())
        val revised = preview.copy(revision = "c".repeat(64))
        model.loadPreview { revised }
        model.beginPicker()
        model.exportPickedIssue { path ->
            assertEquals(draft.exportPath(revised.revision), path)
            ExportResult(512L, null)
        }
        assertTrue(model.notice.contains("已保存"))
        model.exportPickedIssue { throw AssertionError("Unexpected duplicate export") }
    }
}
