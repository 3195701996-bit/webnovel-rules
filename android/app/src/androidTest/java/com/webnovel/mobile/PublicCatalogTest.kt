package com.webnovel.mobile

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PublicCatalogTest {
    private fun foregroundLiveCandidate() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        check(ctx.packageName.endsWith(".inboxqa"))
        // Long live-source tests represent foreground use. On the iQOO the normal
        // background start was ignored, while startActivitySync waited indefinitely.
        val launch = InstrumentationRegistry.getInstrumentation().uiAutomation.executeShellCommand(
            "am start -n ${ctx.packageName}/com.webnovel.mobile.MainActivity")
        val output = android.os.ParcelFileDescriptor.AutoCloseInputStream(launch)
            .bufferedReader().use { it.readText() }
        check(!output.contains("Error:")) { output }
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val end = android.os.SystemClock.elapsedRealtime() + 10_000
        while (automation.rootInActiveWindow?.packageName?.toString() != ctx.packageName &&
            android.os.SystemClock.elapsedRealtime() < end) Thread.sleep(100)
        check(automation.rootInActiveWindow?.packageName?.toString() == ctx.packageName) {
            "候选应用未进入前台，不能把后台等待计作来源耗时"
        }
        liveStep("候选应用已在前台")
    }

    private fun liveStep(stage: String) {
        InstrumentationRegistry.getInstrumentation().sendStatus(2, android.os.Bundle().apply {
            putString("stream", "\nPUBLIC_CATALOG " + stage + "\n")
        })
    }

    @OptIn(androidx.compose.ui.test.ExperimentalTestApi::class)
    @Test fun publicOpdsDownloadsAndReopens(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        foregroundLiveCandidate()
        val title = "Rinconete y Cortadillo"
        val author = "Miguel de Cervantes Saavedra"
        val epubUrl = "https://www.textos.info/miguel-de-cervantes-saavedra/rinconete-y-cortadillo/epub"
        val gateway = EngineGateway(ctx)
        try {
            check(gateway.connect() is EngineState.Ready)
            val ep = requireNotNull(gateway.currentEndpoint())
            suspend fun get(path: String): JSONObject {
                val res = gateway.httpText(ep.port, path)
                assertTrue("$path HTTP ${res.code}: ${res.body.take(200)}", res.ok)
                return JSONObject(res.body)
            }
            suspend fun post(action: String, data: JSONObject): JSONObject {
                val res = gateway.httpPost(ep.port, "/api/opds/$action", data.toString())
                assertTrue("$action HTTP ${res.code}: ${res.body.take(200)}", res.ok)
                return JSONObject(res.body)
            }
            fun JSONArray.rows() = (0 until length()).map(::getJSONObject)
            suspend fun localKeys() = get("/api/books").getJSONArray("books").rows()
                .filter { it.getBoolean("local_import") }.map { it.getString("key") }.toSet()

            val before = localKeys()
            androidx.compose.ui.test.runComposeUiTest {
                val actions = androidx.compose.ui.semantics.SemanticsActions
                val opened = mutableListOf<Dest>()
                setContent { OpdsCatalogButton(gateway, ep) { opened.add(it) } }
                fun waitForText(label: String, substring: Boolean = false) {
                    val match = androidx.compose.ui.test.hasText(label, substring = substring)
                    waitUntil(timeoutMillis = 60_000) { onAllNodes(match).fetchSemanticsNodes().isNotEmpty() }
                }
                fun click(label: String) {
                    waitForText(label)
                    val button = androidx.compose.ui.test.hasText(label) and androidx.compose.ui.test.hasClickAction()
                    val click = requireNotNull(onNode(button).fetchSemanticsNode().config[actions.OnClick].action)
                    runOnIdle { assertTrue(click()) }
                }
                click("在线书目")
                click("textos.info 西语书库")
                click("Textos más populares")
                waitForText("加入书架", substring = true)
                val list = onNode(androidx.compose.ui.test.SemanticsMatcher.keyIsDefined(actions.ScrollToIndex))
                val next = androidx.compose.ui.test.hasText("Página siguiente")
                // Exercise the same accessibility scroll action as a reader paging down the list.
                var scrolled = false
                waitUntil(timeoutMillis = 60_000) {
                    if (scrolled && onAllNodes(next).fetchSemanticsNodes().isNotEmpty()) return@waitUntil true
                    val viewport = list.fetchSemanticsNode()
                    val scroll = requireNotNull(viewport.config[actions.ScrollBy].action)
                    runOnIdle { assertTrue(scroll(0f, viewport.size.height * 0.85f)) }
                    waitForIdle()
                    runOnIdle { assertTrue("滚动不应打开或导入任何作品", opened.isEmpty()) }
                    scrolled = true
                    false
                }
                click("Página siguiente")
                waitForText("Textos más populares / página 2")
                runOnIdle { assertTrue("翻页不应打开或导入任何作品", opened.isEmpty()) }
            }
            foregroundLiveCandidate()
            assertEquals("浏览热门榜和翻页不能改变本地书库", before, localKeys())

            val root = post("browse", JSONObject().put("url", "https://www.textos.info/catalogo.atom"))
            val result = post("browse", JSONObject().put("url", root.getString("search")).put("query", "Rinconete"))
            val books = result.getJSONArray("sections").rows().flatMap { it.getJSONArray("books").rows() }
            val file = books.filter { it.getString("title") == title && it.getString("author") == author }
                .flatMap { it.getJSONArray("files").rows() }.singleOrNull {
                    it.getString("format") == "epub" && !it.getBoolean("sample") && it.getString("url") == epubUrl
                } ?: error("目录应唯一匹配 $author 的《$title》完整版 EPUB：$epubUrl")
            val choice = JSONObject().put("url", file.getString("url")).put("format", "epub").put("title", title)
            val key = post("import", choice).getString("key")
            val reopened = post("import", choice)
            assertEquals(key, reopened.getString("key"))
            assertEquals(false, reopened.getBoolean("created"))
            assertEquals(before + key, localKeys())

            val detail = get("/api/books/$key")
            assertTrue(detail.getBoolean("local_import"))
            assertEquals("epub", detail.getString("original_format"))
            assertEquals(title, detail.getString("name"))
            // The publisher's OPF lists the same creator twice.
            assertEquals(setOf(author), detail.getString("author").split('、').toSet())
            val chapters = detail.getJSONArray("chapters").rows()
            assertEquals(chapters.size, detail.getInt("done"))
            val story = chapters.single { it.getString("name") == title }
            assertTrue(story.getBoolean("downloaded"))
            val index = story.getInt("index")
            val content = get("/api/books/$key/chapter/$index").getString("content")
            assertTrue("应读到小说开篇和后文的纸牌场景", content.length > 10_000 &&
                content.contains("En la venta del Molinillo") && content.contains("veintiuna con los ya referidos naipes"))
            android.util.Log.i("CatalogAcceptance", "$author · $title · $epubUrl · chapter $index · ${content.length} characters")
        } finally {
            gateway.close()
        }
    }

    @Test fun publicCatalogDistinguishesSchoolEditionsFromTeacherManuals(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        val gateway = EngineGateway(ctx)
        try {
            check(gateway.connect() is EngineState.Ready)
            val py = com.chaquo.python.Python.getInstance()
            val catalog = py.getModule("engine.opds")
            val json = py.getModule("json")
            val publications = JSONArray()
            fun edition(title: String, audience: JSONObject, age: String = "6-9", subject: String? = null) {
                val metadata = JSONObject().put("title", title).put("audience", audience).put("typicalAgeRange", age)
                if (subject != null) metadata.put("subject", JSONObject()
                    .put("scheme", "https://www.bisg.org/#bisac").put("code", subject))
                publications.put(JSONObject().put("metadata", metadata))
            }
            edition("分龄版", JSONObject().put("@type", "EducationalAudience"))
            edition("教学研究版", JSONObject().put("audienceType", "General").put("educationalRole", "teacher"))
            edition("标明分龄的排印版", JSONObject(), "6 – 9")
            edition("年龄字段损坏的分龄版", JSONObject(), "unknown", "JUV000000")
            edition("跨年龄普通版", JSONObject(), "9-18")
            edition("上限分龄版", JSONObject().put("@type", "PeopleAudience")
                .put("suggestedMaxAge", 8), "unknown")
            edition("专业勘测版", JSONObject().put("@type", "PeopleAudience")
                .put("suggestedMinAge", 20).put("suggestedMaxAge", 65), "unknown")
            val raw = JSONObject().put("metadata", JSONObject()).put("publications", publications).toString()
            val data = py.getModule("builtins").callAttr("bytes", raw, "utf-8")
            val feed = catalog.callAttr("read_feed", data, "https://opds-test.pglaf.org/opds/search?page=2")
            val books = JSONObject(json.callAttr("dumps", feed).toString())
                .getJSONArray("sections").getJSONObject(0).getJSONArray("books")
            assertEquals(listOf("教学研究版", "跨年龄普通版", "专业勘测版"),
                (0 until books.length()).map { books.getJSONObject(it).getString("title") })
        } finally {
            gateway.close()
        }
    }

    @Test fun gutenbergReviewedEditionsAreHiddenAndDeniedBeforeAcquisition(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        try {
            val port = (gateway.connect() as EngineState.Ready).endpoint.port
            val py = com.chaquo.python.Python.getInstance().getModule("builtins")
            val listing = "https://opds-test.pglaf.org/opds/search?page=2"
            val titles = mapOf(23594 to "A Picture Book, for Little Children",
                51180 to "Santa Claus Gets His Wish: A Christmas Play in One Act For Young Children",
                54050 to "Little Wideawake: A story book for little children", 1342 to "Pride and Prejudice")
            fun epub(id: Int) = "https://www.gutenberg.org/cache/epub/$id/pg$id-images-3.epub"
            val publications = JSONArray()
            for ((id, title) in titles) {
                val metadata = JSONObject().put("identifier", "https://www.gutenberg.org/ebooks/$id").put("title", title)
                val offer = JSONObject().put("rel", "http://opds-spec.org/acquisition/open-access")
                    .put("type", "application/epub+zip").put("href", epub(id))
                publications.put(JSONObject().put("metadata", metadata).put("links", JSONArray().put(offer)))
            }
            val page = JSONObject().put("metadata", JSONObject()).put("publications", publications)
            val fixture = py.callAttr("dict", com.chaquo.python.Kwarg("listing", listing),
                com.chaquo.python.Kwarg("page", page.toString()))
            // Only the metadata page can reach the transport. An attempted acquisition fails before yielding bytes.
            py.callAttr("exec", """
                from contextlib import ExitStack, nullcontext
                from io import BytesIO
                from unittest.mock import patch
                from server import opds_api
                stack = ExitStack()
                def metadata_only(url, limit, seconds):
                    assert url == listing, url
                    return nullcontext((url, 'application/opds+json', BytesIO(page.encode())))
            """.trimIndent(), fixture)
            try {
                py.callAttr("exec", """
                    transport = stack.enter_context(patch.object(opds_api.opds, 'resource', side_effect=metadata_only))
                    writer = stack.enter_context(patch.object(opds_api, 'import_local_novel', side_effect=AssertionError('library write')))
                """.trimIndent(), fixture)
                suspend fun shelfKeys(): Set<String> {
                    val books = gateway.httpText(port, "/api/books").parsed().getJSONArray("books")
                    return (0 until books.length()).map { books.getJSONObject(it).getString("key") }.toSet()
                }
                val before = shelfKeys()
                val feed = gateway.httpPost(port, "/api/opds/browse", JSONObject().put("url", listing).toString()).parsed()
                val rows = feed.getJSONArray("sections").shelfObjects().flatMap { it.getJSONArray("books").shelfObjects() }
                assertEquals(listOf(titles.getValue(1342)), rows.map { it.getString("title") })
                assertEquals(epub(1342), rows.single().getJSONArray("files").getJSONObject(0).getString("url"))
                py.callAttr("exec", "transport.reset_mock()", fixture)
                for (id in listOf(23594, 51180, 54050)) {
                    val selection = JSONObject().put("url", epub(id)).put("format", "epub").put("title", titles.getValue(id))
                    val denied = gateway.httpPost(port, "/api/opds/import", selection.toString())
                    assertEquals("Gutenberg $id: ${denied.body}", 400, denied.code)
                    assertTrue(JSONObject(denied.body).getString("error").contains("该官方版本标为儿童读物"))
                }
                py.callAttr("exec", "transport.assert_not_called()\nwriter.assert_not_called()", fixture)
                assertEquals(before, shelfKeys())
                android.util.Log.i("CatalogAcceptance", "PG 1342 visible; 23594, 51180, 54050 hidden and HTTP 400; acquisition calls=0, library writes=0")
            } finally { py.callAttr("exec", "stack.close()", fixture) }
        } finally { gateway.close() }
    }

    @Test fun withdrawnPresetOfferCannotImportFromAnOldPage(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        val gateway = EngineGateway(ctx)
        try {
            val port = (gateway.connect() as EngineState.Ready).endpoint.port
            suspend fun shelfKeys(): Set<String> {
                val response = gateway.httpText(port, "/api/books")
                assertTrue(response.ok)
                val books = JSONObject(response.body).getJSONArray("books")
                return (0 until books.length()).map { books.getJSONObject(it).getString("key") }.toSet()
            }
            val originalKeys = shelfKeys()
            val oldOffers = listOf(
                "https://www.gutenberg.org/ebooks/40415.epub3.images" to "epub",
                "https://www.gutenberg.org/ebooks/26164.txt.utf-8" to "txt",
                "https://www.gutenberg.org/ebooks/63692.txt.utf-8" to "txt",
                "https://wolnelektury.pl/media/book/epub/tuwim-kotek.epub" to "epub",
                "https://wolnelektury.pl/media/book/epub/tuwim-lokomotywa-i-inne-wiersze-dla-dzieci.epub" to "epub",
                "https://eink.wolnelektury.pl/media/book/epub/tuwim-zosia-samosia-i-inne-wiersze.epub" to "epub",
                "https://www.gutenberg.org/ebooks/14838.epub.noimages" to "epub",
                "https://www.gutenberg.org/ebooks/14838.txt.utf-8" to "txt",
                "https://gutenberg.pglaf.org/1/4/8/3/14838/14838-0.txt" to "txt",
                "https://github.com/GITenberg/Mammy-s-baby_72695/releases/download/0.1.0/book.epub" to "epub",
            )
            for ((url, format) in oldOffers) {
                val selection = JSONObject().put("url", url).put("format", format).put("title", "旧目录条目")
                val response = gateway.httpPost(port, "/api/opds/import", selection.toString())
                assertEquals(response.body.take(160), 400, response.code)
                assertTrue(JSONObject(response.body).getString("error").contains("该官方版本标为儿童读物"))
            }
            assertEquals(originalKeys, shelfKeys())
        } finally {
            gateway.close()
        }
    }

    @Test fun wolneLekturySearchOpensPolishText() = verifyCatalogEpub("wolnelektury.pl", "Latarnik", true)
    @Test fun unglueCatalogOpensEpub() = verifyCatalogEpub("unglue.it", "Lagos__2060", false)

    private fun verifyCatalogEpub(host: String, title: String, search: Boolean): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        foregroundLiveCandidate()
        val gateway = EngineGateway(ctx)
        check(gateway.connect() is EngineState.Ready)
        val port = gateway.currentEndpoint()!!.port
        suspend fun post(action: String, payload: JSONObject): JSONObject {
            val reply = gateway.httpPost(port, "/api/opds/$action", payload.toString())
            assertTrue("$action HTTP ${reply.code}: ${reply.body.take(240)}", reply.ok)
            return JSONObject(reply.body)
        }
        val presets = JSONObject(gateway.httpText(port, "/api/opds/catalogs").body).getJSONArray("catalogs")
        val root = (0 until presets.length()).map(presets::getJSONObject)
            .first { android.net.Uri.parse(it.getString("url")).host == host }
        val catalog = post("browse", root)
        val result = if (search) post("browse", JSONObject().put("url", catalog.getString("search")).put("query", title)) else catalog
        val books = result.getJSONArray("sections").getJSONObject(0).getJSONArray("books")
        val entries = (0 until books.length()).map(books::getJSONObject)
        // This second catalog lists the newest releases and its first page changes over time.
        val work = entries.firstOrNull { it.getString("title") == title } ?: if (search) error("目录缺少 $title")
            else entries.first { it.getJSONArray("files").length() > 0 }
        val files = work.getJSONArray("files")
        val epub = (0 until files.length()).map(files::getJSONObject)
            .first { it.getString("format") == "epub" && !it.getBoolean("sample") }.put("title", work.getString("title"))
        val key = post("import", epub).getString("key")
        val detail = JSONObject(gateway.httpText(port, "/api/books/$key").body)
        assertTrue(detail.getBoolean("local_import"))
        assertEquals(detail.getJSONArray("chapters").length(), detail.getInt("done"))
        var accepted = 0
        for (index in 1..detail.getInt("done")) {
            val chapter = JSONObject(gateway.httpText(port, "/api/books/$key/chapter/$index").body).getString("content")
            val expected = when (work.getString("title")) {
                "Latarnik" -> chapter.contains("Opowiadanie to osnute")
                "Lagos__2060" -> chapter.contains("Amphibian Attack", ignoreCase = true) && chapter.length > 10_000
                else -> true
            }
            if (expected && chapter.length >= 700) {
                accepted = chapter.length
                break
            }
        }
        assertTrue("本地目录应能打开本书正文", accepted >= 700)
        android.util.Log.i("CatalogAcceptance", "$host ${work.getString("title")} · ${detail.getInt("done")} chapters · $accepted characters")
    }

    @Test fun publicOpdsComicHasLocalPages(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        foregroundLiveCandidate()
        val gateway = EngineGateway(ctx)
        check(gateway.connect() is EngineState.Ready)
        val ep = gateway.currentEndpoint()!!
        val browse = gateway.httpPost(ep.port, "/api/opds/browse",
            JSONObject().put("url", "https://demo.codex-reader.app/opds/v2.0/").toString())
        assertTrue(browse.body.take(200), browse.ok)
        val sections = JSONObject(browse.body).getJSONArray("sections")
        val book = (0 until sections.length()).map { sections.getJSONObject(it).getJSONArray("books") }
            .first { it.length() > 0 }.getJSONObject(0)
        val file = book.getJSONArray("files").getJSONObject(0)
        assertEquals("cbz", file.getString("format"))
        val imported = gateway.httpPost(ep.port, "/api/opds/import", file.put("title", book.getString("title")).toString())
        assertTrue(imported.body.take(200), imported.ok)
        val path = "/api/manga/local_cbz/" + JSONObject(imported.body).getString("key")
        val detail = JSONObject(gateway.httpText(ep.port, "$path?catalog=local").body)
        val chapter = detail.getJSONArray("chapters").getJSONObject(0).getString("id")
        val manifest = JSONObject(gateway.httpText(ep.port, "$path/chapter/$chapter/urls?catalog=local").body)
        val pages = manifest.getJSONArray("images")
        assertTrue(manifest.getBoolean("local_only") && pages.length() > 1)
        for (i in listOf(0, pages.length() - 1)) {
            val link = pages.getJSONObject(i).getString("url")
            check(link.startsWith("$path/chapter/"))
            val conn = java.net.URL("http://127.0.0.1:${ep.port}$link").openConnection() as java.net.HttpURLConnection
            try {
                conn.setRequestProperty("X-Mobile-Token", ep.token)
                val opts = android.graphics.BitmapFactory.Options().apply { inSampleSize = 4 }
                val image = requireNotNull(conn.inputStream.use { android.graphics.BitmapFactory.decodeStream(it, null, opts) })
                assertTrue("本地页 $i", image.width > 0)
                image.recycle()
            } finally { conn.disconnect() }
        }
        android.util.Log.i("CatalogAcceptance", "OPDS CBZ ${book.getString("title")} · ${pages.length()} pages · first and last decoded")
    }

    @Test fun classicEditionsUseTheirOwnChapterFiles(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        foregroundLiveCandidate()
        liveStep("准备候选引擎")
        val gateway = EngineGateway(ctx)
        try {
            check(gateway.connect() is EngineState.Ready)
            liveStep("引擎就绪")
            val port = gateway.currentEndpoint()!!.port
            val uid = "zh.wikisource.org"
            val search = gateway.httpText(port, "/api/search?source=$uid&q=" + android.net.Uri.encode("水浒传"))
            assertTrue(search.body.take(200), search.ok)
            val groups = JSONObject(search.body).getJSONArray("groups")
            assertEquals(setOf("水滸傳 (70回本)", "水滸傳 (100回本)", "水滸傳 (120回本)"),
                (0 until groups.length()).map { groups.getJSONObject(it).getString("name") }.toSet())
            val book = "https://zh.wikisource.org/wiki/" + android.net.Uri.encode("官場現形記")
            val toc = gateway.httpPost(port, "/api/search-toc", JSONObject().put("source_uid", uid).put("book_url", book).toString())
            assertTrue(toc.body.take(200), toc.ok)
            val chapters = JSONObject(toc.body).getJSONArray("chapters")
            assertEquals(60, chapters.length())
            assertTrue(chapters.getJSONObject(56).getString("url").endsWith("/57"))
            assertTrue(chapters.getJSONObject(57).getString("url").endsWith("/58"))
            val python = com.chaquo.python.Python.getInstance()
            val crawler = python.getModule("engine.crawler").callAttr("SourceCrawler",
                python.getModule("engine.source_mgr").callAttr("get_by_uid", uid))
            val previous = crawler.callAttr("get_content", chapters.getJSONObject(56).getString("url")).toString()
            val next = crawler.callAttr("get_content", chapters.getJSONObject(57).getString("url")).toString()
            liveStep("维基文库两章正文 ${previous.length}/${next.length} 字符")
            assertTrue("两章均有独立正文", previous.length > 1000 && next.length > 1000 && previous != next)
            assertTrue(next.contains("鬍子") || next.contains("胡子"))
            assertTrue(!next.contains("domainfalsefalse"))
            android.util.Log.i("CatalogAcceptance", "官場現形記 57/58 · ${previous.length}/${next.length} characters")
        } finally { gateway.close() }
    }

    @Test fun yueFeiCatalogAndDistantChapters(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        try {
            check(gateway.connect() is EngineState.Ready)
            val port = gateway.currentEndpoint()!!.port
            val uid = "zh.wikisource.org"
            val search = gateway.httpText(port, "/api/search?source=$uid&q=" + android.net.Uri.encode("说岳全传"))
            val group = JSONObject(search.body).getJSONArray("groups").getJSONObject(0)
            assertEquals("說岳全傳", group.getString("name"))
            val book = group.getJSONArray("sources").getJSONObject(0).getString("book_url")
            val toc = gateway.httpPost(port, "/api/search-toc", JSONObject().put("source_uid", uid).put("book_url", book).toString())
            val chapters = JSONObject(toc.body).getJSONArray("chapters")
            assertEquals(80, chapters.length())
            val python = com.chaquo.python.Python.getInstance()
            val crawler = python.getModule("engine.crawler").callAttr("SourceCrawler",
                python.getModule("engine.source_mgr").callAttr("get_by_uid", uid))
            val selected = listOf(0,39,79).map { chapters.getJSONObject(it) }
            val texts = selected.map { crawler.callAttr("get_content", it.getString("url")).toString() }
            assertTrue(texts.all { it.length > 1000 })
            assertEquals(3, texts.distinct().size)
            android.util.Log.i("CatalogAcceptance", "說岳全傳 80 回，首、中、尾正文 " + texts.map { it.length })
        } finally { gateway.close() }
    }

    @Test fun aozoraGeneralFictionCatalogSearchAndRead(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        try {
            check(gateway.connect() is EngineState.Ready)
            val port = gateway.currentEndpoint()!!.port
            val uid = "www.aozora.gr.jp"
            val sources = gateway.httpText(port, "/api/explore/sources")
            assertTrue(sources.body.take(160), sources.ok)
            val rows = JSONObject(sources.body).getJSONArray("sources")
            val catalog = (0 until rows.length()).map(rows::getJSONObject).single { it.getString("uid") == uid }
            val categories = catalog.getJSONArray("categories")
            assertEquals(setOf("catalog:updated", "catalog:kana", "catalog:translation"),
                (0 until categories.length()).map { categories.getJSONObject(it).getString("url") }.toSet())
            val retired = gateway.httpText(port, "/api/explore?source=$uid&url=catalog:children")
            assertTrue(!retired.ok && JSONObject(retired.body).getString("error").contains("分类"))
            for (query in listOf("ごん狐", "『少年科学探偵』序", "ポランの広場")) {
                val absent = gateway.httpText(port, "/api/search?source=$uid&q=" + android.net.Uri.encode(query))
                assertTrue(absent.body.take(160), absent.ok)
                assertEquals(query, 0, JSONObject(absent.body).getJSONArray("groups").length())
            }
            val search = gateway.httpText(port, "/api/search?source=$uid&q=" + android.net.Uri.encode("吾輩は猫である"))
            assertTrue(search.body.take(160), search.ok)
            val groups = JSONObject(search.body).getJSONArray("groups")
            val editions = (0 until groups.length()).flatMap { i ->
                val items = groups.getJSONObject(i).getJSONArray("sources")
                (0 until items.length()).map { items.getJSONObject(it).getString("book_url") }
            }
            val book = editions.single { it == "https://www.aozora.gr.jp/cards/000148/card789.html" }
            val toc = gateway.httpPost(port, "/api/search-toc", JSONObject().put("source_uid", uid).put("book_url",book).toString())
            assertTrue(toc.body.take(160), toc.ok)
            val chapters = JSONObject(toc.body).getJSONArray("chapters")
            assertEquals(11, chapters.length())
            val python = com.chaquo.python.Python.getInstance()
            val crawler = python.getModule("engine.crawler").callAttr("SourceCrawler",
                python.getModule("engine.source_mgr").callAttr("get_by_uid", uid))
            val text = crawler.callAttr("get_content", chapters.getJSONObject(0).getString("url")).toString()
            assertTrue(text.length > 2500 && text.contains("吾輩は猫である。名前はまだ無い"))
            android.util.Log.i("CatalogAcceptance", "青空一般小说《吾輩は猫である》11 节，首节 ${text.length} 字")
        } finally { gateway.close() }
    }

    @Test fun aozoraSampleCatalogAndExport(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        assumeTrue(InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        foregroundLiveCandidate()
        liveStep("准备候选引擎")
        val gateway = EngineGateway(ctx)
        try {
            check(gateway.connect() is EngineState.Ready)
            liveStep("引擎就绪")
            val port = gateway.currentEndpoint()!!.port
            val source = "www.aozora.gr.jp"
            val checkPath = "/api/sources/$source/sample-check"
            val started = gateway.httpPost(port, checkPath)
            assertTrue("样章启动失败 ${started.body}", started.ok)
            val job = JSONObject(started.body).getString("job_id")
            withTimeout(100_000) {
                while (true) {
                    val report = JSONObject(gateway.httpText(port, checkPath).body)
                    if (!report.getBoolean("running")) {
                        assertEquals(job, report.getString("record_job_id"))
                        assertTrue(report.toString(), report.getString("excerpt").contains("メロスは激怒した"))
                        liveStep("青空样章正文首句已核对")
                        break
                    }
                    delay(700)
                }
            }
            val body = JSONObject().put("source_uid", source)
            liveStep("开始读取吾輩は猫である目录")
            val toc = gateway.httpPost(port, "/api/search-toc",
                body.put("book_url", "https://www.aozora.gr.jp/cards/000148/card789.html").toString())
            assertTrue(toc.body.take(120), toc.ok)
            val chapters = JSONObject(toc.body).getJSONArray("chapters")
            assertEquals(11, chapters.length())
            assertEquals("十一", chapters.getJSONObject(10).getString("name"))
            val task = gateway.httpPost(port, "/api/tasks",
                body.put("book_url", "https://www.aozora.gr.jp/cards/000035/card1567.html").toString())
            assertTrue(task.body.take(120), task.ok || task.code == 409)
            val exportPath = "/api/books/www.aozora.gr.jp_0ae89ab838/txt"
            val preview = withTimeout(100_000) {
                var ready: JSONObject? = null
                while (ready == null) {
                    val response = gateway.httpText(port, "$exportPath/preview")
                    if (response.ok) ready = JSONObject(response.body).takeIf { it.optInt("exported_count") == 1 }
                    if (ready == null) delay(800)
                }
                ready
            }
            val export = gateway.httpText(port, "$exportPath?layout=reader&revision=${preview.getString("revision")}")
            assertTrue("导出 HTTP ${export.code}", export.ok)
            assertTrue(export.body.contains("メロスは激怒した"))
            assertTrue(export.body.contains("勇者は、ひどく赤面した"))
            liveStep("青空文库目录及 TXT 首尾核对完成")
        } finally { gateway.close() }
    }

    @Test fun newSourcesDeliverActualContent() = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        assumeTrue(InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        foregroundLiveCandidate()
        liveStep("准备候选引擎")
        val gateway = EngineGateway(ctx)
        try {
            check(gateway.connect() is EngineState.Ready)
            liveStep("引擎就绪")
            val port = gateway.currentEndpoint()!!.port
            val outcomes = mutableListOf<String>()
            for ((prefix, id) in listOf("/api/sources" to "zh.wikisource.org", "/api/manga/sources" to "xkcd")) {
                val novel = prefix == "/api/sources"
                val options = JSONObject().put(if (novel) "uids" else "keys", JSONArray().put(id))
                    .put("limit", 1).put("skip_verified_days", 0)
                val startResponse = gateway.httpPost(port, "$prefix/verify", options.toString())
                assertTrue(startResponse.body, startResponse.ok)
                val accepted = JSONObject(startResponse.body)
                assertTrue("$id 自检未启动：$accepted", accepted.optBoolean("started"))
                val jobId = accepted.getString("job_id")
                val row = withTimeout(160_000) {
                    while (true) {
                        delay(500)
                        val result = gateway.httpText(port, "$prefix/verify/status")
                        assertTrue(result.body, result.ok)
                        val status = JSONObject(result.body)
                        assertEquals("来源自检任务已改变", jobId, status.getString("job_id"))
                        if (status.optString("status") != "running") {
                            assertEquals(status.toString(), "done", status.getString("status"))
                            break
                        }
                    }
                    val rows = JSONObject(gateway.httpText(port, "$prefix/verify/results").body).getJSONArray("items")
                    (0 until rows.length()).map { rows.getJSONObject(it) }
                        .firstOrNull { it.optString(if (novel) "uid" else "key") == id && it.optString("job_id") == jobId }
                        ?: throw AssertionError("$id 当前任务 $jobId 未保存结果：$rows")
                }
                outcomes.add(row.optString("status"))
                liveStep("$id ${row.optString("status")}")
                android.util.Log.i("CatalogAcceptance", "$id ${row.optString("status")} ${row.optString("reason").take(120)}")
            }
            if (outcomes.lastOrNull() == "verified") downloadXkcdChapter(gateway, port)
            assertEquals(listOf("verified", "verified"), outcomes)
        } finally { gateway.close() }
    }

    @Test fun xkcdDownloadsAndDecodesOriginal(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        foregroundLiveCandidate()
        val gateway = EngineGateway(ctx)
        try {
            check(gateway.connect() is EngineState.Ready)
            downloadXkcdChapter(gateway, gateway.currentEndpoint()!!.port)
        } finally { gateway.close() }
    }

    private suspend fun downloadXkcdChapter(gateway: EngineGateway, port: Int) {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val path = "/api/manga/xkcd/353"
        val start = gateway.httpPost(port, "$path/download",
            JSONObject().put("title", "Python").put("chapters", JSONArray().put("353")).toString())
        assertTrue(start.ok)
        withTimeout(100_000) {
            while (true) {
                val local = gateway.httpText(port, "$path?catalog=local")
                if (local.ok && JSONObject(local.body).optJSONArray("downloaded")?.optString(0) == "353") break
                delay(1000)
            }
        }
        val folder = java.io.File(ctx.filesDir, "runtime/manga/downloads/xkcd/353/353")
        val picture = folder.listFiles().orEmpty().first { it.name.substringBefore('.').all(Char::isDigit) }
        val decoded = android.graphics.BitmapFactory.decodeFile(picture.absolutePath)
            ?: throw AssertionError("xkcd 下载文件无法解码")
        try {
            assertTrue(decoded.width > 0 && decoded.height > 0)
            liveStep("xkcd 353 本地图片已解码 ${decoded.width}x${decoded.height}")
        } finally { decoded.recycle() }
    }

    @Test fun mangaDexSearchOpensRealPage(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        check(gateway.connect() is EngineState.Ready)
        val ep = requireNotNull(gateway.currentEndpoint())
        suspend fun get(path: String): JSONObject {
            val response = gateway.httpText(ep.port, path)
            assertTrue("HTTP ${response.code} ${response.body.take(200)}", response.ok)
            return JSONObject(response.body)
        }
        val results = get("/api/manga/search?source=mangadex&q=Yotsuba").getJSONArray("results")
        assertTrue("搜索应返回作品", results.length() > 0)
        val work = results.getJSONObject(0)
        val path = "/api/manga/mangadex/" + work.getJSONArray("sources").getJSONObject(0).getString("id")
        val chapters = get(path).getJSONArray("chapters")
        assertTrue("作品应有章节", chapters.length() > 0)
        val chapter = chapters.getJSONObject(0).getString("id")
        val pages = get("$path/chapter/$chapter/urls").getJSONArray("images")
        assertTrue("章节应有图片", pages.length() > 0)
        val conn = java.net.URL("http://127.0.0.1:${ep.port}$path/chapter/$chapter/img/0").openConnection() as java.net.HttpURLConnection
        try {
            conn.connectTimeout = 5000
            conn.readTimeout = 50000
            conn.setRequestProperty("X-Mobile-Token", ep.token)
            assertEquals("图片响应", 200, conn.responseCode)
            val image = requireNotNull(conn.inputStream.use { android.graphics.BitmapFactory.decodeStream(it) })
            assertTrue(image.width > 0 && image.height > 0)
            android.util.Log.i("CatalogAcceptance", "MangaDex ${work.getString("title")} · ${results.length()} works · ${chapters.length()} chapters · ${pages.length()} pages · ${image.width}x${image.height}")
            image.recycle()
        } finally { conn.disconnect() }
    }

    @Test fun translatedStripDownloadsAndOpensInLocalCatalog(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        try {
            check(gateway.connect() is EngineState.Ready)
            val ep = requireNotNull(gateway.currentEndpoint())
            suspend fun get(path: String): JSONObject {
                val res = gateway.httpText(ep.port, path)
                assertTrue("$path ${res.code} ${res.body.take(160)}", res.ok)
                return JSONObject(res.body)
            }
            val uid = "xkcd_tw"
            val search = EngineData.mangaSearch(get("/api/manga/search?source=$uid&q=Python").toString()).first
            assertTrue(search.any { it.source == uid && it.comicId == "353" && it.title == "Python" })
            val catalog = get("/api/manga/browse?source=$uid&category=oldest&page=2")
            assertTrue(catalog.getJSONArray("results").length() > 0)
            val path = "/api/manga/$uid/353"
            assertEquals("353", get(path).getJSONArray("chapters").getJSONObject(0).getString("id"))
            val download = gateway.httpPost(ep.port, "$path/download",
                JSONObject().put("title", "Python").put("chapters", JSONArray().put("353")).toString())
            assertTrue(download.body, download.ok)
            withTimeout(90_000) {
                while (true) {
                    val local = gateway.httpText(ep.port, "$path?catalog=local")
                    if (local.ok && JSONObject(local.body).optJSONArray("downloaded")?.optString(0) == "353") break
                    delay(500)
                }
            }
            val manifest = get("$path/chapter/353/urls?catalog=local")
            assertTrue(manifest.getBoolean("local_only"))
            val images = manifest.getJSONArray("images")
            assertEquals(1, images.length())
            val url = images.getJSONObject(0).getString("url")
            val conn = java.net.URL("http://127.0.0.1:${ep.port}$url").openConnection() as java.net.HttpURLConnection
            try {
                conn.setRequestProperty("X-Mobile-Token", ep.token)
                val image = requireNotNull(conn.inputStream.use(android.graphics.BitmapFactory::decodeStream))
                assertEquals(1036, image.width)
                assertEquals(1176, image.height)
                image.recycle()
            } finally { conn.disconnect() }
        } finally { gateway.close() }
    }

    @Test fun surveyConfiguredSources() = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        assumeTrue(InstrumentationRegistry.getArguments().getString("catalogMatrix") == "true")
        val gateway = EngineGateway(ctx)
        check(gateway.connect() is EngineState.Ready)
        val port = gateway.currentEndpoint()!!.port
        val inactive = InstrumentationRegistry.getArguments().getString("catalogInactive") == "true"
        val requested = InstrumentationRegistry.getArguments().getString("catalogUids")
            ?.split(",").orEmpty().filter { it.isNotBlank() }
        val prefixes = when {
            InstrumentationRegistry.getArguments().getString("catalogKind") == "manga" ->
                listOf("/api/manga/sources")
            inactive || requested.isNotEmpty() -> listOf("/api/sources")
            else -> listOf("/api/manga/sources", "/api/sources")
        }
        for (prefix in prefixes) {
            val body = JSONObject().put("limit", 34).put("skip_verified_days", 0)
            if (requested.isNotEmpty()) {
                body.put("include_disabled", true).put("uids", JSONArray(requested))
            } else if (inactive) {
                val sources = EngineData.bookSources(gateway.httpText(port, "/api/sources").body)
                val ids = sources.filter { !it.enabled }.map { it.uid }.distinct()
                assertTrue(ids.isNotEmpty())
                body.put("include_disabled", true).put("uids", JSONArray(ids))
            }
            if (prefix.contains("manga")) {
                val registered = EngineData.sources(gateway.httpText(port, prefix).body)
                assertTrue(registered.isNotEmpty())
                body.put("keys", JSONArray(registered.map { it.key }.distinct()))
            }
            assertTrue(gateway.httpPost(port, "$prefix/verify", body.toString()).ok)
            withTimeout(1_200_000) {
                while (true) {
                    delay(1000)
                    val status = JSONObject(gateway.httpText(port, "$prefix/verify/status").body)
                    if (status.optString("status") != "running") break
                }
            }
            val result = JSONObject(gateway.httpText(port, "$prefix/verify/results").body)
            assertTrue(result.getJSONArray("items").length() > 0)
        }
    }
}
