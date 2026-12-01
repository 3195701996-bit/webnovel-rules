package com.webnovel.mobile

import android.graphics.BitmapFactory
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import kotlinx.coroutines.delay
import kotlinx.coroutines.withTimeout

@RunWith(AndroidJUnit4::class)
class MangaSourcePackageTest {
    @Test fun realPublicPrintSurvivesUpgradeAndDisable(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".source005qa") &&
            Shell.run("getprop ro.kernel.qemu").trim() == "1" &&
            InstrumentationRegistry.getArguments().getString("live005") == "true")
        val gateway = EngineGateway(ctx)
        try {
            val ep = (gateway.connect() as EngineState.Ready).endpoint
            val api = "/api/manga-source-packages"
            suspend fun get(path: String): JSONObject {
                val r = gateway.httpText(ep.port, path)
                assertTrue("GET $path ${r.code} ${r.body.take(300)}", r.ok)
                return JSONObject(r.body)
            }
            suspend fun post(path: String, body: JSONObject): JSONObject {
                val r = gateway.httpPost(ep.port, path, body.toString())
                assertTrue("POST $path ${r.code} ${r.body.take(300)}", r.ok)
                return JSONObject(r.body)
            }
            fun image(path: String): ByteArray {
                val c = URL(ep.origin + path).openConnection() as HttpURLConnection
                try {
                    c.setRequestProperty("X-Mobile-Token", ep.token)
                    c.readTimeout = 60_000
                    assertEquals("GET $path", 200, c.responseCode)
                    return c.inputStream.use { it.readBytes() }
                } finally { c.disconnect() }
            }
            val spec = get("/static/manga-sources/cleveland-prints.manga-source.json")
            suspend fun install(): JSONObject {
                val preview = post("$api/preview", JSONObject().put("package", spec))
                return post("$api/install", JSONObject().put("package", spec)
                    .put("expectedRevision", preview.get("currentRevision")).put("enabled", true)
                    .put("digest", preview.getString("digest"))).getJSONObject("item")
            }
            val key = install().getString("source")
            val search = "/api/manga/search?source=$key&q=Hokusai&page=1"
            val results = get(search)
            val list = results.getJSONArray("results")
            assertTrue("public search: $results", list.length() > 0)
            val id = list.getJSONObject(0).getJSONArray("sources").getJSONObject(0).getString("id")
            val book = "/api/manga/$key/$id"
            val detail = get(book)
            assertTrue(detail.getString("description").contains("CC0"))
            val ch = detail.getJSONArray("chapters").getJSONObject(0).getString("id")
            val url = get("$book/chapter/$ch/urls").getJSONArray("images").getJSONObject(0).getString("url")
            assertTrue(url.startsWith("$book/chapter/"))
            val bytes = image(url)
            val bitmap = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
            assertNotNull(bitmap)
            android.util.Log.i("Source005", "public id=$id title=${detail.getString("title")} page=${bitmap.width}x${bitmap.height} bytes=${bytes.size}")
            bitmap.recycle()
            spec.put("version", 2).put("pageSize", 5).put("name", "Cleveland 版画 · 修订")
            val updated = install()
            assertEquals(key, updated.getString("source"))
            assertEquals(2, updated.getInt("version"))
            assertEquals(5, get(search).getJSONArray("results").length())
            post("$book/download", JSONObject().put("chapters", org.json.JSONArray().put(ch)))
            withTimeout(60_000) {
                while (true) {
                    val status = get("/api/manga/download/status?source=$key&cid=$id")
                    if (status.optString("status") == "done") break
                    assertNotEquals(status.toString(), "error", status.optString("status"))
                    delay(250)
                }
            }
            val localUrl = get("$book/chapter/$ch/urls?catalog=local").getJSONArray("images")
                .getJSONObject(0).getString("url")
            val saved = image(localUrl)
            assertArrayEquals(bytes, saved)
            val off = post("$api/$key/state", JSONObject().put("enabled", false)
                .put("expectedRevision", updated.getString("revision"))).getJSONObject("item")
            assertFalse(off.getBoolean("enabled"))
            assertEquals(0, get(search).getJSONArray("results").length())
            assertArrayEquals(bytes, image(url))
            val on = post("$api/$key/state", JSONObject().put("enabled", true)
                .put("expectedRevision", off.getString("revision"))).getJSONObject("item")
            assertTrue(on.getBoolean("enabled"))
            post("$api/$key/state", JSONObject().put("enabled", false)
                .put("expectedRevision", on.getString("revision")))
            ctx.getSharedPreferences("source005-probe",0).edit().putString("source",key)
                .putString("book",book).putString("localUrl",localUrl)
                .putString("digest",MessageDigest.getInstance("SHA-256").digest(saved).toHex()).commit()
        } finally { gateway.close() }
    }

    private fun ByteArray.toHex() = joinToString("") { "%02x".format(it) }

    @Test fun coldOfflineReadAfterForceStop(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".source005qa") && Shell.run("getprop ro.kernel.qemu").trim()=="1" &&
            InstrumentationRegistry.getArguments().getString("offline005")=="true")
        assertEquals("1", Shell.run("settings get global airplane_mode_on").trim())
        assertNull(ctx.getSystemService(android.net.ConnectivityManager::class.java).activeNetwork)
        val prefs=ctx.getSharedPreferences("source005-probe",0)
        val gateway=EngineGateway(ctx)
        try {
            val ep=(gateway.connect() as EngineState.Ready).endpoint
            val body=gateway.httpText(ep.port,"/api/manga-source-packages")
            val rows=JSONObject(body.body).getJSONArray("items")
            val old=(0 until rows.length()).map { rows.getJSONObject(it) }
                .single { it.getString("source")==prefs.getString("source",null) }
            assertEquals(2,old.getInt("version"))
            assertFalse(old.getBoolean("enabled"))
            val book=gateway.httpText(ep.port,prefs.getString("book",null)+"?catalog=local")
            assertEquals("main",JSONObject(book.body).getJSONArray("chapters").getJSONObject(0).getString("id"))
            val conn=URL(ep.origin+prefs.getString("localUrl",null)).openConnection() as HttpURLConnection
            try {
                conn.setRequestProperty("X-Mobile-Token",ep.token)
                val bytes=conn.inputStream.use { it.readBytes() }
                assertEquals(prefs.getString("digest",null),MessageDigest.getInstance("SHA-256").digest(bytes).toHex())
                assertNotNull(BitmapFactory.decodeByteArray(bytes,0,bytes.size))
            } finally { conn.disconnect() }
        } finally { gateway.close() }
    }
}
