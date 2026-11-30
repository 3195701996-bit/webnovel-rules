package com.webnovel.mobile

import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class ContentAdvisoriesTest {
    private val survey = "Hydrography"
    private val url = "https://catalog.example/editions/harbour"
    private fun topic(origin: String, label: String) = JSONObject().put("origin", origin).put("topic", label)
    private fun novelSource(source: String) = JSONObject().put("source_uid", source).put("book_url", url)
    private fun book(vararg fields: Pair<String, Any>) = JSONObject().put("key", "survey-record")
        .put("name", "港口测量记录").put("chapters", JSONArray()).apply { fields.forEach { put(it.first, it.second) } }
    private fun result(status: String, matches: JSONArray = JSONArray(), personal: List<String> = emptyList()) =
        JSONObject().put("status", status).put("matches", matches).put("personal", JSONArray(personal))

    @Test fun groupedSearchKeepsEditionEvidenceThroughPreviewAndDownload() {
        val a = novelSource("survey-office").put("content_topics", JSONArray().put(topic("publisher", survey)))
        val b = novelSource("records-office").put("tags", JSONArray().put("Records"))
        val group = JSONObject().put("name", "沿海水文报告").put("tags", JSONArray().put("Group tag"))
            .put("sources", JSONArray().put(a).put(b).put(novelSource("engineering-office")))
        val body = JSONObject().put("groups", JSONArray().put(group))
        val parsed = EngineData.novelSearch(body.toString()).first.single()
        val editions = parsed.sources.map { it.advisoryWork()!! }
        assertEquals(listOf(listOf(ContentTopic("publisher", survey)), listOf(ContentTopic("source", "Records")),
            emptyList<ContentTopic>()), editions.map { it.evidence })
        assertEquals(3, editions.map { it.edition }.distinct().size)
        assertEquals(editions, parsed.sources.map { parsed.shelfVersion(it).item.shelfAdvisoryWork() })
        val saved = EngineData.bookDetail(book("source_uid" to "survey-office", "book_url" to url,
            "content_topics" to a.getJSONArray("content_topics")).toString())!!.advisoryWork()
        val onlineShelf = JSONObject().put("kind", "novel").put("source", "survey-office")
            .put("key", "survey-record").put("url", url)
        assertEquals(editions.first(), saved)
        assertEquals(saved!!.edition, onlineShelf.shelfAdvisoryWork()!!.edition)
        val local = EngineData.bookDetail(book("local_import" to true, "book_url" to url).toString())!!.advisoryWork()
        assertEquals(AdvisoryEdition("novel", "local", "survey-record"), local!!.edition)
        assertNull(EngineData.bookDetail(book("source_uid" to "survey-office").toString())!!.advisoryWork())
    }

    @Test fun categoryUsesOnlyWorkMetadataAndHonorsExplicitEmptyEvidence() {
        val surveyBook = novelSource("survey-office").put("name", "水文测量").put("last_chapter", survey)
        val withTags = JSONObject(surveyBook.toString()).put("tags", "港务、Hydrography")
        val empty = JSONObject(withTags.toString()).put("content_topics", JSONArray())
        val body = JSONObject().put("category", survey).put("books", JSONArray().put(surveyBook).put(withTags).put(empty))
        val evidence = EngineData.exploreBooks(body.toString()).map { it.advisoryWork()!!.evidence }
        assertEquals(listOf(emptyList(), listOf(ContentTopic("source", "港务"), ContentTopic("source", survey)),
            emptyList()), evidence)
    }

    @Test fun mangaSearchCategoryAndDetailPreserveOriginsAndComicIdentity() {
        val a = JSONObject().put("source", "mangadex").put("id", "atlas")
            .put("tags", JSONArray().put(survey)).put("title", "港务图志")
        val one = JSONObject(a.toString()).put("sources", JSONArray().put(JSONObject().put("source", "mangadex").put("id", "atlas")))
        val two = JSONObject(a.toString()).put("sources", JSONArray()
            .put(JSONObject().put("source", "mangadex").put("id", "supplement"))
            .put(JSONObject().put("source", "press").put("id", "atlas").put("content_topics", JSONArray().put(topic("publisher", "Archives")))))
        val hits = EngineData.mangaSearch(JSONObject().put("results", JSONArray().put(a).put(one).put(two)).toString()).first
        val works = hits.map { it.advisoryWork()!! }
        assertEquals(listOf(ContentTopic("community", survey)), works[0].evidence)
        assertEquals(works[0], works[1])
        assertTrue(works[2].evidence.isEmpty())
        assertEquals(listOf(ContentTopic("publisher", "Archives")), works[3].evidence)
        val localCatalog = JSONObject(a.toString()).put("id", "transport-internal").put("comic_id", "atlas")
            .put("local_only", true).put("chapters", JSONArray())
        assertEquals(works[0], EngineData.mangaDetail(localCatalog.toString())!!.advisoryWork())
        assertNotEquals(works[0].edition, works[3].edition)
        assertTrue(mangaSourceTopics("ykmh", listOf("测绘员")).isEmpty())
    }

    @Test fun malformedSiteMetadataIsFilteredBeforeBatching() {
        val astral = "🌐".repeat(80)
        val evidence = JSONArray().put(42).put(topic("personal", survey)).put(topic("invented", survey))
            .put(topic("publisher", astral + "x")).put(topic("source", "map\u0000room"))
            .put(topic("source", "\ud800")).put(topic("publisher", astral))
        repeat(160) { evidence.put(topic("community", "港区 $it")) }
        val parsed = explicitTopics(JSONObject().put("content_topics", evidence))!!
        assertEquals(128, parsed.size)
        assertEquals(ContentTopic("publisher", astral), parsed.first())
        assertEquals(ContentTopic("community", "港区 126"), parsed.last())
        assertEquals(listOf(ContentTopic("source", astral)), sourceTopics(listOf(" ", astral + "x", astral, astral)))
        assertEquals(emptyList<ContentTopic>(), explicitTopics(JSONObject().put("content_topics", "malformed")))
    }

    @Test fun fetchedDetailSupersedesSearchIncludingExplicitEmpty() {
        val initial = AdvisoryWork(AdvisoryEdition("novel", "survey-office", url), listOf(ContentTopic("source", survey)))
        val detail = JSONObject().put("content_topics", JSONArray().put(topic("publisher", "Archives")))
        assertEquals(listOf(ContentTopic("publisher", "Archives")), initial.withDetail(detail).evidence)
        assertTrue(initial.withDetail(JSONObject().put("content_topics", JSONArray()).put("tags", survey)).evidence.isEmpty())
        assertEquals(initial, initial.withDetail(JSONObject().put("intro", "Archives")))
        assertEquals(listOf(ContentTopic("source", "Archives")), initial.withDetail(JSONObject().put("genre", "Archives")).evidence)
        val shelf = JSONObject().put("kind", "manga").put("source", "press").put("key", "atlas").put("tags", "Archives")
        assertTrue(shelf.shelfAdvisoryWork()!!.evidence.isEmpty())
    }

    @Test fun editorLimitsCountUnicodeCharactersAndPreserveOriginalLabels() {
        val astral = "🌐".repeat(80)
        assertEquals(listOf(astral, survey, "港务, 档案"), editorTopics("$astral\n  $survey  \n$survey\n港务, 档案"))
        assertTrue(editorTopics(" \n ").isEmpty())
        assertEquals(64, editorTopics((1..64).joinToString("\n")).size)
        assertThrows(IllegalArgumentException::class.java) { editorTopics((1..65).joinToString("\n")) }
        assertThrows(IllegalArgumentException::class.java) { editorTopics(astral + "x") }
        assertThrows(IllegalArgumentException::class.java) { editorTopics("Port\tOffice") }
    }

    private class LocalApi : MangaSearchGateway {
        val posts = mutableListOf<JSONObject>()
        val puts = mutableListOf<Pair<String, JSONObject>>()
        var putReply = HttpText(200, """{"topics":[]}""")
        var evaluateReply: (JSONArray) -> JSONObject = { error("Unexpected evaluation") }

        override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
            assertTrue(auth)
            assertEquals("/api/content-advisories/preferences", path)
            return HttpText(200, """{"topics":["Hydrography"]}""")
        }
        override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
            assertTrue(auth)
            assertEquals("/api/content-advisories/evaluate", path)
            val payload = JSONObject(json!!)
            posts += payload
            return HttpText(200, evaluateReply(payload.getJSONArray("works")).toString())
        }
        override suspend fun httpPut(port: Int, path: String, json: String, auth: Boolean): HttpText {
            assertTrue(auth)
            puts += path to JSONObject(json)
            return putReply
        }
        override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int, onEvent: (JSONObject) -> Unit) =
            error("No source request is required")
    }

    @Test fun shelfSearchBatchesExplicitEvidenceForTheDisplayedEditions() = runBlocking {
        val page = JSONObject("""{
            "page":1,"pages":1,"total":5,"entries":[
              {"kind":"novel","title":"港务交接记录","key":"west-copy","source":"west","url":"$url","cached":true,
               "tags":["私人书架分类"],"content_topics":[{"origin":"source","topic":"$survey"}]},
              {"kind":"novel","title":"港务交接记录","key":"east-copy","source":"east","url":"$url","cached":true,
               "tags":["$survey"]},
              {"kind":"novel","title":"测量手册","key":"local-manual","cached":true,"tags":["私人书架分类"],
               "content_topics":[{"origin":"publisher","topic":"$survey"}]},
              {"kind":"manga","title":"港务图册","key":"atlas","source":"mangadex","local":true,
               "content_topics":[{"origin":"community","topic":"$survey"}]},
              {"kind":"manga","title":"港务图册","key":"atlas","source":"local_cbz","local":true,
               "tags":["$survey"],"content_topics":[]}
            ]}""")
        val rows = shelfSearchRows(page)
        val expected = listOf(
            AdvisoryEdition("novel", "west", url), AdvisoryEdition("novel", "east", url),
            AdvisoryEdition("novel", "local", "local-manual"),
            AdvisoryEdition("manga", "mangadex", "atlas"), AdvisoryEdition("manga", "local_cbz", "atlas"),
        )
        val works = rows.map { requireNotNull(it.work) }
        assertEquals(expected, works.map { it.edition })
        assertEquals(listOf("west · $url", "east · $url", "", "mangadex · atlas", "local_cbz · atlas"),
            rows.map { it.editionLabel })

        val gateway = LocalApi()
        gateway.evaluateReply = { batch ->
            val origins = listOf("source", null, "publisher", "community", null)
            val results = JSONArray()
            assertEquals(expected.size, batch.length())
            for (i in expected.indices) {
                val row = batch.getJSONObject(i)
                assertEquals(expected[i], AdvisoryEdition(row.getString("kind"), row.getString("source"), row.getString("id")))
                val evidence = row.getJSONArray("evidence")
                val origin = origins[i]
                if (origin == null) {
                    assertEquals(0, evidence.length())
                    results.put(result("unknown"))
                } else {
                    assertEquals(1, evidence.length())
                    assertEquals(origin, evidence.getJSONObject(0).getString("origin"))
                    assertEquals(survey, evidence.getJSONObject(0).getString("topic"))
                    results.put(result("matched", JSONArray().put(JSONObject().put("topic", survey)
                        .put("origins", JSONArray().put(origin)))))
                }
            }
            JSONObject().put("enabled", true).put("results", results)
        }
        val readings = AdvisoryApi(gateway, 7890).evaluate(works)
        assertEquals(listOf("matched", "unknown", "matched", "matched", "unknown"), works.map { readings.getValue(it).status })
        assertEquals(1, gateway.posts.size)
    }

    @Test fun shelfSearchRejectsMalformedOrPartialEditionLocators() {
        val base = JSONObject().put("kind", "novel").put("title", "港务记录").put("key", "saved-edition")
        fun novel() = JSONObject(base.toString())
        assertNull(novel().put("url", url).shelfAdvisoryWork())
        assertNull(novel().put("source", JSONObject.NULL).shelfAdvisoryWork())
        assertNull(novel().put("source", "west").put("url", 123).shelfAdvisoryWork())
        assertNull(novel().put("source", "west").shelfAdvisoryWork())
        assertNull(novel().put("kind", "manga").put("source", "mangadex").put("key", JSONObject.NULL).shelfAdvisoryWork())
        assertNull(novel().put("kind", "manga").put("key", "atlas").shelfAdvisoryWork())
    }

    @Test fun orderedBatchesReturnOnlyTheirOwnResultsAndRenderEveryOrigin() = runBlocking {
        val gateway = LocalApi()
        val works = (1..401).map { AdvisoryWork(AdvisoryEdition("manga", "press", "atlas-$it"),
            listOf(ContentTopic("publisher", survey))) }
        gateway.evaluateReply = { batch ->
            val rows = JSONArray()
            for (i in 0 until batch.length()) {
                val work = batch.getJSONObject(i)
                val match = JSONObject().put("topic", work.getString("id"))
                    .put("origins", JSONArray(listOf("source", "publisher", "community", "personal")))
                assertEquals(survey, work.getJSONArray("evidence").getJSONObject(0).getString("topic"))
                rows.put(result("matched", JSONArray().put(match)))
            }
            JSONObject().put("enabled", true).put("results", rows)
        }
        val results = AdvisoryApi(gateway, 7890).evaluate(works + works.first())
        assertEquals(listOf(200, 200, 1), gateway.posts.map { it.getJSONArray("works").length() })
        works.forEach {
            assertEquals("题材提示 · ${it.edition.id}（来源分类、出版资料、读者标注、个人备注）", results.getValue(it).label())
        }
    }

    @Test fun malformedEvidenceDoesNotBreakOtherRowsInTheRequest() = runBlocking {
        val gateway = LocalApi()
        val a = AdvisoryWork(AdvisoryEdition("manga", "press", "atlas"), listOf(
            ContentTopic("personal", survey), ContentTopic("source", "x".repeat(81)), ContentTopic("community", "Harbour")))
        val b = a.copy(edition = a.edition.copy(id = "atlas-2"), evidence = listOf(ContentTopic("source", "Archives")))
        gateway.evaluateReply = { batch ->
            assertEquals(2, batch.length())
            val clean = batch.getJSONObject(0).getJSONArray("evidence")
            assertEquals(1, clean.length())
            assertEquals("Harbour", clean.getJSONObject(0).getString("topic"))
            assertEquals("Archives", batch.getJSONObject(1).getJSONArray("evidence").getJSONObject(0).getString("topic"))
            JSONObject().put("enabled", true).put("results", JSONArray().put(result("unmatched")).put(result("unmatched")))
        }
        assertEquals(2, AdvisoryApi(gateway, 7890).evaluate(listOf(a, b)).size)
        assertEquals(1, gateway.posts.size)
    }

    @Test fun disabledEditorRetainsPersonalAndIncompleteResponsesFailClosed() = runBlocking {
        val gateway = LocalApi()
        val api = AdvisoryApi(gateway, 7890)
        val work = AdvisoryWork(AdvisoryEdition("novel", "local", "press-record"), emptyList())
        gateway.evaluateReply = { JSONObject().put("enabled", false)
            .put("results", JSONArray().put(result("off", personal = listOf(survey)))) }
        val off = api.evaluate(listOf(work)).getValue(work)
        assertNull(off.label())
        assertEquals(listOf(survey), off.personal)
        assertEquals("题材提示 · 资料不足，无法判断", AdvisoryResult("unknown", emptyList(), emptyList()).label())
        assertEquals("题材提示 · 现有资料未命中", AdvisoryResult("unmatched", emptyList(), emptyList()).label())
        gateway.evaluateReply = { JSONObject().put("enabled", true).put("results", JSONArray()) }
        assertTrue(runCatching { api.evaluate(listOf(work)) }.isFailure)
        gateway.evaluateReply = { JSONObject().put("enabled", true).put("results", JSONArray().put(result("matched"))) }
        assertTrue(runCatching { api.evaluate(listOf(work)) }.isFailure)
    }

    @Test fun mountedDetailEvaluatesAgainWhenSeparateEditorSaves() = runBlocking {
        val gateway = LocalApi()
        val detail = AdvisoryApi(gateway, 7890)
        val editor = AdvisoryApi(gateway, 7890)
        val work = AdvisoryWork(AdvisoryEdition("novel", "local", "harbour-manual"), listOf(ContentTopic("publisher", survey)))
        gateway.evaluateReply = {
            val enabled = gateway.puts.isNotEmpty()
            val match = JSONObject().put("topic", survey).put("origins", JSONArray().put("publisher"))
            val row = if (enabled) result("matched", JSONArray().put(match)) else result("off")
            JSONObject().put("enabled", enabled).put("results", JSONArray().put(row))
        }
        val readings = AdvisoryReadings()
        val observer = launch { readings.observe(detail, listOf(work)) }
        suspend fun waitForStatus(status: String) = withTimeout(5000) {
            while (readings.results[work]?.status != status) delay(1)
        }
        try {
            waitForStatus("off")
            val before = detail.revisions.value
            editor.save(null, listOf(survey), emptyList())
            assertTrue(detail.revisions.value > before)
            waitForStatus("matched")
            assertEquals("题材提示 · $survey（出版资料）", readings.results.getValue(work).label())
            assertEquals(2, gateway.posts.size)
        } finally {
            observer.cancelAndJoin()
        }
    }

    @Test fun preferenceAndEditionWritesUsePreviousSnapshotAndExposeConflicts() = runBlocking {
        val gateway = LocalApi()
        val api = AdvisoryApi(gateway, 7890)
        assertEquals(listOf(survey), api.preferences())
        api.save(null, emptyList(), listOf(survey))
        val prefs = gateway.puts.single()
        assertEquals("/api/content-advisories/preferences", prefs.first)
        assertEquals(survey, prefs.second.getJSONArray("previous").getString(0))
        assertEquals(0, prefs.second.getJSONArray("topics").length())
        val edition = AdvisoryEdition("novel", "survey-office", url)
        gateway.putReply = HttpText(409, """{"error":"冲突","topics":["夜班"]}""")
        val conflict = runCatching { api.save(edition, listOf(survey), emptyList()) }.exceptionOrNull() as AdvisoryConflict
        assertEquals(listOf("夜班"), conflict.latest)
        val put = gateway.puts.last()
        assertEquals("/api/content-advisories/personal", put.first)
        assertEquals(edition.source, put.second.getString("source"))
        assertEquals(edition.id, put.second.getString("id"))
        assertEquals(2, gateway.puts.size)
    }
}
