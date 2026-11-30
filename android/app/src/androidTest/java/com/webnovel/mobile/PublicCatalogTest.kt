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
    @Test fun publicOpdsDownloadsAndReopens(): Unit = runBlocking {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val ctx = instrumentation.targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        check(gateway.connect() is EngineState.Ready)
        val port = gateway.currentEndpoint()!!.port
        suspend fun post(path: String, data: JSONObject): JSONObject {
            val res = gateway.httpPost(port, "/api/opds/$path", data.toString())
            assertTrue("HTTP ${res.code}: ${res.body.take(200)}", res.ok)
            return JSONObject(res.body)
        }
        fun at(url: String) = JSONObject().put("url", url)
        val root = post("browse", at("https://www.textos.info/catalogo.atom"))
        val nav = root.getJSONArray("sections").getJSONObject(0).getJSONArray("navigation")
        val url = (0 until nav.length()).map(nav::getJSONObject).first { it.getString("url").endsWith("/populares.atom") }.getString("url")
        val works = post("browse", at(url)).getJSONArray("sections").getJSONObject(0).getJSONArray("books")
        val book = (0 until works.length()).map(works::getJSONObject).first { it.getJSONArray("files").length() > 0 }
        val choice = book.getJSONArray("files").getJSONObject(0).put("title", book.getString("title"))
        val key = post("import", choice).getString("key")
        assertEquals(false, post("import", choice).getBoolean("created"))
        val detail = JSONObject(gateway.httpText(port, "/api/books/$key").body)
        assertTrue(detail.getBoolean("local_import"))
        assertEquals(detail.getJSONArray("chapters").length(), detail.getInt("done"))
        var characters = 0
        for (index in 1..detail.getInt("done")) {
            val chapter = JSONObject(gateway.httpText(port, "/api/books/$key/chapter/$index").body)
            characters = chapter.getString("content").trim().length
            if (characters >= 300) break
        }
        assertTrue("需核对实际正文", characters >= 300)
        android.util.Log.i("CatalogAcceptance", "OPDS ${book.getString("title")} · ${detail.getInt("done")} chapters · $characters characters")
    }

    @Test fun wolneLekturySearchOpensPolishText() = verifyCatalogEpub("wolnelektury.pl", "Latarnik", true)
    @Test fun unglueCatalogOpensEpub() = verifyCatalogEpub("unglue.it", "Lagos__2060", false)

    private fun verifyCatalogEpub(host: String, title: String, search: Boolean): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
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
        val gateway = EngineGateway(ctx)
        check(gateway.connect() is EngineState.Ready)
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
        assertTrue("两章均有独立正文", previous.length > 1000 && next.length > 1000 && previous != next)
        assertTrue(next.contains("鬍子") || next.contains("胡子"))
        assertTrue(!next.contains("domainfalsefalse"))
        android.util.Log.i("CatalogAcceptance", "官場現形記 57/58 · ${previous.length}/${next.length} characters")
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

    @Test fun aozoraChildrenCategorySearchAndRead(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        try {
            check(gateway.connect() is EngineState.Ready)
            val port = gateway.currentEndpoint()!!.port
            val uid = "www.aozora.gr.jp"
            val result = gateway.httpText(port, "/api/explore?source=$uid&url=catalog:children&page=42")
            val finalPage = JSONObject(result.body).getJSONArray("books")
            assertEquals(9, finalPage.length())
            val search = gateway.httpText(port, "/api/search?source=$uid&q=" + android.net.Uri.encode("ごん狐"))
            val groups = JSONObject(search.body).getJSONArray("groups")
            val editions = (0 until groups.length()).flatMap { i ->
                val items = groups.getJSONObject(i).getJSONArray("sources")
                (0 until items.length()).map { items.getJSONObject(it).getString("book_url") }
            }
            val book = editions.single { it.endsWith("/card628.html") }
            val toc = gateway.httpPost(port, "/api/search-toc", JSONObject().put("source_uid", uid).put("book_url",book).toString())
            val chapters = JSONObject(toc.body).getJSONArray("chapters")
            assertTrue(chapters.length() > 0)
            val python = com.chaquo.python.Python.getInstance()
            val crawler = python.getModule("engine.crawler").callAttr("SourceCrawler",
                python.getModule("engine.source_mgr").callAttr("get_by_uid", uid))
            val text = (0 until chapters.length()).joinToString("") {
                crawler.callAttr("get_content", chapters.getJSONObject(it).getString("url")).toString()
            }
            assertTrue(text.length > 2500 && text.contains("ごん") && text.contains("兵十"))
            android.util.Log.i("CatalogAcceptance","青空儿童小说末页 9 本，《ごん狐》" + chapters.length() + " 节 " + text.length + " 字")
        } finally { gateway.close() }
    }

    @Test fun aozoraSampleCatalogAndExport(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        assumeTrue(InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        check(gateway.connect() is EngineState.Ready)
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
                    break
                }
                delay(700)
            }
        }
        val body = JSONObject().put("source_uid", source)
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
    }

    @Test fun newSourcesDeliverActualContent() = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        assumeTrue(InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        check(gateway.connect() is EngineState.Ready)
        val port = gateway.currentEndpoint()!!.port
        val outcomes = mutableListOf<String>()
        for ((prefix, id) in listOf("/api/sources" to "zh.wikisource.org", "/api/manga/sources" to "xkcd")) {
            val novel = prefix == "/api/sources"
            val options = JSONObject().put(if (novel) "uids" else "keys", JSONArray().put(id))
                .put("limit", 1).put("skip_verified_days", 0)
            assertTrue(gateway.httpPost(port, "$prefix/verify", options.toString()).ok)
            val row = withTimeout(160_000) {
                while (true) {
                    delay(500)
                    val result = gateway.httpText(port, "$prefix/verify/status")
                    if (JSONObject(result.body).optString("status") != "running") break
                }
                val rows = JSONObject(gateway.httpText(port, "$prefix/verify/results").body).getJSONArray("items")
                (0 until rows.length()).map { rows.getJSONObject(it) }
                    .first { it.optString(if (novel) "uid" else "key") == id }
            }
            outcomes.add(row.optString("status"))
            android.util.Log.i("CatalogAcceptance", "$id ${row.optString("status")} ${row.optString("reason").take(120)}")
        }
        assertEquals(listOf("verified", "verified"), outcomes)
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
        assertTrue(android.graphics.BitmapFactory.decodeFile(picture.absolutePath).width > 0)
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

    @Test fun wukongPictureBookBrowseAndOfflineRead(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        check(gateway.connect() is EngineState.Ready)
        val port = gateway.currentEndpoint()!!.port
        suspend fun get(path: String): JSONObject {
            val result = gateway.httpText(port, path)
            assertTrue("$path HTTP ${result.code}: ${result.body.take(240)}", result.ok)
            return JSONObject(result.body)
        }
        val uid = "wukong_friends"
        val (slug, title, topic) = if (InstrumentationRegistry.getArguments().getString("pictureBook") == "computing")
            Triple("repeat-four-times", "重复四次", "theme-computing")
        else Triple("wukongs-bags-of-ten", "十个装一袋", "theme-math")
        val results = get("/api/manga/search?source=$uid&q=" + android.net.Uri.encode(title)).getJSONArray("results")
        assertTrue((0 until results.length()).any { results.getJSONObject(it).getString("title") == title })
        val category = get("/api/manga/browse?source=$uid&category=$topic")
        val works = category.getJSONArray("results")
        val work = (0 until works.length()).map(works::getJSONObject).first { it.getString("id") == slug }
        assertEquals(title, work.getString("title"))
        val path = "/api/manga/$uid/$slug"
        val detail = get(path)
        assertEquals(slug, detail.getJSONArray("chapters").getJSONObject(0).getString("id"))
        val start = gateway.httpPost(port, "$path/download", JSONObject().put("title", work.getString("title"))
            .put("chapters", JSONArray().put(slug)).toString())
        assertTrue(start.body.take(240), start.ok)
        withTimeout(180_000) {
            while (true) {
                val local = gateway.httpText(port, "$path?catalog=local")
                if (local.ok && JSONObject(local.body).optJSONArray("downloaded")?.optString(0) == slug) break
                delay(750)
            }
        }
        val manifest = get("$path/chapter/$slug/urls?catalog=local")
        assertTrue(manifest.getBoolean("local_only"))
        val pages = manifest.getJSONArray("images")
        assertEquals(18, pages.length())
        val directory = java.io.File(ctx.filesDir, "runtime/manga/downloads/$uid/$slug/$slug")
        val files = directory.listFiles().orEmpty().filter { it.name.substringBefore('.').all(Char::isDigit) }
        assertEquals(pages.length(), files.size)
        for (i in 0 until pages.length()) {
            val item = pages.getJSONObject(i)
            assertTrue(item.getBoolean("local"))
            assertEquals("$path/chapter/$slug/img/$i?catalog=local", item.getString("url"))
        }
        for (file in files) {
            val image = requireNotNull(android.graphics.BitmapFactory.decodeFile(file.absolutePath))
            assertTrue(image.width > 0 && image.height > 0)
            image.recycle()
        }
        android.util.Log.i("CatalogAcceptance", "$uid · $topic → $title → ${files.size} local pages decoded")
    }

    @Test fun pepperCarrotChineseDownloadsEveryPage(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        assumeTrue(InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        check(gateway.connect() is EngineState.Ready)
        val port = gateway.currentEndpoint()!!.port
        val path = "/api/manga/peppercarrot/cn"
        val checkPath = "/api/manga/sources/peppercarrot/sample-check"
        val started = gateway.httpPost(port, checkPath)
        assertTrue("HTTP ${started.code}: ${started.body}", started.ok)
        val job = JSONObject(started.body).getString("job_id")
        withTimeout(145_000) {
            while (true) {
                val report = JSONObject(gateway.httpText(port, checkPath).body)
                if (!report.getBoolean("running")) {
                    assertEquals(job, report.getString("record_job_id"))
                    assertTrue(report.toString(), report.getJSONArray("lines").getString(0).contains(" · 通过 · "))
                    assertTrue(report.getString("chapter").contains("飞行魔药"))
                    break
                }
                delay(700)
            }
        }
        val start = gateway.httpPost(port, "$path/download",
            JSONObject().put("title", "小辣椒与萝卜头").put("chapters", JSONArray().put("1")).toString())
        assertTrue(start.ok)
        withTimeout(160_000) {
            while (true) {
                val local = gateway.httpText(port, "$path?catalog=local")
                if (local.ok && JSONObject(local.body).getJSONArray("downloaded").optString(0) == "1") break
                delay(750)
            }
        }
        val manifest = JSONObject(gateway.httpText(port, "$path/chapter/1/urls?catalog=local").body)
        assertTrue(manifest.getBoolean("local_only"))
        val localPages = manifest.getJSONArray("images")
        assertEquals(5, localPages.length())
        for (i in 0 until localPages.length()) {
            assertTrue(localPages.getJSONObject(i).getBoolean("local"))
            assertEquals("$path/chapter/1/img/$i?catalog=local", localPages.getJSONObject(i).getString("url"))
        }
        val folder = java.io.File(ctx.filesDir, "runtime/manga/downloads/peppercarrot/cn/1")
        val pages = folder.listFiles().orEmpty().filter { it.name.substringBefore('.').all(Char::isDigit) }
        assertEquals(5, pages.size)
        for (page in pages) {
            val image = android.graphics.BitmapFactory.decodeFile(page.absolutePath)
            assertTrue(page.name, image != null && image.width > 0)
            image.recycle()
        }
        android.util.Log.i("CatalogAcceptance", "peppercarrot/cn/1 · 5 decoded local files")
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
