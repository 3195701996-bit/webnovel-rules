package com.webnovel.mobile

import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.launch
import org.json.JSONArray

/** The accessibility action belongs to a specific paragraph. It never scrolls the reader. */
@Composable
internal fun rememberSpokenPosition(book: String, chapter: ChapterContent): (Int) -> Boolean {
    val context = LocalContext.current.applicationContext
    val view = LocalView.current
    val scope = rememberCoroutineScope()
    val pages = remember(book, chapter) {
        scope.async(Dispatchers.IO, start = CoroutineStart.LAZY) {
            try {
                val address = chapter.recapAddress ?: return@async emptyList<Pair<Int, String>>()
                synchronized(Python::class.java) {
                    if (!Python.isStarted()) Python.start(AndroidPlatform(context))
                }
                val rows = JSONArray(Python.getInstance().getModule("android_publication_pages")
                    .callAttr("pages", OfflineStore.runtimeDir(context).path, book, chapter.url,
                        address.revision, chapter.index).toString())
                List(rows.length()) { i ->
                    val row = rows.getJSONArray(i)
                    (row.getInt(0) - address.paragraphShift) to row.getString(1)
                }
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { emptyList() }
        }
    }
    val current = remember(pages) { mutableStateOf<Job?>(null) }
    DisposableEffect(pages) { onDispose { pages.cancel(); current.value?.cancel() } }
    return remember(view, pages) {
        { paragraph ->
            current.value?.cancel()
            current.value = scope.launch {
                val preceding = pages.await().filter { it.first <= paragraph }
                val last = preceding.maxOfOrNull { it.first }
                val label = preceding.filter { it.first == last }.map { it.second }.distinct().singleOrNull()
                val message = listOfNotNull(chapter.name, label?.let { "纸书第 ${it} 页" },
                    "第 ${paragraph + 1} 段").joinToString("，")
                @Suppress("DEPRECATION")
                view.announceForAccessibility(message)
            }
            true
        }
    }
}
