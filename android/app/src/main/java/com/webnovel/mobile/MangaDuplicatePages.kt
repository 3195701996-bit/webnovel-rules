package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import coil.ImageLoader
import coil.compose.AsyncImage
import kotlinx.coroutines.CancellationException

private data class DuplicateLocation(val chapter: String, val name: String, val page: Int, val image: String)

@Composable
internal fun MangaDuplicatePages(gateway: MangaSearchGateway, ep: EngineEndpoint, source: String,
                                comicId: String, loader: ImageLoader, close: () -> Unit) {
    var revision by remember { mutableIntStateOf(0) }
    var status by remember { mutableStateOf("") }
    var finished by remember { mutableStateOf(false) }
    var groups by remember { mutableStateOf(emptyList<List<DuplicateLocation>>()) }
    var selected by rememberSaveable { mutableIntStateOf(0) }
    LaunchedEffect(source, comicId, ep, revision) {
        status = "正在读取本地下载目录…"
        finished = false
        groups = emptyList()
        val matches = linkedMapOf<String, MutableList<DuplicateLocation>>()
        var done = false
        try {
            val code = gateway.streamEvents(ep.port, mangaPath(source, comicId, "/duplicate-pages")) { event ->
                when (event.getString("event")) {
                    "inventory" -> status = "已找到 ${event.getInt("pages")} 页"
                    "compare" -> status = "正在比对文件 ${event.getInt("checked")} / ${event.getInt("total")}"
                    "error" -> error(event.getString("message"))
                    "match" -> {
                        val locations = matches.getOrPut(event.getString("digest")) { mutableListOf() }
                        val rows = event.getJSONArray("locations")
                        for (i in 0 until rows.length()) {
                            val row = rows.getJSONObject(i)
                            locations += DuplicateLocation(row.getString("chapter"), row.getString("name"), row.getInt("page"), row.getString("image"))
                        }
                    }
                    "done" -> {
                        val skipped = event.getInt("skipped")
                        status = "共 ${event.getInt("pages")} 页，发现 ${event.getInt("groups")} 组内容相同的图片。" +
                            if (skipped > 0) "有 ${skipped} 项变化或无法读取，可重新核对。" else ""
                        done = true
                    }
                }
            }
            check(code in 200..299 && done) { "核对中断，可以重新核对。" }
            groups = matches.values.toList()
            selected = selected.coerceIn(0, (groups.size-1).coerceAtLeast(0))
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { status = e.message ?: "核对失败，请重试。" }
        finally { finished = true }
    }
    val group = groups.getOrNull(selected)
    AlertDialog(onDismissRequest = close, title = { Text("核对本地重复页") },
        text = {
            Column {
                Text(status)
                if (!finished) LinearProgressIndicator(Modifier.fillMaxWidth())
                if (group != null) {
                    Text("第 ${selected+1} / ${groups.size} 组 · ${group.size} 处")
                    Row {
                        TextButton(enabled = selected > 0, onClick = { selected-- }) { Text("上一组") }
                        TextButton(enabled = selected+1 < groups.size, onClick = { selected++ }) { Text("下一组") }
                    }
                    key(selected) {
                        var occurrence by remember(group) { mutableIntStateOf(0) }
                        val names = remember(group) { group.groupBy { it.name }.mapValues { (_, rows) -> rows.map { it.chapter }.distinct().size } }
                        LazyColumn(Modifier.heightIn(max = 330.dp).testTag("duplicate_locations")) {
                            item { AsyncImage(model = ep.imageOrigin + group[occurrence].image,
                                imageLoader = loader, contentDescription = "这组重复页面的本地图片",
                                modifier = Modifier.fillMaxWidth().height(140.dp)) }
                            itemsIndexed(group) { i, location ->
                                val id = if ((names[location.name] ?: 0) > 1) "（章节 ID ${location.chapter}）" else ""
                                FilterChip(selected = occurrence == i, onClick = { occurrence = i },
                                    label = { Text("${location.name} · 第 ${location.page} 页$id") })
                            }
                        }
                    }
                }
            }
        }, confirmButton = { TextButton(onClick = close) { Text("关闭") } },
        dismissButton = { if (finished) TextButton(onClick = { selected = 0; revision++ }) { Text("重新核对") } })
}
