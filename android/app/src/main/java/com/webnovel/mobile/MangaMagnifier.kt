package com.webnovel.mobile

import android.media.ExifInterface
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.BitmapRegionDecoder
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.drawable.BitmapDrawable
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.absoluteOffset
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.asAndroidColorFilter
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.LayoutCoordinates
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import coil.ImageLoader
import coil.request.SuccessResult
import java.io.File
import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlin.math.roundToInt

@Composable
internal fun MangaMagnifierToggle(enabled: Boolean, toggle: () -> Unit) {
    TextButton(onClick = toggle, modifier = Modifier.testTag("manga_magnifier_toggle")) {
        Text(if (enabled) "长按放大镜 · 开" else "长按放大镜 · 关")
    }
}

internal class MangaLensPage(val result: SuccessResult, val bitmap: Bitmap, val fit: Boolean) {
    var coordinates: LayoutCoordinates? = null
}

private data class LensFocus(val page: MangaLensPage, val image: LensRect, val point: Offset) {
    // Keep an edge pixel under the center of the lens when the pointer leaves the page.
    val u get() = mangaLensFocusFraction(point.x, image.left, image.width)
    val v get() = mangaLensFocusFraction(point.y, image.top, image.height)
}

internal class MangaLensPages {
    internal val pages = mutableSetOf<MangaLensPage>()
    var viewport: LayoutCoordinates? = null

    internal fun hit(x: Float, y: Float, previous: MangaLensPage?): Pair<MangaLensPage, LensRect>? {
        val view = viewport?.takeIf { it.isAttached } ?: return null
        var nearest: Pair<MangaLensPage, LensRect>? = null
        for (page in pages) {
            val coords = page.coordinates?.takeIf { it.isAttached } ?: continue
            val origin = view.localPositionOf(coords, Offset.Zero)
            val end = view.localPositionOf(coords, Offset(coords.size.width.toFloat(), coords.size.height.toFloat()))
            val slot = LensRect(origin.x, origin.y, end.x, end.y)
            if (slot.width <= 0 || slot.height <= 0) continue
            val drawable = page.result.drawable
            val image = mangaLensImageRect(slot, drawable.intrinsicWidth, drawable.intrinsicHeight, page.fit)
            if (slot.contains(x, y) && image.contains(x, y)) return page to image
            if (page === previous) nearest = page to image
        }
        // Outside all images, keep inspecting the nearest edge of the last touched page.
        return nearest
    }
}

@Composable
internal fun Modifier.mangaLensPage(pages: MangaLensPages?, result: SuccessResult, fit: Boolean): Modifier {
    if (pages == null) return this
    val bitmap = (result.drawable as? BitmapDrawable)?.bitmap ?: return this
    val page = remember(result, fit) { MangaLensPage(result, bitmap, fit) }
    DisposableEffect(pages, page) {
        pages.pages.add(page)
        onDispose { pages.pages.remove(page) }
    }
    return onGloballyPositioned { page.coordinates = it }
}

@Composable
internal fun MangaMagnifierViewport(
    enabled: Boolean, loader: ImageLoader, modifier: Modifier = Modifier,
    imageFilter: ColorFilter?, pigment: MangaPigment, contentModifier: Modifier, content: @Composable (MangaLensPages?) -> Unit,
) {
    val pages = remember(enabled) { if (enabled) MangaLensPages() else null }
    var focus by remember(pages) { mutableStateOf<LensFocus?>(null) }
    val input = if (pages == null) Modifier else Modifier.onGloballyPositioned { pages.viewport = it }
        .pointerInput(pages) {
            awaitEachGesture {
                val down = awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
                var position = down.position
                // Leave DOWN, short taps, a second finger and drags before the timeout to the reader.
                val ended = withTimeoutOrNull(viewConfiguration.longPressTimeoutMillis) {
                    do {
                        val change = awaitPointerEvent(PointerEventPass.Initial).changes.singleOrNull() ?: break
                        position = change.position
                        if (change.id != down.id || !change.pressed ||
                            (position - down.position).getDistance() > viewConfiguration.touchSlop) break
                    } while (true)
                    true
                }
                if (ended == true) return@awaitEachGesture
                // After a fling the placeholder under DOWN may decode during the hold.
                var target = pages.hit(position.x, position.y, null) ?: return@awaitEachGesture
                try {
                    focus = LensFocus(target.first, target.second, position)
                    do {
                        val event = awaitPointerEvent(PointerEventPass.Initial)
                        // Own UP as well, even if the finger ends in the central toolbar hot zone.
                        event.changes.forEach { it.consume() }
                        val finger = event.changes.singleOrNull()
                        if (finger == null || finger.id != down.id || !finger.pressed) {
                            focus = null
                            // A second pointer cancels the lens. Drain this gesture through its final UP.
                            var remaining = event
                            while (remaining.changes.any { it.pressed }) {
                                remaining = awaitPointerEvent(PointerEventPass.Initial)
                                remaining.changes.forEach { it.consume() }
                            }
                            break
                        }
                        position = finger.position
                        target = pages.hit(position.x, position.y, target.first) ?: break
                        focus = LensFocus(target.first, target.second, position)
                    } while (true)
                } finally {
                    focus = null
                }
            }
        }
    Box(modifier.fillMaxSize().then(input)) {
        Box(contentModifier) { content(pages) }
        val active = focus
        val size = pages?.viewport?.takeIf { it.isAttached }?.size
        if (active != null && size != null && size.width > 0 && size.height > 0) {
            val density = LocalDensity.current
            val window = with(density) { mangaLensWindow(active.point.x, active.point.y,
                size.width, size.height, 128.dp.roundToPx(), 16.dp.toPx()) }
            MangaLensImage(active, window, loader, imageFilter, pigment)
        }
    }
}

