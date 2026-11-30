package com.webnovel.mobile

import java.io.IOException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import kotlinx.coroutines.yield
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class MangaReadingPriorityTest {
    private val detail = requireNotNull(EngineData.mangaDetail("""
        {"source":"河口 + survey","comic_id":"东岸%2F册","title":"测绘值班手记",
         "volumes":[{"id":"卷/甲","name":"交班"}],
         "chapters":[{"id":"060 + %2F","name":"交班"},{"id":"水尺\"B\"","name":"交班"}]}
    """.trimIndent()))
    private val mixed = requireNotNull(EngineData.mangaChapterUrls("""
        {"local_only":true,"count":2,"images":[{"local":true,"url":"/soundings.png"},
         {"local":false,"lazy":true,"url":"/benchmark.png"}]}
    """.trimIndent()))

    @Test fun mixedManifestUsesExactIdsAndTheImmediateSuccessorAcrossVolumeBoundary() {
        val volume = requireNotNull(detail.readingPriority(0, false, mixed))
        assertEquals("河口 + survey", volume.source)
        assertEquals("东岸%2F册", volume.comicId)
        assertEquals("卷/甲", JSONObject(volume.json()).getString("chapter_id"))
        assertEquals("060 + %2F", JSONObject(volume.json()).getString("next_id"))
        val middle = JSONObject(requireNotNull(detail.readingPriority(1, false, mixed)).json())
        assertEquals("060 + %2F", middle.getString("chapter_id"))
        assertEquals("水尺\"B\"", middle.getString("next_id"))
        val last = JSONObject(requireNotNull(detail.readingPriority(2, false, mixed)).json())
        assertEquals("水尺\"B\"", last.getString("chapter_id"))
        assertFalse(last.has("next_id"))
    }

    @Test fun localCatalogLocalBookAndAllLocalPagesRemainSilent() {
        assertNull(detail.readingPriority(0, true, mixed))
        assertNull(detail.copy(localOnly = true).readingPriority(0, false, mixed))
        assertNull(detail.copy(source = "local_cbz").readingPriority(0, false, mixed))
        val localPages = mixed.copy(entries = mixed.entries.map { it.copy(local = true) })
        assertNull(detail.readingPriority(0, false, localPages))
        assertNull(detail.readingPriority(0, false, mixed.copy(staleProcessing = true)))
    }

    @Test fun slowFailedPostCoalescesJumpsAndAllowsReturningToAnEarlierChapter() = runBlocking {
        val hints = detail.readingChapters.indices.map { requireNotNull(detail.readingPriority(it, false, mixed)) }
        val queue = MangaReadingPriorityQueue()
        val release = CompletableDeferred<Unit>()
        val calls = mutableListOf<MangaReadingPriority>()
        val collector = launch(start = CoroutineStart.UNDISPATCHED) {
            queue.deliver { hint ->
                calls.add(hint)
                if (calls.size == 1) {
                    release.await()
                    throw IOException("连接已关闭")
                }
            }
        }
        try {
            queue.commit(hints[0])
            yield()
            queue.commit(hints[1])
            queue.commit(hints[2])
            assertEquals(listOf(hints[0]), calls)
            release.complete(Unit)
            yield()
            queue.commit(hints[2])
            yield()
            queue.commit(hints[0])
            yield()
            assertEquals(listOf(hints[0], hints[2], hints[0]), calls)
        } finally {
            collector.cancelAndJoin()
        }
    }

    @Test fun discardedAndClosedReadersDoNotLeakQueuedHintsIntoTheNextReader() = runBlocking {
        val entries = detail.readingChapters.indices.map { requireNotNull(detail.readingPriority(it, false, mixed)) }
        val release = CompletableDeferred<Unit>()
        val calls = mutableListOf<MangaReadingPriority>()
        val old = MangaReadingPriorityQueue()
        old.commit(entries[0])
        val sending = launch(start = CoroutineStart.UNDISPATCHED) {
            old.deliver {
                calls.add(it)
                release.await()
            }
        }
        val new = MangaReadingPriorityQueue()
        new.commit(entries[1])
        val received = CompletableDeferred<Unit>()
        val waiting = launch(start = CoroutineStart.UNDISPATCHED) {
            new.deliver {
                calls.add(it)
                received.complete(Unit)
            }
        }
        try {
            old.commit(entries[1])
            new.commit(null)
            sending.cancelAndJoin()
            yield()
            assertEquals(listOf(entries[0]), calls)
            new.commit(entries[2])
            withTimeout(3000) { received.await() }
            assertEquals(listOf(entries[0], entries[2]), calls)
        } finally {
            sending.cancelAndJoin()
            waiting.cancelAndJoin()
        }
    }
}
