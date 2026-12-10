package com.webnovel.mobile

import android.content.Context
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import coil.ImageLoader
import coil.compose.AsyncImage
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File
import kotlin.math.roundToInt

internal fun scanLabel(side: String) = when (side) {
    "left" -> "左半"
    "right" -> "右半"
    else -> ""
}

internal fun scanAnchor(ctx: Context, book: String, chapter: String, page: Int): String =
    ctx.getSharedPreferences("scan_halves", Context.MODE_PRIVATE).getString("$book/$chapter/$page", "").orEmpty()

internal fun setScanAnchor(ctx: Context, book: String, chapter: String, page: Int, side: String) {
    val prefs = ctx.getSharedPreferences("scan_halves", Context.MODE_PRIVATE)
    val key = "$book/$chapter/$page"
    if (prefs.getString(key, "") != side) prefs.edit().putString(key, side).apply()
}

internal fun scanDiskLeaves(directory: File?, rows: List<DiskSpread>): List<DiskSpread> {
    if (directory == null) return rows
    val record = File(directory, ".scan-halves.json")
    if (!record.isFile) return rows
    val plans = JSONObject(record.readText())
    return rows.flatMap { row ->
        val plan = plans.optJSONObject(row.first.toString())
        if (row.side.isNotEmpty() || plan == null) listOf(row)
        else {
            val first = plan.getString("first")
            listOf(first, if (first == "left") "right" else "left").map { side ->
                val image = File(directory, ".scan-halves/${row.first}-${plan.getInt("seam")}-$side.png")
                check(image.isFile) { "缺少半页裁图，请重新保存分缝" }
                DiskSpread(image, row.first, scanSide = side)
            }
        }
    }
}

internal fun scanEngine(ctx: Context, module: String = "scan_halves") = synchronized(Python::class.java) {
    if (!Python.isStarted()) Python.start(AndroidPlatform(ctx.applicationContext))
    Python.getInstance().getModule("engine.manga.$module")
}

