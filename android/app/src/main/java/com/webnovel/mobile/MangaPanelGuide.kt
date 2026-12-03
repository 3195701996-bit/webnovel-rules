package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.drawable.BitmapDrawable
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.asAndroidColorFilter
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.input.key.*
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.DialogWindowProvider
import coil.request.SuccessResult
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.roundToInt
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject

internal data class Panel(val x: Double, val y: Double, val w: Double, val h: Double) {
    fun pixels(b: Bitmap) = Rect(floor(x * b.width).toInt(), floor(y * b.height).toInt(),
        ceil((x + w) * b.width).toInt().coerceAtMost(b.width),
        ceil((y + h) * b.height).toInt().coerceAtMost(b.height))
}

internal fun fitPageViewport(size: Size, crop: Rect): RectF {
    val scale = minOf(size.width / crop.width(), size.height / crop.height())
    val width = (crop.width() * scale).roundToInt().coerceAtLeast(1)
    val height = (crop.height() * scale).roundToInt().coerceAtLeast(1)
    val x = ((size.width.toInt() - width) / 2).toFloat()
    val y = ((size.height.toInt() - height) / 2).toFloat()
    return RectF(x, y, x + width, y + height)
}

private val panelClient = OkHttpClient.Builder().followRedirects(false).followSslRedirects(false)
    .callTimeout(15, TimeUnit.SECONDS).build()

internal fun JSONObject.panelBounds(): Panel {
    val b = Panel(getDouble("x"), getDouble("y"), getDouble("w"), getDouble("h"))
    require(b.x >= 0 && b.x < 1 && b.y >= 0 && b.y < 1 && b.w > 0 && b.h > 0 &&
        b.x + b.w <= 1.000001 && b.y + b.h <= 1.000001)
    return b
}

internal fun orderedPanels(rows: JSONArray) = List(rows.length()) { rows.getJSONObject(it).panelBounds() }

private suspend fun recognize(ctx: Context, ep: EngineEndpoint?, bitmap: Bitmap, rtl: Boolean): List<Panel> {
    val jpeg = withContext(Dispatchers.Default) {
        val scale = minOf(1.0, 960.0 / maxOf(bitmap.width, bitmap.height))
        val small = Bitmap.createBitmap((bitmap.width * scale).roundToInt().coerceAtLeast(1),
            (bitmap.height * scale).roundToInt().coerceAtLeast(1), Bitmap.Config.ARGB_8888)
        val canvas = android.graphics.Canvas(small)
        canvas.drawColor(android.graphics.Color.WHITE)
        canvas.drawBitmap(bitmap, null, Rect(0, 0, small.width, small.height),
            android.graphics.Paint(android.graphics.Paint.FILTER_BITMAP_FLAG))
        try {
            ByteArrayOutputStream().use {
                check(small.compress(Bitmap.CompressFormat.JPEG, 90, it) && it.size() in 1..2 * 1024 * 1024)
                it.toByteArray()
            }
        } finally { small.recycle() }
    }
    val direction = if (rtl) "rtl" else "ltr"
    if (ep == null) return withContext(Dispatchers.Default) {
        // The disk-only reader also works with its HTTP service stopped.
        synchronized(Python::class.java) {
            if (!Python.isStarted()) Python.start(AndroidPlatform(ctx.applicationContext))
        }
        val py = Python.getInstance()
        val bytes = py.getBuiltins().callAttr("bytes", jpeg)
        val found = py.getModule("engine.manga.guided_panels").callAttr("detect", bytes, direction)
        orderedPanels(JSONArray(py.getModule("json").callAttr("dumps", found).toString()))
    }
    val request = Request.Builder().url(ep.origin + "/api/manga/panels?direction=" + direction)
        .header("X-Mobile-Token", ep.token).post(jpeg.toRequestBody("image/jpeg".toMediaType())).build()
    return suspendCancellableCoroutine { result ->
        val call = panelClient.newCall(request)
        result.invokeOnCancellation { call.cancel() }
        call.enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) = result.resumeWithException(e)
            override fun onResponse(call: Call, response: Response) {
                try {
                    val boxes = response.use {
                        check(it.isSuccessful)
                        val body = it.peekBody(256 * 1024L).string()
                        val o = JSONObject(body)
                        check(o.getBoolean("ok") && o.getString("direction") == direction)
                        orderedPanels(o.getJSONArray("panels"))
                    }
                    result.resume(boxes)
                } catch (e: Exception) { result.resumeWithException(e) }
            }
        })
    }
}

