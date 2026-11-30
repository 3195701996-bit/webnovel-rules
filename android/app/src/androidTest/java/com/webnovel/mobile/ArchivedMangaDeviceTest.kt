package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID

class ArchivedMangaDeviceTest {
    @Test fun existingPagesSurviveSourceWithdrawal(): Unit = runBlocking {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(context.packageName.endsWith(".inboxqa"))
        val gateway = EngineGateway(context)
        val root = OfflineStore.runtimeDir(context)
        val id = "qa-archive-" + UUID.randomUUID()
        val sources = listOf("wukong_friends", "peppercarrot")
        try {
            val endpoint = (gateway.connect() as EngineState.Ready).endpoint
            suspend fun get(path: String): JSONObject {
                val response = gateway.httpText(endpoint.port, path)
                assertTrue(response.body.take(160), response.ok)
                return JSONObject(response.body)
            }
            val choices = get("/api/manga/sources").getJSONArray("sources")
            val keys = (0 until choices.length()).map { choices.getJSONObject(it).getString("key") }
            assertTrue("xkcd" in keys && keys.none { it in sources })

            for ((index, source) in sources.withIndex()) {
                val directory = File(root, "manga/downloads/$source/$id")
                val chapter = File(directory, "001")
                check(chapter.mkdirs())
                val image = File(chapter, "0000.png")
                val width = 40 + index
                val sample = Bitmap.createBitmap(width, 18, Bitmap.Config.ARGB_8888)
                image.outputStream().use { check(sample.compress(Bitmap.CompressFormat.PNG, 100, it)) }
                sample.recycle()
                File(directory, "_info.json").writeText(
                    """{"source":"$source","comic_id":"$id","title":"存档","chapters":[{"id":"001","name":"一","download_page_count":1},{"id":"002","name":"二"}]}"""
                )
                val path = "/api/manga/$source/$id"
                assertEquals(listOf("001"), OfflineStore.mangaChapters(context, source, id).map { it.first })
                val details = get("$path?catalog=local")
                assertEquals("001", details.getJSONArray("downloaded").getString(0))
                val pages = get("$path/chapter/001/urls?catalog=local").getJSONArray("images")
                assertEquals(1, pages.length())
                val row = pages.getJSONObject(0)
                assertTrue(row.getBoolean("local"))
                val url = row.getString("url")
                assertTrue(url.startsWith("/") && !url.startsWith("//"))
                val connection = URL("http://127.0.0.1:${endpoint.port}$url").openConnection() as HttpURLConnection
                val data = try {
                    connection.setRequestProperty("X-Mobile-Token", endpoint.token)
                    connection.inputStream.use { it.readBytes() }
                } finally {
                    connection.disconnect()
                }
                assertArrayEquals(image.readBytes(), data)
                val decoded = requireNotNull(BitmapFactory.decodeByteArray(data, 0, data.size))
                assertEquals(width, decoded.width)
                decoded.recycle()
            }
        } finally {
            for (source in sources) {
                File(root, "manga/downloads/$source/$id").deleteRecursively()
                OfflineStore.invalidateMangaIndex(root, source, id)
            }
            gateway.close()
        }
    }
}
