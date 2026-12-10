package com.webnovel.mobile

import android.graphics.Bitmap
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import android.graphics.Paint
import android.graphics.Rect
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.clickable
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalAccessibilityManager
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import java.io.ByteArrayOutputStream
import java.io.File
import kotlin.math.roundToInt
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.coroutines.delay
import org.json.JSONObject

private val pdfKey = Regex("local_pdf_[a-f0-9]{64}")
internal fun isLocalPdf(key: String) = pdfKey.matches(key)
internal fun pdfBookKey(dest: Dest): String? = when (dest) {
    is Dest.Detail -> dest.key
    is Dest.OfflineNovel -> dest.key
    is Dest.Novel -> dest.key
    else -> null
}?.takeIf(::isLocalPdf)

private data class PdfFrame(val image: Bitmap, val pages: Int, val title: String)

/** Shared by the native reader and the on-device diagnostic Web reader. */
internal object PdfRaster {
    private fun <T> withDocument(path: String, read: (PdfRenderer) -> T): T {
        val fd = ParcelFileDescriptor.open(File(path), ParcelFileDescriptor.MODE_READ_ONLY)
        val doc = try { PdfRenderer(fd) } catch (e: Exception) { fd.close(); throw e }
        return doc.use(read)
    }

    @JvmStatic fun pageCount(path: String) = withDocument(path) { it.pageCount }

