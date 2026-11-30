@file:OptIn(ExperimentalMaterial3Api::class)

package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import coil.ImageLoader
import coil.compose.SubcomposeAsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import kotlinx.coroutines.CancellationException

@Composable
internal fun LibraryDuplicatesScreen(
    gateway: MangaSearchGateway,
    ep: EngineEndpoint,
    loader: ImageLoader,
    cached: LibraryDuplicateReport?,
    onReport: (LibraryDuplicateReport?) -> Unit,
    open: (Dest) -> Unit,
    close: () -> Unit,
) {
    var kind by rememberSaveable { mutableStateOf(LibraryCompareKind.Pages) }
    var selectedGroup by rememberSaveable { mutableIntStateOf(0) }
    var revision by remember { mutableIntStateOf(0) }
    var progress by remember(ep, kind, revision) { mutableStateOf("正在读取本地文件…") }
    var failure by remember(ep, kind, revision) { mutableStateOf<String?>(null) }
    var preview by remember(ep, kind, revision) { mutableStateOf<LibraryDuplicateLocation?>(null) }
    val list = rememberLazyListState()
    val report = cached?.takeIf { it.kind == kind }

    LaunchedEffect(gateway, ep, kind, revision) {
        if (report != null) return@LaunchedEffect
        try {
            onReport(compareLibraryFiles(gateway, ep, kind) { progress = it })
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            failure = e.message ?: "读取核对结果失败"
        }
    }
    fun scan(next: LibraryCompareKind) {
        onReport(null)
        selectedGroup = 0
        list.requestScrollToItem(0)
        kind = next
        revision++
    }
    val groups = report?.groups.orEmpty()
    val index = selectedGroup.coerceIn(0, groups.lastIndex.coerceAtLeast(0))
    val locations = groups.getOrNull(index)
    fun select(index: Int) {
        selectedGroup = index
        list.requestScrollToItem(0)
    }

    Scaffold(topBar = {
        TopAppBar(title = { Text("全库文件核对") }, navigationIcon = {
            IconButton(onClick = close, modifier = Modifier.testTag("library_duplicates_close")) {
                Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "返回")
            }
        }, actions = {
            if (report != null || failure != null) {
                TextButton(onClick = { scan(kind) }, modifier = Modifier.testTag("library_duplicates_retry")) {
                    Text("重新核对")
                }
            }
        })
    }, bottomBar = {
        if (locations != null) Surface {
            Row(Modifier.fillMaxWidth().navigationBarsPadding().padding(horizontal = WnSpace.sm),
                horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = { select(index - 1) }, enabled = index > 0,
                    modifier = Modifier.testTag("library_duplicates_prev")) { Text("上一组") }
                Text("第 ${index + 1} / ${groups.size} 组 · ${locations.size} 处",
                    style = MaterialTheme.typography.labelLarge)
                TextButton(onClick = { select(index + 1) }, enabled = index < groups.lastIndex,
                    modifier = Modifier.testTag("library_duplicates_next")) { Text("下一组") }
            }
        }
    }) { padding ->
        LazyColumn(Modifier.fillMaxSize().padding(padding).testTag("library_duplicates_locations"),
            state = list, contentPadding = PaddingValues(WnSpace.md),
            verticalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
            item {
                Row(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                    LibraryCompareKind.entries.forEach { mode ->
                        FilterChip(selected = kind == mode, onClick = { if (kind != mode) scan(mode) },
                            label = { Text(mode.label) }, modifier = Modifier.testTag("library_duplicates_${mode.query}"))
                    }
                }
                val scope = when (kind) {
                    LibraryCompareKind.Pages -> "比对不同作品的本地漫画内页。"
                    LibraryCompareKind.Originals -> "比对不同作品的导入原件和已生成的整书 TXT。"
                }
                Text(scope + "仅供核对，文件会保留。", style = MaterialTheme.typography.bodySmall)
            }
            item {
                Text(report?.summary ?: failure ?: progress, modifier = Modifier.testTag("library_duplicates_status"),
                    color = if (failure != null) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface)
                if (report == null && failure == null) LinearProgressIndicator(Modifier.fillMaxWidth())
            }
            itemsIndexed(locations.orEmpty()) { i, location ->
                WnHairlineCard(modifier = Modifier.testTag("library_duplicates_location_$i")) {
                    Column(Modifier.padding(WnSpace.md)) {
                        Text(location.title, style = MaterialTheme.typography.titleMedium)
                        Text(location.edition, style = MaterialTheme.typography.bodySmall, color = WnColors.inkDim)
                        Text(location.position)
                        Row(horizontalArrangement = Arrangement.spacedBy(WnSpace.sm)) {
                            if (location.image != null) {
                                TextButton(onClick = { preview = location },
                                    modifier = Modifier.testTag("library_duplicates_preview_$i")) { Text("预览此页") }
                            }
                            TextButton(onClick = { open(location.work) },
                                modifier = Modifier.testTag("library_duplicates_open_$i")) { Text("打开作品") }
                        }
                    }
                }
            }
        }
    }
    preview?.let { location ->
        Dialog(onDismissRequest = { preview = null }, properties = DialogProperties(usePlatformDefaultWidth = false)) {
            Surface(Modifier.fillMaxSize()) {
                Column(Modifier.safeDrawingPadding()) {
                    Row(Modifier.fillMaxWidth().padding(horizontal = WnSpace.md),
                        verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(location.title, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Text(location.edition, style = MaterialTheme.typography.bodySmall, maxLines = 1,
                                overflow = TextOverflow.Ellipsis)
                            Text(location.position, style = MaterialTheme.typography.bodySmall, maxLines = 2,
                                overflow = TextOverflow.Ellipsis)
                        }
                        TextButton(onClick = { preview = null }) { Text("关闭预览") }
                    }
                    var imageAttempt by remember { mutableIntStateOf(0) }
                    key(imageAttempt) {
                        val context = LocalContext.current
                        // Let the engine validate the selected copy again if it changed since the scan.
                        val request = remember(context, ep, location) {
                            ImageRequest.Builder(context).data(ep.imageOrigin + location.image)
                                .memoryCachePolicy(CachePolicy.DISABLED).diskCachePolicy(CachePolicy.DISABLED).build()
                        }
                        SubcomposeAsyncImage(model = request, imageLoader = loader,
                            contentDescription = "${location.title} · ${location.position}", contentScale = ContentScale.Fit,
                            modifier = Modifier.fillMaxSize().testTag("library_duplicates_image"),
                            loading = { Box(Modifier.fillMaxSize(), Alignment.Center) { CircularProgressIndicator() } },
                            error = { Box(Modifier.fillMaxSize(), Alignment.Center) {
                                TextButton(onClick = { imageAttempt++ }) { Text("图片加载失败，重新加载") }
                            } })
                    }
                }
            }
        }
    }
}
