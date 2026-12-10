package com.webnovel.mobile

import android.net.Uri
import java.io.Closeable
import java.io.IOException
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicBoolean
import org.json.JSONArray
import org.json.JSONObject

/** Real HTTP requests from both EngineGateway and Coil. Each connection has its own worker,
 * so a deliberately held image cannot conceal speculative requests from the recorder. */
internal class MangaPrefetchFixture(
    val source: String = "fixture-technical-pages",
    val book: String = "calibration",
    private val pageCount: Int = 24,
    private val onlineOnly: Boolean = false,
    private val pageImage: ((Int) -> ByteArray)? = null,
) : Closeable {
    @Volatile var imageStatus: ((Uri) -> Int)? = null
    @Volatile var imageRetryAfter: ((Uri) -> String?)? = null
    val root = "/api/manga/$source/$book"
    val requests = CopyOnWriteArrayList<Uri>()
    val failManifests = AtomicInteger()
    @Volatile var panelResponse: ((Uri, String, ByteArray) -> String)? = null
    val historyWrites = CopyOnWriteArrayList<JSONObject>()
    @Volatile var holdManifest = ""
    val releaseManifest = CountDownLatch(1)
    val manifestFinished = CountDownLatch(1)
    private val server = ServerSocket(0, 32, InetAddress.getByName("127.0.0.1"))
    val endpoint = EngineEndpoint("prefetch-test", server.localPort, "")
    private val workers = Executors.newCachedThreadPool()
    @Volatile var sparse = false
    @Volatile var jpeg = SelfTestComic.makeJpeg(1)
    @Volatile var holdPage = -1
    val releasePage = CountDownLatch(1)
    val heldResponseFinished = CountDownLatch(1)
    @Volatile var holdBodyPage = -1
    private val bodyClaimed = AtomicBoolean()
    val bodyPrefixSent = CountDownLatch(1)
    val bodyPeerClosed = CountDownLatch(1)
    val releaseBody = CountDownLatch(1)
    val bodyFinished = CountDownLatch(1)
    val bodyEvents = CopyOnWriteArrayList<String>()
    private val born = System.nanoTime()
    fun bodyEvent(text: String) { bodyEvents.add("${(System.nanoTime() - born) / 1_000_000}ms $text") }

    private val acceptor = Thread {
        try {
            while (!server.isClosed) {
                val socket = server.accept()
                workers.execute {
                    try { socket.use(::respond) } catch (_: IOException) { /* Coil cancelled */ }
                }
            }
        } catch (e: IOException) {
            if (!server.isClosed) throw e
        }
    }.apply { start() }

    fun imagePages(chapter: String, since: Int = 0): List<Int> {
        val prefix = "$root/chapter/$chapter/img/"
        return requests.drop(since).mapNotNull { uri ->
            uri.path?.takeIf { it.startsWith(prefix) }?.substringAfterLast('/')?.toInt()?.plus(1)
        }
    }

    fun manifests(chapter: String) = requests.filter { it.path == "$root/chapter/$chapter/urls" }

    private fun manifest(chapter: String, local: Boolean): ByteArray {
        val numbers = (1..pageCount).map { if (sparse) 2 * it - 1 else it }
        val images = JSONArray()
        numbers.forEach { page -> images.put(JSONObject()
            .put("url", "$root/chapter/$chapter/img/${page - 1}").put("local", local).put("lazy", onlineOnly)) }
        return JSONObject().put("images", images).put("count", numbers.size)
            .put("local_only", local).put("page_direction", "rtl").apply {
                if (sparse) put("page_numbers", JSONArray(numbers))
            }.toString().toByteArray()
    }

    private fun respond(socket: Socket) {
        val input = socket.getInputStream().bufferedReader(Charsets.ISO_8859_1)
        val request = input.readLine() ?: return
        var contentLength = 0
        var contentType = ""
        while (true) {
            val line = input.readLine()
            if (line.isNullOrEmpty()) break
            if (line.startsWith("Content-Type:", true)) contentType = line.substringAfter(':').trim()
            if (line.startsWith("Content-Length:", true)) contentLength = line.substringAfter(':').trim().toInt()
        }
        val payload = ByteArray(contentLength) { input.read().toByte() }
        val uri = Uri.parse(request.substringAfter(' ').substringBefore(' '))
        requests.add(uri)
        val path = uri.path.orEmpty()
        val local = uri.getQueryParameter("catalog") == "local"
        var code = 200
        var type = "application/json"
        val held = path.startsWith("$root/chapter/a/img/") && path.substringAfterLast('/').toInt() + 1 == holdPage
        val heldManifest = holdManifest.isNotEmpty() && path == "$root/chapter/$holdManifest/urls"
        val heldBody = path.startsWith("$root/chapter/a/img/") &&
            path.substringAfterLast('/').toInt() + 1 == holdBodyPage && bodyClaimed.compareAndSet(false, true)
        if (heldManifest) releaseManifest.await()
        val body = when {
            path == "/api/manga/panels" && panelResponse != null ->
                panelResponse!!.invoke(uri, contentType, payload).toByteArray()
            path == "$root/bookmarks" -> """{"ok":true,"items":[{"id":"b2","chapter_id":"b","label":"B","page":2,"note":"B 校样"}]}""".toByteArray()
            path == "/api/manga/history" && request.startsWith("POST ") -> {
                historyWrites += JSONObject(payload.toString(Charsets.UTF_8))
                """{"ok":true}""".toByteArray()
            }
            path == root -> """{"source":"$source","comic_id":"$book","title":"Calibration charts","chapters":[{"id":"a","name":"A"},{"id":"b","name":"B"}],"downloaded":${if (onlineOnly) "[]" else """["a","b"]"""},"local_only":$local}""".toByteArray()
            path.endsWith("/urls") -> {
                if (failManifests.getAndUpdate { (it - 1).coerceAtLeast(0) } > 0) {
                    code = 503
                    "{}".toByteArray()
                } else manifest(path.substringBeforeLast('/').substringAfterLast('/'), local)
            }
            "/img/" in path || path.endsWith("/cover") -> {
                type = "image/jpeg"
                if ("/img/" in path) code = imageStatus?.invoke(uri) ?: 200
                if (held) releasePage.await()
                if (code == 200) pageImage?.invoke(path.substringAfterLast('/').toIntOrNull() ?: 0) ?: jpeg
                else {
                    type = "application/json"
                    """{"error":"测试图暂不可用"}""".toByteArray()
                }
            }
            else -> """{"ok":true,"favorites":[],"history":[],"status":"idle"}""".toByteArray()
        }
        try {
            socket.getOutputStream().apply {
                val retryAfter = if (code >= 400 && "/img/" in path) imageRetryAfter?.invoke(uri) else null
                val headers = retryAfter?.let { "Retry-After: $it\r\nCache-Control: no-store\r\n" }.orEmpty()
                write("HTTP/1.1 $code Result\r\n${headers}Content-Type: $type\r\nContent-Length: ${body.size}\r\nConnection: close\r\n\r\n".toByteArray())
                if (heldBody) {
                    write(body, 0, 32)
                    flush()
                    bodyEvent("old image prefix sent")
                    bodyPrefixSent.countDown()
                    socket.soTimeout = 6_000
                    try {
                        if (socket.getInputStream().read() == -1) {
                            bodyEvent("client closed old image socket")
                            bodyPeerClosed.countDown()
                        }
                    } catch (e: java.net.SocketException) {
                        bodyEvent("client reset old image socket")
                        bodyPeerClosed.countDown()
                    }
                    check(releaseBody.await(10, TimeUnit.SECONDS))
                    bodyEvent("late old body attempted")
                    write(body, 32, body.size - 32)
                } else write(body)
                flush()
            }
        } finally {
            if (held) heldResponseFinished.countDown()
            if (heldManifest) manifestFinished.countDown()
            if (heldBody) bodyFinished.countDown()
        }
    }

    override fun close() {
        releaseManifest.countDown()
        releasePage.countDown()
        releaseBody.countDown()
        server.close()
        acceptor.join(2000)
        workers.shutdown()
        workers.awaitTermination(2, TimeUnit.SECONDS)
        MangaReadCache.invalidate(source, book)
    }
}
