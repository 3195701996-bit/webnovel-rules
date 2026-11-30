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
