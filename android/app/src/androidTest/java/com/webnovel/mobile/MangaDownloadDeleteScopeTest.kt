package com.webnovel.mobile

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.math.BigInteger
import java.net.HttpURLConnection
import java.net.URL
import java.security.SecureRandom

@RunWith(AndroidJUnit4::class)
class MangaDownloadDeleteScopeTest {
    @Test fun deletingDownloadsRespectsWorkIdentityAcrossTransports(): Unit = runBlocking {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        check(context.packageName == "com.webnovel.mobile.inboxqa")
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1")

        val manga = File(OfflineStore.runtimeDir(context), "manga").canonicalFile
        val id = BigInteger(120, SecureRandom()).setBit(119).toString()
        val plates = mapOf("jm" to "soundings", "copymanga" to "benchmark", "copymanga_web" to "handover")
        val assets = plates.mapValues { (_, name) ->
            instrumentation.context.assets.open("favorite_auto_download/$name.png").use { it.readBytes() }
        }
        fun book(source: String) = File(manga, "downloads/$source/$id")
        fun page(source: String) = File(book(source), "${plates.getValue(source)}/0000.png")

        val gateway = EngineGateway(context)
        val created = mutableListOf<File>()
        try {
            val state = gateway.connect()
            check(state is EngineState.Ready) { "本机引擎未就绪：$state" }
            val ep = state.endpoint
            for (source in plates.keys) {
                for (root in listOf("downloads", "_cache")) {
                    val dir = File(manga, "$root/$source/$id")
                    check(dir.canonicalFile == dir && !dir.exists()) { "测试目录已被占用：$dir" }
                }
                val task = gateway.httpText(ep.port, "/api/manga/download/status?source=$source&cid=$id")
                check(task.ok && JSONObject(task.body).getString("status") == "idle") { "已有下载任务：$source/$id" }
            }
            for (name in listOf("_tasks.json", "_library.json", "_library_stats.json", "_favorites.json", "_history.json")) {
                val file = File(manga, name)
                check(!file.exists() || id !in file.readText()) { "随机 ID 已出现在 $name" }
            }

            fun mkdir(dir: File, shared: Boolean = false) {
                if (dir.mkdir()) created.add(dir)
                else check(shared && dir.isDirectory) { "无法新建测试目录：$dir" }
            }
            mkdir(File(manga, "downloads"), shared = true)
            for (source in plates.keys) {
                val dir = book(source)
                mkdir(dir.parentFile!!, shared = true)
                mkdir(dir)
                val file = page(source)
                mkdir(file.parentFile!!)
                check(file.createNewFile())
                created.add(file)
                file.writeBytes(assets.getValue(source))
                assertArrayEquals(source, assets.getValue(source), file.readBytes())
            }

            suspend fun delete(source: String, expectedRemoved: Set<String>) {
                val response = gateway.httpDelete(ep.port, "/api/manga/$source/$id/downloads")
                assertEquals(response.body, 200, response.code)
                val body = JSONObject(response.body)
                assertTrue(body.toString(), body.getBoolean("ok"))
                val removed = body.getJSONArray("removed")
                assertEquals(expectedRemoved, (0 until removed.length()).map { removed.getString(it) }.toSet())
            }

            delete("jm", setOf("jm"))
            assertFalse("JM 下载目录应已清空", book("jm").exists())
            for (source in listOf("copymanga", "copymanga_web")) {
                val expected = assets.getValue(source)
                assertArrayEquals("$source 磁盘图片已变更", expected, page(source).readBytes())
                val chapter = plates.getValue(source)
                val path = "/api/manga/copymanga/$id/chapter/$chapter/img/0?catalog=local"
                val connection = URL(ep.imageOrigin + path).openConnection() as HttpURLConnection
                try {
                    connection.instanceFollowRedirects = false
                    connection.useCaches = false
                    connection.connectTimeout = 5_000
                    connection.readTimeout = 10_000
                    connection.setRequestProperty("X-Mobile-Token", ep.token)
                    assertEquals(path, 200, connection.responseCode)
                    assertArrayEquals(path, expected, connection.inputStream.use { it.readBytes() })
                } finally {
                    connection.disconnect()
                }
            }

            delete("copymanga", setOf("copymanga", "copymanga_web"))
            assertFalse(book("copymanga").exists())
            assertFalse(book("copymanga_web").exists())
        } finally {
            // Each entry was created exclusively by this test. A shared parent
            // which has since gained another book stays in place.
            created.asReversed().forEach { it.delete() }
            gateway.close()
        }
    }
}
