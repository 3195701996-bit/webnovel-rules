package com.webnovel.mobile

import java.net.URLDecoder
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class EditionLinksTest {
    private val title = "港区测量手册"
    private val local = EditionRef("novel", "survey-print", title)
    private val online = EditionRef("novel", "survey-digital", title, "专业出版社",
        "https://press.invalid/测量?图幅=4+6&卷=2")
    private val localManga = EditionRef("manga", "atlas", "港区测绘图志", "hydrography", local = true)
    private val onlineManga = localManga.copy(source = "archive", local = false)

    private class Gateway : MangaSearchGateway {
        val calls = mutableListOf<String>()
        val posts = mutableListOf<JSONObject>()
        val replies = ArrayDeque<HttpText>()
        override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
            calls.add("GET $path")
            return replies.removeFirst()
        }
        override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
            calls.add("POST $path")
            posts.add(JSONObject(requireNotNull(json)))
            return replies.removeFirst()
        }
        override suspend fun streamEvents(port: Int, path: String, readTimeoutMs: Int, onEvent: (JSONObject) -> Unit): Int =
            error("Unexpected event stream")
    }

    private fun row(ref: EditionRef, current: Boolean, preferred: Boolean = false) =
        ref.json().put("label", "").put("owned", false).put("preferred", preferred).put("current", current)

    private fun group(revision: String, vararg rows: JSONObject) = HttpText(200,
        JSONObject().put("revision", revision).put("editions", JSONArray(rows.toList())).toString())

    @Test fun flatQueryRoundTripsRoutesWithNoMetadataOrProgress() {
        for (ref in listOf(local, online, online.copy(key = ""), localManga, onlineManga)) {
            val parts = ref.path().split("?", limit = 2)
            assertEquals("/api/edition-links", parts.first())
            val fields = parts.last().split("&").associate { pair ->
                val (key, value) = pair.split("=", limit = 2)
                key to URLDecoder.decode(value, "UTF-8")
            }
            val expected = ref.json().toMap().mapValues { if (it.key == "local") "1" else it.value.toString() }
            assertEquals(expected, fields)
            assertEquals(ref.json().toMap(), EditionRef.from(ref.json().put("pct", 78).put("cached", true)).json().toMap())
        }
        assertEquals(setOf("kind", "key", "title"), local.json().keySet())
        assertFalse(online.json().has("local"))
        assertEquals(true, localManga.json().get("local"))
    }

    @Test fun downloadedNovelUsesItsDiskKeyForImportsAndRestoredOnlineBooks() {
        val data = JSONObject().put("key", local.key).put("name", title)
            .put("chapters", JSONArray()).put("local_import", true).put("source_uid", "local").put("book_url", "urn:webnovel:local:survey")
        val detail = EngineData.bookDetail(data.toString())!!
        assertEquals(local, detail.editionRef(local.key))
        assertEquals(local, detail.copy(localImport = false, sourceUid = online.source, bookUrl = online.url)
            .editionRef(local.key))
    }

    @Test fun titleDoesNotDetermineIdentityAndCatalogModeDoesNotCreateAnotherCopy() {
        assertFalse(local.sameEdition(online))
        assertTrue(online.copy(key = "").sameEdition(online))
        assertFalse(online.copy(key = "", source = "另一家出版社").sameEdition(online))
        assertFalse(localManga.sameEdition(onlineManga))
        val alias = localManga.copy(source = "copymanga")
        assertTrue(alias.sameEdition(alias.copy(source = "copymanga_web", local = false)))
        assertFalse(local.sameEdition(localManga.copy(key = local.key)))
    }

    @Test fun eachRowOpensItsOwnNormalDetailRegardlessOfThePreferredCopy() {
        val opened = mutableListOf<Dest>()
        val previews = mutableListOf<EditionRef>()
        fun open(ref: EditionRef, cached: Boolean = false, preferred: Boolean = false) {
            EditionMember(ref.copy(cached = cached), "校订本", false, preferred, current = false)
                .work.openDetail(opened::add) { previews.add(EditionRef.from(it)) }
        }
        open(local, cached = true)
        open(online, cached = true)
        open(online, preferred = true)
        open(localManga)
        open(onlineManga)
        open(EditionRef.from(onlineManga.copy(source = "local_cbz").json()))
        assertEquals(listOf(Dest.Detail(local.key), Dest.Detail(online.key),
            Dest.MangaDetail(localManga.source, localManga.key, true),
            Dest.MangaDetail(onlineManga.source, onlineManga.key),
            Dest.MangaDetail("local_cbz", onlineManga.key, true)), opened)
        assertEquals(listOf(online), previews)
        val dest = Dest.EditionLinks(localManga.json().toString())
        assertEquals(dest, decodeDest(encodeDest(dest)))
    }

    @Test fun ambiguousImportsGetShortDistinctCaptionsOnlyWhileTheirVisibleNamesMatch() {
        val first = local.copy(key = "local_" + "abcd1234" + "a".repeat(56), cached = true)
        val second = first.copy(key = "local_" + "abcd1234" + "b".repeat(56))
        val third = first.copy(key = "local_" + "c".repeat(64))
        val cbz = localManga.copy(source = "local_cbz", key = "c".repeat(64))
        val sisterCbz = cbz.copy(key = "d".repeat(64))
        val refs = listOf(first, second, third, cbz, sisterCbz, online)
        val captions = editionCaptions(refs.associateWith { "" })
        assertEquals(refs.size, captions.values.toSet().size)
        assertEquals("本地书库 · #abcd1234-1", captions[first])
        assertEquals("本地书库 · #abcd1234-2", captions[second])
        for (copy in refs - online) {
            assertTrue(captions.getValue(copy).contains("#"))
            assertTrue(captions.getValue(copy).length < 25)
            assertFalse(captions.getValue(copy).contains(copy.key))
        }
        assertEquals("在线书源 · 专业出版社", captions[online])
        assertEquals(captions, editionCaptions(refs.reversed().associateWith { "" }))
        assertEquals(mapOf(first to "本地书库", second to "本地书库"),
            editionCaptions(mapOf(first to "馆藏校订本", second to "")))
        assertEquals("未命名小说", first.copy(title = first.key).displayTitle)
        assertEquals("未命名漫画", cbz.copy(title = cbz.key).displayTitle)
        assertEquals("在线书源 · press.invalid", online.copy(source = online.url).routeLabel)
        assertEquals("本地书库 · 专业出版社", online.copy(cached = true).routeLabel)
    }

    @Test fun removedLocalFileRemainsEditableButCannotOpenOrFallBackToOnline() = runBlocking {
        val gateway = Gateway()
        val api = EditionApi(gateway, 1)
        val missing = row(local, true).put("cached", false)
        gateway.replies.add(group("r", missing))
        val member = api.group(local).editions.single()
        assertFalse(member.work.canOpen)
        assertEquals("本地文件不可用", member.work.routeLabel)
        member.work.openDetail({ fail("opened a missing disk key") }, { fail("unexpected source preview") })
        gateway.replies.add(group("new-r", missing.put("owned", true)))
        val saved = api.change(local, member, "r", EditionChange.Own(true))
        assertTrue(saved.editions.single().owned)
        assertEquals(local.json().toMap(), gateway.posts.single().getJSONObject("work").toMap())
        assertFalse(saved.editions.single().work.canOpen)
        assertTrue(EditionRef.from(row(local, true)).canOpen)
    }

    @Test fun linkUsesSelectedCandidateRevisionAndRetainsServersPreferredEdition() = runBlocking {
        val gateway = Gateway()
        val api = EditionApi(gateway, 1)
        gateway.replies.add(group("anchor-r", row(local, true, preferred = true)))
        gateway.replies.add(group("candidate-r", row(online, true, preferred = true)))
        gateway.replies.add(group("merged-r", row(local, true, preferred = true), row(online, false)))
        val anchor = api.group(local)
        val candidate = api.group(online)
        val merged = api.change(local, anchor.editions.single(), anchor.revision,
            EditionChange.Link(online, candidate.revision))
        assertEquals(listOf("GET ${local.path()}", "GET ${online.path()}", "POST /api/edition-links"), gateway.calls)
        assertEquals(mapOf("action" to "link", "work" to local.json().toMap(), "revision" to "anchor-r",
            "other" to online.json().toMap(), "other_revision" to "candidate-r"), gateway.posts.single().toMap())
        assertEquals(local, merged.editions.single { it.preferred }.work)
        assertEquals("merged-r", merged.revision)
    }

    @Test fun memberEditsTargetItsReferenceThenReloadTheOriginalAnchorEvenAfterUnlink() = runBlocking {
        val gateway = Gateway()
        val api = EditionApi(gateway, 1)
        val other = EditionMember(online, "", false, false, false)
        for ((operation, fields) in listOf(
            EditionChange.Own(true) to mapOf("action" to "own", "owned" to true),
            EditionChange.Own(false) to mapOf("action" to "own", "owned" to false),
            EditionChange.Label("校订本") to mapOf("action" to "label", "label" to "校订本"),
            EditionChange.Label("") to mapOf("action" to "label", "label" to ""),
            EditionChange.Prefer to mapOf("action" to "prefer"),
            EditionChange.ClearPreferred to mapOf("action" to "clear_preferred"),
            EditionChange.Unlink to mapOf("action" to "unlink"),
        )) {
            gateway.calls.clear()
            gateway.replies.add(group("other-r", row(online, true)))
            gateway.replies.add(group("refreshed-r", row(local, true)))
            val result = api.change(local, other, "r", operation)
            assertEquals(fields + mapOf("work" to online.json().toMap(), "revision" to "r"), gateway.posts.last().toMap())
            assertEquals(listOf("POST /api/edition-links", "GET ${local.path()}"), gateway.calls)
            assertEquals(local, result.editions.single { it.current }.work)
            assertEquals("refreshed-r", result.revision)
        }
    }

    @Test fun staleWriteIsNeverReplayedAndCrossMediumLinkNeverPosts() {
        val gateway = Gateway()
        val api = EditionApi(gateway, 1)
        gateway.replies.add(group("0", row(local, true)))
        val member = runBlocking { api.group(local).editions.single() }
        assertThrows(IllegalArgumentException::class.java) {
            runBlocking { api.change(local, member, "0", EditionChange.Link(localManga, "0")) }
        }
        gateway.replies.add(HttpText(409, "{}"))
        assertThrows(EditionConflict::class.java) {
            runBlocking { api.change(local, member, "0", EditionChange.Link(online, "0")) }
        }
        assertEquals(listOf("GET ${local.path()}", "POST /api/edition-links"), gateway.calls)
    }
}
