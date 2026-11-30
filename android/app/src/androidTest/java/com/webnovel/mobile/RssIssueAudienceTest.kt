package com.webnovel.mobile

import android.database.sqlite.SQLiteDatabase
import android.net.Uri
import android.text.TextUtils
import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipFile
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Exercise the upgrade from the on-disk RSS v2 format without resetting the app's own library. */
@RunWith(AndroidJUnit4::class)
class RssIssueAudienceTest {
    private val feed = IssueFeed("bench", "Calibration office ledger")
    private val url = "https://metrology.example/ledger"
    private data class Row(val article: IssueArticle, val read: Boolean, val link: String = article.link) {
        // The v2 parser persisted only the hash of the publisher GUID.
        val id = MessageDigest.getInstance("SHA-256").digest(article.title.toByteArray()).joinToString("") { "%02x".format(it) }
    }

    private fun seedV2(dir: File, rows: List<Row>) {
        SQLiteDatabase.openOrCreateDatabase(File(dir, "rss.sqlite3"), null).use { db ->
            db.execSQL("""CREATE TABLE feeds (id TEXT PRIMARY KEY, url TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
                updated_at TEXT NOT NULL, last_checked TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
                generation INTEGER NOT NULL DEFAULT 0)""")
            db.execSQL("""CREATE TABLE articles (feed TEXT NOT NULL REFERENCES feeds(id) ON DELETE CASCADE,
                id TEXT NOT NULL, title TEXT NOT NULL, author TEXT NOT NULL, published TEXT NOT NULL, link TEXT NOT NULL,
                text TEXT NOT NULL, ordinal INTEGER NOT NULL, read INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(feed,id))""")
            db.execSQL("CREATE INDEX rss_order ON articles(feed, published DESC, ordinal DESC)")
            db.execSQL("CREATE INDEX rss_read_order ON articles(feed, read, published DESC, ordinal DESC)")
            db.execSQL("INSERT INTO feeds (id,url,title,updated_at,last_checked) VALUES (?,?,?,'','')",
                arrayOf(feed.id, url, feed.title))
            rows.forEachIndexed { i, row ->
                val a = row.article
                db.execSQL("INSERT INTO articles VALUES (?,?,?,'Calibration Office',?,?,?,?,?)",
                    arrayOf(feed.id, row.id, a.title, a.date, row.link, a.body, i, if (row.read) 1 else 0))
            }
            db.version = 2
        }
    }

    private fun publisherItem(row: Row, role: String): String {
        val a = row.article
        return """<item><guid isPermaLink="false">${a.title}</guid><title>${a.title}</title>
            <link>${row.link}</link><pubDate>${a.date}</pubDate><author>Calibration Office</author>
            <s:audience><s:PeopleAudience><s:suggestedMinAge>4</s:suggestedMinAge>
            <s:suggestedMaxAge>7</s:suggestedMaxAge>$role</s:PeopleAudience></s:audience>
            <description>${TextUtils.htmlEncode(a.body)}</description></item>"""
    }