private data class LensTile(val bitmap: Bitmap, val bounds: LensRect)

// Map encoded pixel edges to Coil's upright image, including mirrored EXIF orientations.
private fun uprightTransform(file: File, bounds: RectF): Matrix {
    val orientation = ExifInterface(file.path).getAttributeInt(ExifInterface.TAG_ORIENTATION,
        ExifInterface.ORIENTATION_NORMAL)
    val rotation = when (orientation) {
        ExifInterface.ORIENTATION_ROTATE_90, ExifInterface.ORIENTATION_TRANSVERSE -> 90
        ExifInterface.ORIENTATION_ROTATE_180, ExifInterface.ORIENTATION_FLIP_VERTICAL -> 180
        ExifInterface.ORIENTATION_ROTATE_270, ExifInterface.ORIENTATION_TRANSPOSE -> 270
        else -> 0
    }
    val flipped = orientation == ExifInterface.ORIENTATION_FLIP_HORIZONTAL ||
        orientation == ExifInterface.ORIENTATION_FLIP_VERTICAL ||
        orientation == ExifInterface.ORIENTATION_TRANSPOSE || orientation == ExifInterface.ORIENTATION_TRANSVERSE
    return Matrix().apply {
        if (flipped) setScale(-1f, 1f)
        postRotate(rotation.toFloat())
        mapRect(bounds)
        postTranslate(-bounds.left, -bounds.top)
    }
}

@Suppress("DEPRECATION") // The one-argument region decoder constructor requires API 31.
private suspend fun readLensTiles(file: File, diameter: Float, focus: () -> LensFocus, publish: (LensTile) -> Unit) {
    val decoder = BitmapRegionDecoder.newInstance(file.path, false) ?: return
    try {
        val bounds = RectF(0f, 0f, decoder.width.toFloat(), decoder.height.toFloat())
        val orient = uprightTransform(file, bounds)
        val w = bounds.width().roundToInt()
        val h = bounds.height().roundToInt()
        val inverse = Matrix().also { orient.invert(it) }
        snapshotFlow {
            val f = focus()
            mangaLensTile(f.u, f.v, f.image, diameter / 2f, w, h)
        }.collect { region ->
            val box = RectF(region.left.toFloat(), region.top.toFloat(), region.right.toFloat(), region.bottom.toFloat())
            inverse.mapRect(box)
            val raw = Rect().also { box.round(it) }
            val target = (diameter * 2).roundToInt().coerceAtLeast(1)
            val ratio = maxOf(raw.width(), raw.height()) / target
            val options = BitmapFactory.Options().apply { inSampleSize = Integer.highestOneBit(ratio).coerceAtLeast(1) }
            val decoded = decoder.decodeRegion(raw, options) ?: return@collect
            val oriented = if (orient.isIdentity) decoded else
                Bitmap.createBitmap(decoded, 0, 0, decoded.width, decoded.height, orient, false)
            publish(LensTile(oriented, LensRect(region.left.toFloat() / w, region.top.toFloat() / h,
                region.right.toFloat() / w, region.bottom.toFloat() / h)))
        }
    } finally {
        decoder.recycle()
    }
}

/** Draw the decoded preview immediately. If Coil sampled it, resolve a small region of the
 * original file/cached response on IO. The reader never requests an extra network copy. */
@OptIn(coil.annotation.ExperimentalCoilApi::class)
@Composable
private fun MangaLensImage(focus: LensFocus, window: LensRect, loader: ImageLoader, imageFilter: ColorFilter?, pigment: MangaPigment) {
    val latest by rememberUpdatedState(focus)
    var tile by remember(focus.page) { mutableStateOf<LensTile?>(null) }
    LaunchedEffect(focus.page, window.width, loader) {
        val result = focus.page.result
        if (!result.isSampled) return@LaunchedEffect
        withContext(Dispatchers.IO) {
            suspend fun read(file: File) = readLensTiles(file, window.width, { latest }) { tile = it }
            try {
                val file = result.request.data as? File
                if (file != null) read(file) else {
                    val key = result.diskCacheKey ?: result.request.diskCacheKey
                    if (key != null) loader.diskCache?.openSnapshot(key)?.use { read(it.data.toFile()) }
                }
            } catch (_: IOException) {
                // The cache entry may have expired, or the format may have no region decoder.
            } catch (_: IllegalArgumentException) {
                // Unsupported encoded page. The already displayed bitmap remains available.
            }
        }
    }
    val size = with(LocalDensity.current) { window.width.toDp() }
    val paint = remember(imageFilter) {
        Paint(Paint.FILTER_BITMAP_FLAG).apply { colorFilter = imageFilter?.asAndroidColorFilter() }
    }
    Canvas(Modifier.absoluteOffset { IntOffset(window.left.toInt(), window.top.toInt()) }
        .size(size).clip(CircleShape).testTag("manga_magnifier_lens")) {
        drawCircle(Color.DarkGray)
        val projection = mangaLensProjection(focus.u, focus.v, focus.image, window.width)
        fun draw(bitmap: Bitmap, rect: LensRect) {
            pigment.draw(drawContext.canvas.nativeCanvas, bitmap, null,
                RectF(rect.left, rect.top, rect.right, rect.bottom), paint)
        }
        draw(focus.page.bitmap, projection)
        tile?.let { draw(it.bitmap, projection.project(it.bounds)) }
        drawCircle(Color.White, radius = center.x - 1.dp.toPx(), style = Stroke(2.dp.toPx()))
    }
}