@Composable
internal fun MangaScanHalves(directory: File, page: Int, side: String, rtl: Boolean, loader: ImageLoader,
                            close: () -> Unit, read: (Int, String) -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var data by remember(directory, page) { mutableStateOf<JSONObject?>(null) }
    var seam by rememberSaveable(directory.path, page) { mutableStateOf("") }
    var first by rememberSaveable(directory.path, page) { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val original = remember(directory, page) {
        directory.listFiles()?.firstOrNull { it.nameWithoutExtension.toIntOrNull() == page - 1 }
    }
    suspend fun refresh() {
        val result = withContext(Dispatchers.IO) {
            JSONObject(scanEngine(ctx).callAttr("android_inspect", directory.path, page).toString())
        }
        data = result
        val plan = result.optJSONObject("plan")
        if (seam.isEmpty()) seam = (plan?.getInt("seam") ?: (result.getInt("width") / 2)).toString()
        if (first.isEmpty()) first = plan?.getString("first") ?: if (rtl) "right" else "left"
    }
    LaunchedEffect(directory, page) {
        try { refresh() } catch (e: CancellationException) { throw e } catch (e: Exception) { error = e.message.orEmpty() }
    }
    fun runTask(block: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch {
            try { error = ""; block() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "操作失败" }
            finally { busy = false }
        }
    }
    val save = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/vnd.comicbook+zip")) { uri ->
        if (uri != null) runTask {
            withContext(Dispatchers.IO) {
                val tmp = File.createTempFile("scan-halves-", ".cbz", ctx.cacheDir)
                try {
                    scanEngine(ctx).callAttr("android_export", directory.parent, tmp.path)
                    requireNotNull(ctx.contentResolver.openOutputStream(uri, "wt")).use { out ->
                        tmp.inputStream().use { it.copyTo(out) }
                    }
                } finally { tmp.delete() }
            }
            error = "已保存分半版 CBZ"
        }
    }
    fun edit(action: String) = runTask {
        val body = JSONObject().put("action", action).put("first", first).put("seam", seam.toIntOrNull())
            .put("side", side).put("previous", data?.optJSONObject("plan") ?: JSONObject.NULL)
        withContext(Dispatchers.IO) { scanEngine(ctx).callAttr("android_edit", directory.path, page, body.toString()) }
        if (action == "mark") refresh() else read(page, if (action == "remove") "" else first)
    }
    AlertDialog(onDismissRequest = { if (!busy) close() }, title = { Text("扫描跨页分半") },
        text = { Column(Modifier.verticalScroll(rememberScrollState())) {
            BoxWithConstraints(Modifier.fillMaxWidth().height(140.dp), contentAlignment = Alignment.Center) {
                val width = data?.optInt("width") ?: 0
                val height = data?.optInt("height") ?: 0
                if (width > 0 && height > 0) {
                    val ratio = width.toFloat() / height
                    val viewWidth = minOf(maxWidth, maxHeight * ratio)
                    Box(Modifier.size(viewWidth, viewWidth / ratio)) {
                        AsyncImage(model = original, imageLoader = loader, contentDescription = "原页整图预览",
                            modifier = Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
                        if (data?.optBoolean("eligible") == true) Canvas(Modifier.matchParentSize()
                            .pointerInput(width, busy) {
                                if (!busy) detectTapGestures { point ->
                                    seam = (point.x / size.width * width).roundToInt().coerceIn(1, width - 1).toString()
                                }
                            }) {
                            seam.toIntOrNull()?.takeIf { it in 1 until width }?.let { pixel ->
                                val x = size.width * pixel / width
                                drawLine(Color.White, Offset(x, 0f), Offset(x, size.height), 3.dp.toPx())
                                drawLine(Color.DarkGray, Offset(x, 0f), Offset(x, size.height), 1.dp.toPx())
                            }
                        }
                    }
                }
            }
            data?.let { result ->
                val plan = result.optJSONObject("plan")
                val width = result.getInt("width")
                Text("原第 $page 页 · $width × ${result.getInt("height")} ${scanLabel(side)}")
                if (result.getBoolean("eligible")) {
                    OutlinedTextField(value = seam, onValueChange = { seam = it }, enabled = !busy, singleLine = true,
                        label = { Text("分缝（距左边缘的像素）") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                    Row {
                        listOf("left" to "左开", "right" to "右开").forEach { (value, label) ->
                            FilterChip(selected = first == value, onClick = { first = value }, enabled = !busy, label = { Text(label) })
                        }
                    }
                    Button(onClick = { edit("split") }, enabled = !busy && seam.toIntOrNull() in 1 until width) { Text("保存分半") }
                } else Text("当前页不能分半")
                if (plan != null) {
                    TextButton(onClick = { edit("remove") }, enabled = !busy) { Text("取消分半") }
                    if (side.isNotEmpty()) {
                        val marked = plan.getJSONArray("marks").let { a -> (0 until a.length()).any { a.getString(it) == side } }
                        TextButton(onClick = { edit("mark") }, enabled = !busy) { Text((if (marked) "移除" else "添加") + scanLabel(side) + "书签") }
                    }
                }
                val marks = result.getJSONArray("marks")
                for (i in 0 until marks.length()) {
                    val mark = marks.getJSONObject(i)
                    val n = mark.getInt("page")
                    val physical = mark.getString("side")
                    TextButton(onClick = { read(n, physical) }, enabled = !busy) { Text("到原第 $n 页${scanLabel(physical)}书签") }
                }
                TextButton(onClick = { save.launch("扫描分半版.cbz") }, enabled = !busy) { Text("另存分半版 CBZ") }
            }
            if (error.isNotEmpty()) Text(error)
        } }, confirmButton = { TextButton(onClick = close, enabled = !busy) { Text("返回当前阅读位置") } })
}