    fun render(path: String, number: Int) = withDocument(path) { doc ->
        require(number in 1..doc.pageCount)
        doc.openPage(number - 1).use { page ->
            val scale = 1800f / maxOf(page.width, page.height)
            val image = Bitmap.createBitmap((page.width * scale).roundToInt().coerceAtLeast(1),
                (page.height * scale).roundToInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888)
            image.eraseColor(android.graphics.Color.WHITE)
            // The native page transform includes the PDF crop and intrinsic rotation.
            page.render(image, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
            image to doc.pageCount
        }
    }

    @JvmStatic fun pagePng(path: String, number: Int): ByteArray {
        val (image, _) = render(path, number)
        try {
            return ByteArrayOutputStream().use { out ->
                check(image.compress(Bitmap.CompressFormat.PNG, 100, out))
                out.toByteArray()
            }
        } finally { image.recycle() }
    }
}

private fun renderPdf(dir: File, number: Int): PdfFrame {
    val title = JSONObject(File(dir, "_state.json").readText()).getJSONObject("book").getString("name")
    val (image, pages) = PdfRaster.render(File(dir, "original.pdf").path, number)
    return PdfFrame(image, pages, title)
}

@Composable
internal fun PdfColumnReader(key: String, privateReading: Boolean, onBack: () -> Unit) {
    val context = LocalContext.current
    val prefs = remember(context) { context.getSharedPreferences("pdf_positions", 0) }
    val saved = remember(key, privateReading) {
        if (privateReading) null else prefs.getString(key, null)?.split(',')
    }
    var page by rememberSaveable(key) { mutableIntStateOf(saved?.getOrNull(0)?.toIntOrNull()?.takeIf { it in 1..4096 } ?: 1) }
    var slot by rememberSaveable(key) { mutableIntStateOf(saved?.getOrNull(1)?.toIntOrNull()?.coerceIn(0, 3) ?: 0) }
    var columns by rememberSaveable(key) { mutableStateOf(saved?.getOrNull(2) == "true") }
    var overview by rememberSaveable(key) { mutableStateOf(false) }
    var retry by remember { mutableIntStateOf(0) }
    var result by remember(key, page, retry) { mutableStateOf<Result<PdfFrame>?>(null) }
    LaunchedEffect(key, page, retry) {
        try {
            result = Result.success(withContext(Dispatchers.IO) {
                renderPdf(File(OfflineStore.runtimeDir(context), "books/$key"), page)
            })
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { result = Result.failure(e) }
    }
    val frame = result?.getOrNull()
    DisposableEffect(frame) {
        onDispose { frame?.image?.recycle() }
    }
    var seeking by remember(key) { mutableStateOf<Float?>(null) }
    LaunchedEffect(key, page, slot, columns, frame) {
        if (frame != null && !privateReading) prefs.edit().putString(key, "$page,$slot,$columns").apply()
    }
    val part = columns && !overview
    val crop = remember(frame, part, slot) {
        frame?.image?.let {
            if (part) Panel((slot / 2) * .5, (slot % 2) * .5, .5, .5).pixels(it)
            else Rect(0, 0, it.width, it.height)
        }
    }
    val paint = remember { Paint(Paint.FILTER_BITMAP_FLAG) }
    val section = if (part) listOf("左上", "左下", "右上", "右下")[slot] else "整页"
    fun move(delta: Int) {
        if (part) {
            val next = (page - 1) * 4 + slot + delta
            page = next / 4 + 1
            slot = next % 4
        } else { page += delta; slot = 0 }
    }
    var searching by rememberSaveable(key) { mutableStateOf(false) }
    var controls by remember(key) { mutableStateOf(false) }
    val density = LocalDensity.current.density
    val controlsTimeout = LocalAccessibilityManager.current?.calculateRecommendedTimeoutMillis(
        4000L, containsControls = true
    ) ?: 4000L
    LaunchedEffect(controls, searching, seeking, frame, page, slot, columns, overview, controlsTimeout) {
        if (controls && !searching && seeking == null && frame != null) {
            delay(controlsTimeout)
            controls = false
        }
    }
    BackHandler(enabled = controls && !searching) { controls = false }
    val previous = frame != null && !overview && (page > 1 || part && slot > 0)
    val next = frame != null && !overview && (page < frame.pages || part && slot < 3)
    if (searching && frame != null) {
        PdfTextSearch(File(OfflineStore.runtimeDir(context), "books/$key/original.pdf"), frame.pages) { searching = false }
        return
    }
    Column(Modifier.fillMaxSize().safeDrawingPadding()) {
        if (controls || result?.isFailure == true) Row(verticalAlignment = Alignment.CenterVertically) {
            TextButton(onClick = onBack) { Text("返回书架") }
            if (overview) TextButton(onClick = { overview = false; columns = false }) { Text("整页翻页") }
            TextButton(onClick = { searching = true }, enabled = frame != null) { Text("查找文字") }
            Text(frame?.title ?: "PDF 阅读", maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Box(Modifier.fillMaxWidth().weight(1f).background(Color.DarkGray)
            .pointerInput(frame, previous, next, controls, page, slot, columns, overview) {
                detectTapGestures { tap ->
                    if (isReaderControlHotZone(tap.x, tap.y, size.width.toFloat(), size.height.toFloat(), density)) {
                        controls = !controls
                    } else if (tap.x < size.width / 3f && previous) move(-1)
                    else if (tap.x > size.width * 2f / 3f && next) move(1)
                }
            }, contentAlignment = Alignment.Center) {
            if (frame != null && crop != null) {
                Canvas(Modifier.fillMaxSize().testTag("pdf_page").semantics { contentDescription = section }) {
                    drawContext.canvas.nativeCanvas.drawBitmap(frame.image, crop, fitPageViewport(size, crop), paint)
                }
            }
            else if (result?.isFailure == true) Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text("第 ${page} 页无法显示", color = Color.White)
                Button(onClick = { retry++ }) { Text("重新读取") }
                if (page > 1) TextButton(onClick = { page = 1; slot = 0 }) { Text("返回首页") }
            } else CircularProgressIndicator()
            if (frame != null) Box(Modifier.align(Alignment.Center).widthIn(max = 96.dp).heightIn(max = 96.dp)
                .fillMaxWidth(.22f).fillMaxHeight(.14f).testTag("pdf_controls_toggle")
                .clickable(onClickLabel = if (controls) "隐藏阅读工具" else "显示阅读工具") { controls = !controls }
                .semantics { contentDescription = "PDF 阅读工具" })
        }
        if (controls && frame != null) {
            Text(
                seeking?.let { "跳到第 ${it.roundToInt() + 1} / ${frame.pages} 页" }
                    ?: "第 $page / ${frame.pages} 页 · $section",
                Modifier.align(Alignment.CenterHorizontally)
            )
            Slider(
                value = seeking ?: (page - 1).toFloat(),
                onValueChange = { seeking = it },
                onValueChangeFinished = {
                    seeking?.let { page = it.roundToInt() + 1; slot = 0; overview = false }
                    seeking = null
                },
                valueRange = 0f..maxOf(1, frame.pages - 1).toFloat(),
                enabled = frame.pages > 1,
                modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp)
                    .testTag("pdf_progress").semantics { contentDescription = "PDF 原页进度" }
            )
        }
        if (controls) Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
            TextButton(onClick = { move(-1) }, enabled = previous) { Text("上一步") }
            TextButton(onClick = { if (columns) overview = !overview else columns = true }, enabled = frame != null) {
                Text(if (overview) "返回原栏" else if (columns) "查看整页" else "双栏阅读")
            }
            TextButton(onClick = { move(1) }, enabled = next) { Text("下一步") }
        }
    }
}
