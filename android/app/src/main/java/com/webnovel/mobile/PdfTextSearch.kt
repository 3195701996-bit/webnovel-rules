package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Paint
import android.graphics.Rect
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File

private data class PdfHit(val page: Int, val text: String, val excerpt: String, val boxes: List<Panel>)
private data class SearchCursor(val page: Int = 1, val offset: Int = 0)
private data class PdfBatch(val hits: List<PdfHit>, val missing: List<Int>, val next: SearchCursor?)

private suspend fun findText(ctx: Context, file: File, q: String, cursor: SearchCursor, pages: Int) =
    withContext(Dispatchers.IO) {
        synchronized(Python::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(ctx.applicationContext))
        }
        val response = JSONObject(Python.getInstance().getModule("engine.pdf_search")
            .callAttr("search_json", file.path, q, cursor.page, cursor.offset, pages).toString())
        val hits = response.getJSONArray("hits")
        val missing = response.getJSONArray("unavailable")
        PdfBatch(List(hits.length()) { i ->
            val hit = hits.getJSONObject(i)
            val boxes = hit.getJSONArray("rects")
            PdfHit(hit.getInt("page"), hit.getString("text"), hit.getString("excerpt"), List(boxes.length()) { n ->
                val rect = boxes.getJSONArray(n)
                val x = rect.getDouble(0)
                val y = rect.getDouble(1)
                Panel(x, y, rect.getDouble(2) - x, rect.getDouble(3) - y)
            })
        }, List(missing.length()) { missing.getInt(it) },
            response.optJSONArray("next")?.let { SearchCursor(it.getInt(0), it.getInt(1)) })
    }

@Composable
private fun HitPage(file: File, hit: PdfHit, modifier: Modifier) {
    var bitmap by remember(file, hit.page) { mutableStateOf<Bitmap?>(null) }
    var failed by remember(file, hit.page) { mutableStateOf(false) }
    LaunchedEffect(file, hit.page) {
        try {
            bitmap = withContext(Dispatchers.IO) { PdfRaster.render(file.path, hit.page).first }
        } catch (e: CancellationException) { throw e } catch (_: Exception) { failed = true }
    }
    val image = bitmap
    DisposableEffect(image) { onDispose { image?.recycle() } }
    val paint = remember { Paint(Paint.FILTER_BITMAP_FLAG) }
    Box(modifier.background(Color.DarkGray), contentAlignment = Alignment.Center) {
        if (image != null) {
            Canvas(Modifier.fillMaxSize().testTag("pdf_hit_page").semantics {
                contentDescription = "第 ${hit.page} 页，命中 ${hit.text}"
            }) {
                val source = Rect(0, 0, image.width, image.height)
                val dest = fitPageViewport(size, source)
                drawContext.canvas.nativeCanvas.drawBitmap(image, source, dest, paint)
                for (rect in hit.boxes) {
                    val origin = Offset(dest.left + dest.width() * rect.x.toFloat(), dest.top + dest.height() * rect.y.toFloat())
                    val extent = Size(dest.width() * rect.w.toFloat(), dest.height() * rect.h.toFloat())
                    drawRect(Color(0x70FFB200), origin, extent)
                    drawRect(Color(0xFF974000), origin, extent, style = androidx.compose.ui.graphics.drawscope.Stroke(1.dp.toPx()))
                }
            }
        } else if (failed) Text("第 ${hit.page} 页无法显示", color = Color.White)
        else CircularProgressIndicator()
    }
}

@Composable
internal fun PdfTextSearch(file: File, pages: Int, onClose: () -> Unit) {
    val context = LocalContext.current
    val focus = androidx.compose.ui.platform.LocalFocusManager.current
    val clipboard = LocalClipboardManager.current
    val scope = rememberCoroutineScope()
    var job by remember { mutableStateOf<Job?>(null) }
    var query by remember { mutableStateOf("") }
    val hits = remember { mutableStateListOf<PdfHit>() }
    val missing = remember { mutableStateListOf<Int>() }
    var cursor by remember { mutableStateOf<SearchCursor?>(null) }
    var status by remember { mutableStateOf("") }
    var active by remember { mutableIntStateOf(-1) }
    var copied by remember(active) { mutableStateOf(false) }

    fun reset() {
        job?.cancel(); job = null
        cursor = null; status = ""; active = -1
        hits.clear(); missing.clear()
    }
    fun load(start: SearchCursor) {
        val term = query.trim()
        job = scope.launch {
            try {
                var at: SearchCursor? = start
                val previous = hits.size
                do {
                    val current = checkNotNull(at)
                    cursor = current
                    status = "正在检索第 ${current.page} 页…"
                    val batch = findText(context, file, term, current, pages)
                    hits.addAll(batch.hits); missing.addAll(batch.missing)
                    at = batch.next; cursor = at
                } while (at != null && hits.size == previous)
                status = when {
                    at != null -> "已找到 ${hits.size} 处，还有原页待检索"
                    missing.size == pages -> "文档没有可检索的文字层"
                    else -> "已检索 ${pages - missing.size} 个有文字的原页，找到 ${hits.size} 处"
                }
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { status = "无法读取该 PDF 的文字层或文件限制提取" }
            job = null
        }
    }
    val validQuery = query.isNotBlank() && query.codePointCount(0, query.length) <= 200
    fun submit() {
        if (validQuery) {
            focus.clearFocus()
            reset()
            load(SearchCursor())
        }
    }
    BackHandler { if (active >= 0) active = -1 else onClose() }
    Column(Modifier.fillMaxSize().background(MaterialTheme.colorScheme.background).safeDrawingPadding().padding(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("PDF 文字检索", Modifier.weight(1f))
            TextButton(onClick = onClose) { Text("返回阅读位置") }
        }
        if (active >= 0) {
            val hit = hits[active]
            Text("第 ${hit.page} 页 · 第 ${active + 1} 处")
            HitPage(file, hit, Modifier.fillMaxWidth().weight(1f))
            SelectionContainer { Text(hit.text) }
            Row {
                TextButton({ active-- }, enabled = active > 0) { Text("上一处") }
                TextButton({ active++ }, enabled = active < hits.lastIndex) { Text("下一处") }
            }
            Row {
                TextButton({ clipboard.setText(AnnotatedString(hit.text)); copied = true }) { Text(if (copied) "已复制" else "复制命中文字") }
                TextButton({ active = -1 }) { Text("结果列表") }
            }
        } else {
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(query, { reset(); query = it }, label = { Text("在原件中查找") },
                    singleLine = true, isError = query.isNotBlank() && !validQuery,
                    keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(imeAction = androidx.compose.ui.text.input.ImeAction.Search),
                    keyboardActions = androidx.compose.foundation.text.KeyboardActions(onSearch = { submit() }),
                    modifier = Modifier.weight(1f))
                Button(::submit, enabled = validQuery) { Text("查找") }
            }
            LazyColumn {
                item { if (status.isNotEmpty()) Text(status) }
                item { if (missing.isNotEmpty()) Text("此页不可检索（无可用文字层）：第 ${missing.joinToString("、")} 页") }
                itemsIndexed(hits) { index, hit ->
                    TextButton({ active = index }, Modifier.fillMaxWidth().testTag("pdf_hit_$index")) {
                        Text("第 ${hit.page} 页 · ${hit.excerpt}", Modifier.fillMaxWidth())
                    }
                }
                item { cursor?.let { next ->
                    if (job == null) TextButton({ load(next) }) { Text("继续查找") }
                } }
            }
        }
    }
}