    @Test fun v2CacheExportsOfflineAndLaterPublisherRestrictionsPreservePersonalCopiesAndReadHistory(): Unit = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName == "com.webnovel.mobile.inboxqa" && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val dir = File(ctx.cacheDir, "rss-v2-" + UUID.randomUUID()).apply { check(mkdir()) }
        val engine = EngineGateway(ctx)
        try {
            val ep = (engine.connect() as EngineState.Ready).endpoint
            val builtins = Python.getInstance().getModule("builtins")
            val scope = builtins.callAttr("dict")
            fun exec(code: String) { builtins.callAttr("exec", code.trimIndent(), scope) }
            scope.callAttr("__setitem__", "directory", dir.absolutePath)
            scope.callAttr("__setitem__", "fixture_url", url)
            exec("""
                from contextlib import ExitStack, nullcontext
                from io import BytesIO
                from types import SimpleNamespace
                from unittest.mock import patch
                from engine import rss, opds_audience_data as catalog
                from server import rss_api
                edition = min(catalog.PG_EDITIONS - catalog.PG_RETAIN)
                patches = ExitStack()
                responses = []
                calls = []
                def local_document(url, limit, seconds):
                    calls.append(url)
                    if url != fixture_url or not responses:
                        raise OSError('Publisher transport is offline')
                    return nullcontext((url, 'application/rss+xml', BytesIO(responses.pop().encode())))
            """)
            try {
                exec("""
                    patches.enter_context(patch.object(rss_api, 'state', SimpleNamespace(DATA_DIR=directory)))
                    patches.enter_context(patch.object(rss, 'resource', local_document))
                """)
                val edition = scope.callAttr("__getitem__", "edition").toString()
                val official = "https://www.gutenberg.org/ebooks/$edition"
                val baseline = Row(IssueArticle("Archived torque log", "2026-01-01T12:00:00Z"), read = true)
                val sensor = Row(IssueArticle("Probe revision", "2026-01-02T12:00:00Z"), read = true)
                val educator = Row(IssueArticle("Instructor calibration", "2026-01-03T12:00:00Z"), read = false)
                val card = Row(IssueArticle("Catalog card", "2026-01-05T12:00:00Z"), read = true, link = official)
                val file = Row(IssueArticle("Catalog file", "2026-01-04T12:00:00Z"), read = false, link = "$official.epub3.images")
                val rows = listOf(card, file, educator, sensor, baseline)
                seedV2(dir, rows)
                val draft = RssIssueDraft(title = "Bench ledger", feeds = listOf(feed.id), limit = "3")
                suspend fun preview(vararg expected: Row): String {
                    val result = previewRssIssue(ep, draft)
                    assertEquals(expected.size, result.total)
                    assertEquals(listOf(RssIssueSource(feed.id, feed.title, expected.size)), result.sources)
                    assertEquals(expected.map { it.article.title }, result.sample.map { it.title })
                    return result.revision
                }
                suspend fun export(revision: String, destination: File, vararg expected: Row) {
                    Export.streamToUri(ctx, ep.port, ep.token, draft.exportPath(revision), Uri.fromFile(destination))
                    ZipFile(destination).use { archive ->
                        archive.verifyRssIssue(draft.title, true, expected.map { feed to it.article })
                        // A withheld body in an unreferenced ZIP member would still be distributed.
                        val excluded = rows - expected.toSet()
                        for (item in archive.entries().asSequence().filterNot { it.isDirectory }) {
                            val content = archive.getInputStream(item).bufferedReader().use { it.readText() }
                            for (row in excluded) assertFalse("Leaked ${row.article.title} into ${item.name}",
                                row.article.title in content || row.link in content)
                        }
                    }
                }
                suspend fun assertHistory() {
                    for (row in rows) {
                        val detail = engine.httpText(ep.port, "/api/rss/${feed.id}/entries/${row.id}")
                        assertEquals(200, detail.code)
                        val record = JSONObject(detail.body)
                        assertEquals(rows.size, record.getJSONObject("feed").getInt("count"))
                        val entry = record.getJSONObject("entry")
                        assertEquals(row.id, entry.getString("id"))
                        assertEquals(row.article.body, entry.getString("text"))
                        assertEquals(row.link, entry.getString("link"))
                        assertEquals(row.read, entry.getBoolean("read"))
                    }
                }
                fun requestCount() = builtins.callAttr("len", scope.callAttr("__getitem__", "calls")).toInt()

                // The two officially excluded URLs rank above all useful records. Filtering must precede the cap.
                val original = preview(educator, sensor, baseline)
                val personal = File(dir, "personal-copy.epub")
                export(original, personal, educator, sensor, baseline)
                val originalBytes = personal.readBytes()
                assertHistory()
                assertEquals(0, requestCount())

                // One explicit refresh supplies new metadata. The ordinary archived entry has rotated out.
                val xml = """<rss xmlns:s="https://schema.org/"><channel><title>${feed.title}</title>
                    ${publisherItem(sensor, "")}${publisherItem(educator, "<s:educationalRole>teacher</s:educationalRole>")}
                    </channel></rss>"""
                scope.callAttr("__getitem__", "responses").callAttr("append", xml)
                val refreshed = engine.httpPost(ep.port, "/api/rss/${feed.id}/refresh", "{}")
                assertEquals(refreshed.body, 200, refreshed.code)
                assertEquals(1, requestCount())
                val outdated = engine.httpText(ep.port, draft.exportPath(original))
                assertEquals(409, outdated.code)
                val revised = preview(educator, baseline)
                export(revised, File(dir, "revised.epub"), educator, baseline)
                assertHistory()
                assertArrayEquals("Previously saved personal issue", originalBytes, personal.readBytes())
                assertEquals(1, requestCount())
                Log.i("RssIssueQA", "v2 cache: 3 offline chapters, 2 after one explicit refresh; 5 history rows and personal EPUB preserved")
            } finally {
                exec("patches.close()")
            }
        } finally {
            engine.close()
            dir.deleteRecursively()
        }
    }
}
