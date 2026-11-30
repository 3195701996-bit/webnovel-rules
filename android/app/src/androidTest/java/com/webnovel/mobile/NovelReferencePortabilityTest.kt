package com.webnovel.mobile

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.Closeable

/** APK half of tests/test_novel_reference_portability.py. All book operations go through localhost. */
@RunWith(AndroidJUnit4::class)
class NovelReferencePortabilityTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val gateway = EngineGateway(instrumentation.targetContext.applicationContext)

    private fun asset(name: String): String = instrumentation.context.assets
        .open("paragraph_reference/$name").bufferedReader(Charsets.UTF_8).use { it.readText() }

    private fun mount(raw: String): Closeable {
        // Install the shared book and network guard in the interpreter serving EngineGateway.
        val python = Python.getInstance()
        val module = python.getModule("types").callAttr("ModuleType", "survey_fixture")
        python.getModule("builtins").callAttr("exec", asset("survey_fixture.py"), module.get("__dict__"))
        val mounted = module.callAttr("mounted_survey", raw)
        mounted.callAttr("__enter__")
        return Closeable { mounted.callAttr("__exit__", null, null, null) }
    }

    @After fun disconnect() = gateway.close()

    @Test fun resolvesDesktopNorthAndEmitsApkSouth() = runBlocking {
        val state = gateway.connect()
        check(state is EngineState.Ready) { "Local engine did not start: $state" }
        val port = state.endpoint.port
        val raw = asset("survey.json")
        val survey = JSONObject(raw)
        mount(raw).use {
            val key = survey.getString("bookKey")
            val root = bookPath(key)
            val detail = gateway.httpText(port, root).parsed()
            assertEquals(key, detail.getString("key"))
            val entry = detail.getJSONArray("chapters").getJSONObject(0)
            val index = entry.getInt("index")
            val response = gateway.httpText(port, "$root/chapter/$index")
            assertTrue("GET chapter: HTTP ${response.code}", response.ok)
            val chapter = requireNotNull(EngineData.chapter(response.body))
            assertTrue(chapter.downloaded && entry.getBoolean("downloaded"))
            val fixtureChapter = survey.getJSONObject("state").getJSONArray("chapters").getJSONObject(0)
            assertEquals(fixtureChapter.getString("url"), chapter.url)
            assertEquals(entry.getString("url"), chapter.url)
            assertEquals(survey.getString("content").trim(), chapter.content)

            val north = survey.getJSONObject("desktop")
            val resolved = gateway.httpPost(port, "$root/references/resolve",
                JSONObject().put("reference", north.getString("reference")).toString()).parsed()
            assertEquals("exact", resolved.getString("mode"))
            assertEquals(0, resolved.getInt("missing"))
            assertEquals("", resolved.getString("next"))
            val items = resolved.getJSONArray("items")
            assertEquals(1, items.length())
            val match = NovelReferenceMatch.from(items.getJSONObject(0))
            assertEquals(index, match.anchor.index)
            assertTrue(match.anchor.matches(chapter))
            assertEquals(chapter.name, match.title)
            assertEquals(north.getInt("paragraph"), match.anchor.paragraph)
            assertEquals(north.getInt("start"), match.start)
            assertEquals(north.getString("quote"), match.quote)
            val target = requireNotNull(chapter.verifiedExcerpt(match.anchor.paragraph, match.start, match.quote))
            assertEquals(chapter.paragraphs[target.paragraph].indexOf(match.quote), target.character)
            assertTrue("Emoji before the quote occupies two UTF-16 units", target.character > match.start)

            val south = survey.getJSONObject("apk")
            val paragraph = south.getInt("paragraph")
            val quote = south.getString("quote")
            val character = chapter.paragraphs[paragraph].indexOf(quote)
            assertTrue(character > south.getInt("start"))
            val source = requireNotNull(chapter.referenceSource(paragraph, character))
            assertEquals(south.getInt("start"), source.start)
            assertEquals(quote, source.preview)
            val created = gateway.httpPost(port, "$root/references",
                JSONObject().put("anchor", source.anchor()).toString()).parsed()
            assertEquals(south.getString("reference"), created.getString("reference"))
            assertEquals(paragraph, created.getInt("paragraph"))
            assertEquals(quote, created.getString("quote"))
            assertEquals(0, gateway.httpText(port, "$root/bookmarks").parsed().getJSONArray("items").length())
        }
    }
}
