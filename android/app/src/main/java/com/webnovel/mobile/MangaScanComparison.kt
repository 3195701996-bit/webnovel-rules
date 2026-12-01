package com.webnovel.mobile

import androidx.compose.foundation.gestures.rememberTransformableState
import androidx.compose.foundation.gestures.transformable
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.window.DialogWindowProvider
import android.graphics.Rect
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import coil.ImageLoader
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import java.io.File
import kotlinx.coroutines.CancellationException

internal class ScanDisplay {
    var applied by mutableStateOf<ScanCopies?>(null)
        private set
    var slot by mutableIntStateOf(-1)

    fun apply(value: ScanCopies?) {
        if (applied !== value) applied?.discard()
        applied = value
    }
}

/** The preview and its applied copy are owned by the current chapter manifest. */
@Composable
internal fun MangaScanComparison(
    state: ScanDisplay, count: Int, number: (Int) -> Int, loader: ImageLoader,
    read: suspend (Int, File) -> Unit, enhance: suspend (ScanCopies) -> Unit, onApply: (Int) -> Unit,
) {
    val slot = state.slot
    if (slot !in 0 until count) return
    val context = LocalContext.current
    val cache = context.cacheDir
    var attempt by remember(slot) { mutableIntStateOf(0) }
    val copies = remember(slot, attempt) { state.applied?.takeIf { it.slot == slot } ?: ScanCopies(cache, slot) }
    var original by remember(copies) { mutableStateOf(false) }
    var enhanced by remember(copies) { mutableStateOf(false) }
    var showEnhanced by remember(copies) { mutableStateOf(true) }
    var problem by remember(copies) { mutableStateOf("") }
    var zoom by remember(slot) { mutableFloatStateOf(1f) }
    var pan by remember(slot) { mutableStateOf(Offset.Zero) }
    DisposableEffect(copies) { onDispose { if (state.applied !== copies) copies.discard() } }
    LaunchedEffect(copies) {
        try {
            if (state.applied !== copies) {
                read(slot, copies.original)
                original = true
                enhance(copies)
                // Decode the returned image before it can replace a readable page.
                val decoded = loader.execute(ImageRequest.Builder(context).data(copies.enhanced)
                    .size(256).memoryCachePolicy(CachePolicy.DISABLED).build())
                check(decoded is coil.request.SuccessResult) { "增强图无法解码，可继续看原画" }
            }
            original = true
            enhanced = true
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            problem = e.message ?: "增强失败，可继续看原画"
        } finally {
            copies.cleanIfDiscarded()
        }
    }

    // A landscape dialog may measure against the full display underneath the system bars.
    // Bound the comparison to the reader window, including split-screen and resized windows.
    val frame = Rect().also { LocalView.current.getWindowVisibleDisplayFrame(it) }
    val windowHeight = with(LocalDensity.current) { frame.height().coerceAtLeast(1).toDp() }
    Dialog(onDismissRequest = { state.slot = -1 }, properties = DialogProperties(usePlatformDefaultWidth = false, decorFitsSystemWindows = false)) {
        val window = (LocalView.current.parent as DialogWindowProvider).window
        SideEffect { window.setLayout(MATCH_PARENT, MATCH_PARENT) }
        Surface(Modifier.fillMaxWidth().heightIn(max = windowHeight).fillMaxHeight().testTag("scan_comparison")) {
            BoxWithConstraints(Modifier.fillMaxSize().safeDrawingPadding()) {
                val sideBySide = maxWidth >= 840.dp && maxHeight >= 600.dp
                val transform = rememberTransformableState { scale, drag, _ ->
                    zoom = (zoom * scale).coerceIn(1f, 4f)
                    pan = if (zoom == 1f) Offset.Zero else pan + drag
                }
                val pane: @Composable (File, String, Boolean, Modifier) -> Unit = { file, label, ready, modifier ->
                    Column(modifier.padding(horizontal = 4.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(label, style = MaterialTheme.typography.labelLarge)
                        BoxWithConstraints(Modifier.fillMaxSize().clipToBounds().transformable(transform),
                            contentAlignment = Alignment.Center) {
                            if (ready) {
                                val limitX = constraints.maxWidth * (zoom - 1f) / 2
                                val limitY = constraints.maxHeight * (zoom - 1f) / 2
                                val ctx = LocalContext.current
                                val model = remember(file, ctx) {
                                    ImageRequest.Builder(ctx).data(file).memoryCachePolicy(CachePolicy.DISABLED).build()
                                }
                                AsyncImage(model, label, imageLoader = loader, contentScale = ContentScale.Fit,
                                    modifier = Modifier.fillMaxSize().testTag(if (label == "原画") "scan_original" else "scan_result")
                                        .graphicsLayer {
                                            scaleX = zoom; scaleY = zoom
                                            translationX = pan.x.coerceIn(-limitX, limitX)
                                            translationY = pan.y.coerceIn(-limitY, limitY)
                                        })
                            }
                        }
                    }
                }
                Column(Modifier.fillMaxSize().padding(8.dp)) {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Text("扫描页增强 · 原第 ${number(slot)} 页",
                            Modifier.weight(1f), style = MaterialTheme.typography.titleMedium)
                        TextButton(onClick = { state.slot = -1 }) { Text("关闭") }
                    }
                    if (problem.isNotBlank()) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(problem, Modifier.weight(1f))
                            TextButton(onClick = { attempt++ }) { Text("重试") }
                        }
                    } else if (!enhanced) Text(if (original) "正在去除细网纹…" else "正在读取原页…")
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        TextButton(onClick = { state.slot-- }, enabled = slot > 0) { Text("上一页") }
                        TextButton(onClick = { zoom = if (zoom == 1f) 2f else 1f; pan = Offset.Zero }) {
                            Text(if (zoom == 1f) "放大细节" else "适合窗口")
                        }
                        TextButton(onClick = { state.slot++ }, enabled = slot + 1 < count) { Text("下一页") }
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        if (state.applied?.slot == slot) TextButton(onClick = {
                            state.apply(null); state.slot = -1
                        }) { Text("恢复本页原画") }
                        Button(onClick = {
                            state.apply(copies); state.slot = -1; onApply(slot)
                        }, enabled = enhanced) { Text("本页使用增强") }
                    }
                    if (sideBySide) Row(Modifier.fillMaxWidth().weight(1f).testTag("scan_split")) {
                        pane(copies.original, "原画", original, Modifier.weight(1f))
                        pane(copies.enhanced, "去网纹", enhanced, Modifier.weight(1f))
                    } else {
                        Row {
                            TextButton(onClick = { showEnhanced = false }, enabled = original && showEnhanced) { Text("看原画") }
                            TextButton(onClick = { showEnhanced = true }, enabled = enhanced && !showEnhanced) { Text("看增强") }
                        }
                        if (showEnhanced && enhanced) pane(copies.enhanced, "去网纹", true, Modifier.weight(1f))
                        else pane(copies.original, "原画", original, Modifier.weight(1f))
                    }
                }
            }
        }
    }
}
