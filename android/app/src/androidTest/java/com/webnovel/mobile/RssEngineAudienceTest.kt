package com.webnovel.mobile

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import java.util.UUID
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class RssEngineAudienceTest {
    @Test fun packagedEngineFiltersBeforeSavingAndServesRetainedTextOffline(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val gateway = EngineGateway(ctx)
        try {
            val port = (gateway.connect() as EngineState.Ready).endpoint.port
            val py = Python.getInstance()
            val builtins = py.getModule("builtins")
            val scope = builtins.callAttr("dict")
            val prefix = "https://engineering.example/qa/${UUID.randomUUID()}/"
            scope.callAttr("__setitem__", "prefix", prefix)
            builtins.callAttr("exec", """
                from contextlib import nullcontext
                from io import BytesIO
                from engine import rss
                transport = rss.resource
                calls = []
                def fixture(url, limit, seconds):
                    if not url.startswith(prefix):
                        return transport(url, limit, seconds)
                    calls.append(url)
                    if url.endswith('/rdf'):
                        xml = ('<r:RDF xmlns:r="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
                               'xmlns="http://purl.org/rss/1.0/" xmlns:d="http://purl.org/dc/terms/">'
                               '<channel r:about="lab"><title>检验通报</title><items><r:Seq>'
                               '<r:li r:resource="lab/1"/></r:Seq></items></channel>'
                               '<channel r:about="schools"><title>分龄版</title><d:audience>小学生</d:audience>'
                               '<items><r:Seq><r:li r:resource="schools/1"/></r:Seq></items></channel>'
                               '<item r:about="schools/1"><title>分龄样例</title></item>'
                               '<item r:about="lab/1"><title>焊缝抽检</title></item></r:RDF>')
                        return nullcontext((url, 'application/rdf+xml', BytesIO(xml.encode())))
                    readership = '<d:audience>學齡前兒童</d:audience>' if url.endswith('/excluded') else ''
                    xml = ('<rss version="2.0" xmlns:d="http://purl.org/dc/terms/" xmlns:s="https://schema.org/"><channel>'
                           '<title>检验通报</title>' + readership +
                           '<item><title>分龄样例</title><d:audience>３至６歲兒童</d:audience></item>'
                           '<item><title>仅有年龄段</title><d:audience>未标注</d:audience>'
                           '<s:typicalAgeRange>4–6</s:typicalAgeRange></item>'
                           '<item><title>儿童设施的检验规范</title><d:audience>工程师</d:audience>'
                           '<description>检查焊缝与抽样报告。</description></item></channel></rss>')
                    return nullcontext((url, 'application/rss+xml', BytesIO(xml.encode())))
                rss.resource = fixture
            """.trimIndent(), scope)
            val created = mutableListOf<String>()
            try {
                fun jsonUrl(suffix: String) = JSONObject().put("url", prefix + suffix).toString()
                val rejected = gateway.httpPost(port, "/api/rss", jsonUrl("excluded"))
                assertEquals(422, rejected.code)
                assertTrue(JSONObject(rejected.body).getString("error").contains("低龄"))
                val added = gateway.httpPost(port, "/api/rss", jsonUrl("mixed"))
                assertEquals(201, added.code)
                val feed = JSONObject(added.body).getJSONObject("feed")
                val feedId = feed.getString("id")
                created.add(feedId)
                assertEquals(1, feed.getInt("count"))
                val path = "/api/rss/$feedId/entries"
                val items = JSONObject(gateway.httpText(port, path).body).getJSONArray("items")
                assertEquals(1, items.length())
                val item = items.getJSONObject(0)
                assertEquals("儿童设施的检验规范", item.getString("title"))
                val article = JSONObject(gateway.httpText(port, "$path/${item.getString("id")}").body)
                assertEquals("检查焊缝与抽样报告。", article.getJSONObject("entry").getString("text"))
                val rdf = gateway.httpPost(port, "/api/rss", jsonUrl("rdf"))
                assertEquals(201, rdf.code)
                val rdfFeed = JSONObject(rdf.body).getJSONObject("feed")
                val rdfId = rdfFeed.getString("id")
                created.add(rdfId)
                val rdfItems = JSONObject(gateway.httpText(port, "/api/rss/$rdfId/entries").body).getJSONArray("items")
                assertEquals(1, rdfItems.length())
                assertEquals("焊缝抽检", rdfItems.getJSONObject(0).getString("title"))
                assertEquals(3, builtins.callAttr("len", scope.callAttr("__getitem__", "calls")).toInt())
            } finally {
                builtins.callAttr("exec", "rss.resource = transport", scope)
                for (id in created) gateway.httpDelete(port, "/api/rss/$id")
            }
        } finally {
            gateway.close()
        }
    }
}
