package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import java.io.File
import org.json.JSONObject
import android.content.Context
import kotlinx.coroutines.withContext
import kotlinx.coroutines.Dispatchers
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import coil.ImageLoader
import coil.compose.AsyncImage
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun MangaHalfSpreads(original: Int, count: Int, pairs: Map<Int, String>, rtl: Boolean,
                              loader: ImageLoader, image: (Int) -> Any, close: () -> Unit,
                              apply: suspend (Int, String, String?) -> Unit) {
    val initial = if (original - 1 in pairs) original - 1 else original.coerceAtMost(count - 1)
    var input by rememberSaveable { mutableStateOf(initial.coerceAtLeast(1).toString()) }
    val first = input.toIntOrNull()?.takeIf { it in 1 until count }
    var side by rememberSaveable(first) { mutableStateOf(pairs[first] ?: if (rtl) "right" else "left") }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    fun save(order: String) {
        val n = first ?: return
        if (busy) return
        busy = true
        scope.launch {
            try { apply(n, order, pairs[n]); close() }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "保存失败，可以重试" }
            finally { busy = false }
        }
    }
    AlertDialog(onDismissRequest = { if (!busy) close() }, title = { Text("拼接相邻半页") },
        text = { Column(Modifier.verticalScroll(rememberScrollState())) {
            OutlinedTextField(input, { input = it; error = "" }, singleLine = true, enabled = !busy,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), label = { Text("起始原页") })
            if (first == null) Text("请选择本章内相邻的两页。")
            else {
                Row {
                    listOf("left" to "前一页在左", "right" to "前一页在右").forEach { (value, label) ->
                        FilterChip(selected = side == value, onClick = { side = value }, enabled = !busy, label = { Text(label) })
                    }
                }
                Row {
                    for (n in if (side == "left") listOf(first, first + 1) else listOf(first + 1, first)) {
                        Column(Modifier.weight(1f)) {
                            AsyncImage(model = image(n), imageLoader = loader, contentDescription = "原第 ${n} 页",
                                modifier = Modifier.fillMaxWidth().height(84.dp), contentScale = ContentScale.Fit)
                            Text("原第 ${n} 页")
                        }
                    }
                }
                if (first in pairs) TextButton(onClick = { save("remove") }, enabled = !busy) { Text("拆开两页") }
            }
            Text("阅读和标记版导出采用此排列。原件和原页码保留。")
            if (error.isNotEmpty()) Text(error)
        } }, confirmButton = {
            Button(onClick = { save(side) }, enabled = first != null && !busy) { Text("保存拼接") }
        }, dismissButton = { TextButton(onClick = close, enabled = !busy) { Text("取消") } })
}

internal data class DiskSpread(val file: File, val first: Int, val side: String = "", val scanSide: String = "") {
    fun includes(n: Int) = n == first || side.isNotEmpty() && n == first + 1
}

internal fun diskSpreads(files: List<File>): List<DiskSpread> {
    val path = files.firstOrNull()?.parentFile?.resolve(".half-spreads.json")
    val pairs = if (path?.isFile == true) JSONObject(path.readText()) else JSONObject()
    val rows = mutableListOf<DiskSpread>()
    var i = 0
    while (i < files.size) {
        val n = i + 1
        val side = pairs.optString(n.toString())
        val image = if ((side == "left" || side == "right") && n < files.size)
            files[i].parentFile?.resolve(".half-spreads/$n-$side.png") else null
        if (image?.isFile == true) {
            rows.add(DiskSpread(image, n, side))
            i += 2
        } else {
            rows.add(DiskSpread(files[i], n))
            i++
        }
    }
    return scanDiskLeaves(files.firstOrNull()?.parentFile, rows)
}

internal suspend fun editDiskSpread(ctx: Context, files: List<File>,
                                    first: Int, side: String, previous: String?) =
    withContext(Dispatchers.IO) {
        synchronized(Python::class.java) {
            if (!Python.isStarted()) Python.start(
                AndroidPlatform(ctx.applicationContext))
        }
        Python.getInstance().getModule("engine.manga.half_spreads").callAttr(
            "set_pair", files.first().parent, files.size, first, side, previous)
        Unit
    }
