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
        val prefixes = if (inactive || requested.isNotEmpty()) listOf("/api/sources") else listOf("/api/manga/sources", "/api/sources")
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
                body.put("keys", JSONArray(listOf("copymanga", "mangadex", "baozi", "jm", "nhentai", "xkcd")))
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
