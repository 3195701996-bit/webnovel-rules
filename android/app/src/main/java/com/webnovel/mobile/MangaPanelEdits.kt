package com.webnovel.mobile

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import coil.ImageLoader
import coil.compose.AsyncImage
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import kotlin.math.roundToInt

@Composable
internal fun MangaPanelEdits(directory: File, page: Int, rtl: Boolean, loader: ImageLoader, close: () -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val direction = if (rtl) "rtl" else "ltr"
    var result by remember(directory, page) { mutableStateOf<JSONObject?>(null) }
    var serialized by rememberSaveable(directory.path, page) { mutableStateOf("") }
    var revision by rememberSaveable(directory.path, page) { mutableStateOf("") }
    var index by rememberSaveable(directory.path, page) { mutableIntStateOf(0) }
    var fraction by rememberSaveable(directory.path, page) { mutableFloatStateOf(0.5f) }
    var dirty by rememberSaveable(directory.path, page) { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("") }

    suspend fun read(body: String = ""): JSONObject = withContext(Dispatchers.IO) {
        JSONObject(scanEngine(ctx, "panel_edits").callAttr("android_page", directory.path, page, direction, body).toString())
    }
    fun accept(data: JSONObject) {
        serialized = data.getJSONArray("frames").toString()
        revision = data.getString("revision")
        index = index.coerceIn(0, data.getJSONArray("frames").length() - 1)
        result = data
        dirty = false
    }
    LaunchedEffect(directory, page) {
        try {
            val data = read()
            if (dirty && revision == data.getString("revision")) result = data
            else {
                if (dirty) message = "原页校订已变化，已重新载入"
                accept(data)
            }
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.message ?: "无法读取原页" }
    }
    fun task(block: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch {
            try { block() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.message ?: "操作失败" }
            finally { busy = false }
        }
    }
    val export = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/vnd.comicbook+zip")) { uri ->
        if (uri != null) task {
            withContext(Dispatchers.IO) {
                val file = File.createTempFile("panels-", ".cbz", ctx.cacheDir)
                try {
                    scanEngine(ctx, "panel_edits").callAttr("android_export", directory.parent, file.path)
                    requireNotNull(ctx.contentResolver.openOutputStream(uri, "wt")).use { dest ->
                        file.inputStream().use { it.copyTo(dest) }
                    }
                } finally { file.delete() }
            }
            message = "已保存全书校订副本"
        }
    }
    AlertDialog(onDismissRequest = { if (!busy) close() }, title = { Text("校正本页分镜") },
        text = { Column(Modifier.verticalScroll(rememberScrollState())) {
            result?.let { data ->
                val frames = remember(serialized) {
                    val array = JSONArray(serialized)
                    List(array.length()) { i -> List(4) { array.getJSONArray(i).getInt(it) } }
                }
                val pos = index.coerceIn(frames.indices)
                val (left, top, right, bottom) = frames[pos]
                val width = data.getInt("width")
                val height = data.getInt("height")
                val original = remember(directory, page) {
                    directory.listFiles()?.firstOrNull { it.nameWithoutExtension.toIntOrNull() == page - 1 }
                }
                BoxWithConstraints(Modifier.fillMaxWidth().height(180.dp), contentAlignment = Alignment.Center) {
                    val w = minOf(maxWidth, maxHeight * (width.toFloat() / height))
                    val h = w * (height.toFloat() / width)
                    Box(Modifier.size(w, h)) {
                        AsyncImage(model = original, imageLoader = loader, contentDescription = "原页与分镜位置",
                            contentScale = ContentScale.Fit, modifier = Modifier.fillMaxSize())
                        Box(Modifier.absoluteOffset(w * (left.toFloat() / width), h * (top.toFloat() / height))
                            .size(w * ((right-left).toFloat()/width), h * ((bottom-top).toFloat()/height))
                            .border(3.dp, Color.White).padding(2.dp).border(1.dp, Color.Black))
                    }
                }
                Text("原第 $page 页 · 第 ${pos+1} / ${frames.size} 格")
                fun edit(newFrames: List<List<Int>>, selected: Int) {
                    serialized = JSONArray(newFrames.map { JSONArray(it) }).toString()
                    index = selected
                    dirty = true
                    message = "本页有未保存的校订"
                }
                fun split(parts: List<List<Int>>) = edit(frames.take(pos) + parts + frames.drop(pos+1), pos)
                fun splitAt(start: Int, end: Int) =
                    (start + ((end - start) * fraction).roundToInt()).coerceIn(start+1, end-1)
                fun move(to: Int) {
                    val reordered = frames.toMutableList()
                    reordered.add(to, reordered.removeAt(pos))
                    edit(reordered, to)
                }
                Row {
                    TextButton(onClick = { index-- }, enabled = !busy && pos > 0) { Text("上一格") }
                    TextButton(onClick = { index++ }, enabled = !busy && pos < frames.lastIndex) { Text("下一格") }
                }
                Text("拆分位置（从左或上算起） ${(fraction*100).roundToInt()}%")
                Slider(value = fraction, onValueChange = { fraction = it }, valueRange = 0.01f..0.99f, enabled = !busy)
                Row {
                    TextButton(onClick = {
                        val y = splitAt(top, bottom)
                        split(listOf(listOf(left,top,right,y),listOf(left,y,right,bottom)))
                    }, enabled = !busy && bottom-top >= 2 && frames.size < 64) { Text("上下拆分") }
                    TextButton(onClick = {
                        val x = splitAt(left, right)
                        val halves = listOf(listOf(left,top,x,bottom),listOf(x,top,right,bottom))
                        split(if (rtl) halves.reversed() else halves)
                    }, enabled = !busy && right-left >= 2 && frames.size < 64) { Text("左右拆分") }
                }
                Row {
                    TextButton(onClick = { move(pos-1) }, enabled = !busy && pos > 0) { Text("提前一格") }
                    TextButton(onClick = { move(pos+1) }, enabled = !busy && pos < frames.lastIndex) { Text("推后一格") }
                }
                Button(onClick = { task {
                    accept(read(JSONObject().put("revision", revision).put("frames", JSONArray(serialized)).toString()))
                    message = "本页校订已保存"
                } }, enabled = !busy && (dirty || !data.getBoolean("saved"))) { Text("保存本页校订") }
                TextButton(onClick = { export.launch("分镜校订版.cbz") },
                    enabled = !busy && !dirty && data.getBoolean("has_edits")) { Text("导出全书校订副本") }
            }
            if (message.isNotEmpty()) Text(message)
        } }, confirmButton = { TextButton(onClick = close, enabled = !busy) { Text("返回阅读") } })
}
