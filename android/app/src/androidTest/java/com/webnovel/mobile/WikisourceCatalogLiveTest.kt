package com.webnovel.mobile

import android.net.Uri
import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class WikisourceCatalogLiveTest {
    private val uid = "zh.wikisource.org"

    private data class Sample(val index: Int, val subpage: String, val heading: String, val passage: String)

    @Test fun threeHeroes() = verifyBook("三侠五义", "三俠五義", "石玉昆", 120, listOf(
        Sample(1, "第001回", "第一回 設陰謀臨產換太子 奮俠義替死救皇娘", "話說宋朝自陳橋兵變"),
        Sample(60, "第060回", "第六十回 紫髯伯有意除馬剛 丁兆蘭無心遇莽漢", "且說包興在湯圓鋪內問張老兒"),
        Sample(120, "第120回", "第一百二十回 安定軍山同歸大道 功成湖北別有收緣", "且說鍾雄聽智化之言"),
    ))

    @Test fun greenFields() = verifyBook("绿野仙踪", "綠野仙蹤", "李百川", 100, listOf(
        Sample(1, "01", "第一回 陸都管輔孤忠幼主 冷于冰下第產麟兒", "且說明朝嘉靖年間"),
        Sample(50, "50", "第五十回 傳情書幫閑學說客 入欲網癡子聽神龜", "話說金鐘兒、苗禿等吃罷早飯"),
        Sample(100, "100", "第一百回 八景宮師徒參教主 鳴鶴洞歌舞宴群仙", "話說火龍真人領了于冰"),
    ))

    @Test fun haoQiuZhuan() = verifyBook("好逑传", "好逑傳", "名教中人", 18, listOf(
        Sample(1, "第一回", "第一回 省鳳城俠憐鴛侶苦", "話說前朝北直隸大名府"),
        Sample(9, "第九回", "第九回 虛捏鬼哄佳人徒使佳人噴飯", "話說鐵公子被李太公胡廝賴纏住了"),
        Sample(18, "第十八回", "第十八回 驗明完璧始成名教終好逑", "話說鐵英父子、水居一父女"),
    ))

    private fun HttpText.checked(step: String): HttpText {
        if (!ok) throw AssertionError("$step HTTP $code · ${body.take(240)}")
        return this
    }

    private fun verifyBook(query: String, title: String, author: String, total: Int, samples: List<Sample>): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa"))
        assumeTrue(InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        assumeTrue(Shell.run("getprop ro.kernel.qemu").trim() == "1")

        val gateway = EngineGateway(ctx)
        try {
            val state = gateway.connect()
            check(state is EngineState.Ready) { "引擎未就绪：$state" }
            val port = state.endpoint.port
            suspend fun get(path: String) = gateway.httpText(port, path).checked("$title GET $path")
            suspend fun post(path: String, data: JSONObject? = null) =
                JSONObject(gateway.httpPost(port, path, data?.toString()).checked("$title POST $path").body)

            val result = get("/api/search?source=$uid&q=" + Uri.encode(query))
            val (groups, _) = EngineData.novelSearch(result.body)
            val group = groups.single { it.name == title }
            assertEquals(title, author, group.author)
            val source = group.sources.single { it.sourceUid == uid }
            assertEquals(title, "https://$uid/wiki/" + Uri.encode(title), source.bookUrl)
            val identity = JSONObject().put("source_uid", source.sourceUid).put("book_url", source.bookUrl)

            val detail = post("/api/search-detail", identity)
            assertTrue(detail.getBoolean("ok"))
            assertEquals(title, detail.getString("name"))
            assertEquals(author, detail.getString("author"))
            val toc = post("/api/search-toc", identity)
            assertTrue(toc.getBoolean("ok"))
            assertEquals(title, toc.getString("name"))
            assertEquals(title, total, toc.getInt("chapter_count"))
            val chapters = toc.getJSONArray("chapters")
            assertEquals(title, total, chapters.length())
            val urls = (0 until total).map { chapters.getJSONObject(it).getString("url") }
            assertTrue(title, urls.all { it.startsWith(source.bookUrl + "/") })
            assertEquals(title, total, urls.distinct().size)

            // The chapter API requires a library key. Stage only the returned metadata and
            // directory under a fresh QA key, so the first body comes from a live chapter POST.
            val key = "selftest_wikisource_" + UUID.randomUUID()
            val directory = File(ctx.filesDir, "runtime/books/$key")
            check(directory.mkdirs()) { "无法创建独立书目 $key" }
            try {
                val book = identity.put("name", detail.getString("name")).put("author", detail.getString("author"))
                File(directory, "_state.json").writeText(JSONObject()
                    .put("book", book).put("chapters", chapters)
                    .put("completed", JSONArray()).put("failed", JSONObject()).toString())
                val bookPath = "/api/books/$key"
                val local = JSONObject(get(bookPath).body)
                assertEquals(key, local.getString("key"))
                assertEquals(title, local.getString("name"))
                assertEquals(author, local.getString("author"))
                assertEquals(total, local.getInt("total"))
                assertEquals(0, local.getInt("done"))

                for (sample in samples) {
                    val row = chapters.getJSONObject(sample.index - 1)
                    val name = row.getString("name")
                    val url = row.getString("url")
                    val step = "$title · ${sample.subpage}"
                    assertEquals(step, sample.index, row.getInt("index"))
                    assertEquals(step, source.bookUrl + "/" + Uri.encode(sample.subpage), url)
                    assertEquals(step, sample.heading.filterNot(Char::isWhitespace), name.filterNot(Char::isWhitespace))

                    val chapterPath = "$bookPath/chapter/${sample.index}"
                    val fetched = post(chapterPath)
                    assertTrue(step, fetched.getBoolean("ok"))
                    assertEquals(step, sample.index, fetched.getInt("index"))
                    assertEquals(step, name, fetched.getString("name"))
                    val body = fetched.getString("content")
                    val length = Character.codePointCount(body, 0, body.length)
                    assertEquals(step, length, fetched.getInt("length"))
                    assertTrue("$step · $length 字符", length > 1000 && body.contains(sample.passage))
                    assertFalse(step, samples.any { it != sample && body.contains(it.passage) })
                    assertFalse(step, listOf("Public domain", "上一回", "下一回", "廣告", "点击下载").any { body.contains(it) })

                    val opened = JSONObject(get("$chapterPath?chapter_url=" + Uri.encode(url)).body)
                    assertTrue(step, opened.getBoolean("downloaded"))
                    assertEquals(step, sample.index, opened.getInt("index"))
                    assertEquals(step, name, opened.getString("name"))
                    assertEquals(step, url, opened.getString("url"))
                    assertEquals(step, total, opened.getInt("total"))
                    // The reader cache prepends the chapter heading to the fetched body.
                    assertTrue("$step · 阅读正文与实取正文不符",
                        opened.getString("content") == "$name\n\n$body".trim())
                    Log.i("CatalogAcceptance", "$step · $name · $length 字符 · $url")
                }
                assertEquals(title, samples.size, JSONObject(get(bookPath).body).getInt("done"))
            } finally {
                assertTrue("清理独立书目 $key", directory.deleteRecursively())
            }
        } finally {
            gateway.close()
        }
    }
}