/** Retain only images actually composed by the reader. Leaving the viewport drops the reference. */
internal class MangaPanelGuide {
    var dialogueSlot by mutableIntStateOf(-1)
    var slot by mutableIntStateOf(-1)
        private set
    var fromEnd by mutableStateOf(false)
        private set
    val displayed = mutableStateMapOf<Int, Bitmap>()

    var lastShown by mutableIntStateOf(-1)
        private set

    fun start(index: Int) {
        lastShown = index
        select(index)
    }

    fun confirm(index: Int) {
        if (slot == index) lastShown = index
    }

    fun select(index: Int, backwards: Boolean = false) {
        fromEnd = backwards
        slot = index
    }

    @Composable fun Track(index: Int, result: SuccessResult) {
        val bitmap = (result.drawable as? BitmapDrawable)?.bitmap ?: return
        DisposableEffect(this, index, bitmap) {
            displayed[index] = bitmap
            onDispose { if (displayed[index] === bitmap) displayed.remove(index) }
        }
    }
}

@Composable
internal fun PanelGuideButton(guide: MangaPanelGuide, index: Int, onOpen: () -> Unit) {
    TextButton(onClick = { onOpen(); guide.start(index) }, enabled = guide.displayed[index] != null,
        modifier = Modifier.testTag("panel_guide_open")) { Text("逐格导读") }
    TextButton(onClick = { onOpen(); guide.dialogueSlot = index }, enabled = guide.displayed[index] != null,
        modifier = Modifier.testTag("dialogue_open")) { Text("对白气泡") }
}

