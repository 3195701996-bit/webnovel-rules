package com.webnovel.mobile

import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.UUID
import java.util.concurrent.atomic.AtomicLong
import org.json.JSONObject

internal const val READING_PRIORITY_SUFFIX = "/download/reading-priority"

private val readerProcessId = UUID.randomUUID().toString().replace("-", "")
private val readerSequence = AtomicLong()

internal data class MangaReadingPriority(
    val source: String,
    val comicId: String,
    val chapterId: String,
    val nextId: String?,
) {
    fun json(): String = JSONObject().put("chapter_id", chapterId)
        .put("reader_position", "$readerProcessId/${readerSequence.incrementAndGet()}").apply {
        if (nextId != null) put("next_id", nextId)
    }.toString()
}

internal fun MangaDetail.readingPriority(
    index: Int, localCatalog: Boolean, pages: MangaChapterPages,
): MangaReadingPriority? {
    if (localCatalog || localOnly || source == "local_cbz" || source.isBlank() || comicId.isBlank()) return null
    // Hybrid manifests can set local_only even when some entries still need the network.
    if (pages.entries.none { !it.local } || pages.staleProcessing) return null
    val current = readingChapters.getOrNull(index)?.id?.takeIf { it.isNotBlank() } ?: return null
    return MangaReadingPriority(source, comicId, current, readingChapters.getOrNull(index + 1)?.id)
}

/** One collector per open reader. A slow hint may finish, then only the latest commit matters. */
internal class MangaReadingPriorityQueue {
    private val latest = MutableStateFlow<MangaReadingPriority?>(null)

    fun commit(hint: MangaReadingPriority?) {
        latest.value = hint
    }

    suspend fun deliver(post: suspend (MangaReadingPriority) -> Unit) {
        latest.collect { hint ->
            if (hint != null) deliveryLock.withLock {
                // Another reader can still be finishing a loopback POST during recreation.
                if (latest.value == hint) {
                    try {
                        post(hint)
                    } catch (_: Exception) {
                        currentCoroutineContext().ensureActive()
                    }
                }
            }
        }
    }

    private companion object {
        val deliveryLock = Mutex()
    }
}