@Composable
internal fun MangaPanelDialog(guide: MangaPanelGuide, count: Int, original: (Int) -> Int,
    ep: EngineEndpoint?, rtl: Boolean, filter: ColorFilter?, pigment: MangaPigment,
    refresh: MangaEinkRefresh, chapter: String, publisher: suspend (Int) -> PublisherPage? = { null }, seek: (Int) -> Unit) {
    val dialogue = guide.dialogueSlot
    if (dialogue in 0 until count) {
        val image = guide.displayed[dialogue]
        if (image == null) LaunchedEffect(dialogue) { guide.dialogueSlot = -1 }
        else key(guide, dialogue, image, original(dialogue)) {
            MangaDialogueDialog(image, original(dialogue), rtl) { guide.dialogueSlot = -1 }
        }
    }
    if (guide.slot !in 0 until count) return
    val ctx = LocalContext.current
    var language by remember(guide) { mutableStateOf("") }
    val slot = guide.slot
    val bitmap = guide.displayed[slot]
    val close = {
        if (guide.lastShown >= 0 && guide.lastShown != guide.slot) seek(guide.lastShown)
        guide.select(-1)
    }
    val frame = Rect().also { LocalView.current.getWindowVisibleDisplayFrame(it) }
    val windowHeight = with(LocalDensity.current) { frame.height().coerceAtLeast(1).toDp() }
    Dialog(onDismissRequest = close, properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        val window = (LocalView.current.parent as DialogWindowProvider).window
        SideEffect { window.setLayout(MATCH_PARENT, MATCH_PARENT) }
        key(slot, bitmap, rtl, ep) {
            var authored by remember { mutableStateOf<PublisherPage?>(null) }
            var panels by remember { mutableStateOf(emptyList<Panel>()) }
            var index by remember { mutableIntStateOf(0) }
            var message by remember { mutableStateOf(if (bitmap == null) "等候页图，可返回整页查看加载状态" else "正在读取画格") }
            LaunchedEffect(Unit) {
                if (bitmap == null) return@LaunchedEffect
                guide.confirm(slot)
                try {
                    authored = publisher(slot)
                    val boxes = authored?.frames ?: recognize(ctx, ep, bitmap, rtl)
                    panels = boxes
                    index = if (guide.fromEnd && boxes.isNotEmpty()) boxes.lastIndex else 0
                    message = if (authored != null && boxes.isEmpty()) "本页没有可用的出版者分镜，显示整页" else if (boxes.isEmpty()) "未识别到画格，显示整页" else ""
                } catch (e: CancellationException) { throw e }
                catch (_: Exception) { message = "识别暂不可用，显示整页" }
            }
            fun canStep(step: Int) = index + step in panels.indices || slot + step in 0 until count
            fun step(delta: Int) {
                if (slot != guide.slot || !canStep(delta)) return
                if (index + delta in panels.indices) index += delta
                else {
                    guide.select(slot + delta, backwards = delta < 0)
                    seek(slot + delta)
                }
            }
            val number = original(slot)
            EinkPageDisplayed(refresh, chapter, number.takeIf { bitmap != null })
            val position = if (panels.isEmpty()) "第 ${number} 页" else "第 ${number} 页 · 第 ${index + 1}/${panels.size} 格"
            val frameBox = panels.getOrNull(index) ?: Panel(0.0, 0.0, 1.0, 1.0)
            val areas = remember(authored, language, frameBox) {
                authored?.layers?.get(language).orEmpty().filter { it.intersects(frameBox) }
            }
            val move by rememberUpdatedState(::step)
            val imageFocus = remember { FocusRequester() }
            LaunchedEffect(imageFocus) { imageFocus.requestFocus() }
            Column(Modifier.fillMaxWidth().heightIn(max = windowHeight).fillMaxHeight().background(Color.Black).safeDrawingPadding().testTag("panel_guide")
                .onPreviewKeyEvent { event ->
                    val delta = when (event.key) {
                        Key.PageDown -> 1
                        Key.PageUp -> -1
                        Key.DirectionRight -> if (rtl) -1 else 1
                        Key.DirectionLeft -> if (rtl) 1 else -1
                        else -> return@onPreviewKeyEvent false
                    }
                    if (event.type == KeyEventType.KeyUp) move(delta)
                    true
                }) {
                Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(position, Modifier.weight(1f).testTag("panel_position"), color = Color.White)
                    authored?.let { PublisherLanguage(it, language) { value -> language = value } }
                    TextButton(onClick = close) { Text("返回整页", color = Color.White) }
                }
                Box(Modifier.weight(1f).fillMaxWidth().focusRequester(imageFocus).focusable().pointerInput(rtl) {
                    var travel = 0f
                    detectHorizontalDragGestures(onDragStart = { travel = 0f }, onDragEnd = {
                        if (abs(travel) >= 48.dp.toPx()) move(if ((travel < 0) != rtl) 1 else -1)
                    }) { change, dx -> change.consume(); travel += dx }
                }, contentAlignment = Alignment.Center) {
                    if (bitmap != null) {
                        val crop = panels.getOrNull(index)?.pixels(bitmap) ?: Rect(0, 0, bitmap.width, bitmap.height)
                        val paint = remember(filter) { Paint(Paint.FILTER_BITMAP_FLAG).apply { colorFilter = filter?.asAndroidColorFilter() } }
                        Canvas(Modifier.fillMaxSize().testTag("panel_pixels").semantics { contentDescription = position }) {
                            val dest = fitPageViewport(size, crop)
                            val canvas = drawContext.canvas.nativeCanvas
                            val outline = authored?.outlines?.getOrNull(index)
                            val save = canvas.save()
                            if (outline != null) canvas.clipPath(publisherPath(outline, frameBox, dest))
                            pigment.draw(canvas, bitmap, crop, dest, paint)
                            if (areas.isNotEmpty()) drawPublisherAreas(canvas, dest, frameBox, areas, density)
                            canvas.restoreToCount(save)
                        }
                    }
                }
                authored?.let { PublisherTranscript(areas, it, language) }
                if (message.isNotEmpty()) Text(message, Modifier.padding(horizontal = 12.dp), color = Color.White)
                Row(Modifier.fillMaxWidth().padding(horizontal = 8.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                    for (delta in if (rtl) listOf(1, -1) else listOf(-1, 1)) {
                        TextButton(onClick = { step(delta) }, enabled = canStep(delta)) {
                            Text(if (delta < 0) "上一格" else "下一格", color = if (canStep(delta)) Color.White else Color.Gray)
                        }
                    }
                }
            }
        }
    }
}
