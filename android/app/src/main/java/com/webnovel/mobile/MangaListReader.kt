package com.webnovel.mobile

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

/** Only called inside the successful, decoded viewport of this chapter. */
@Composable
internal fun ReadListPageDisplayed(chapter: String, onShown: (String) -> Unit) {
    val focused = LocalWindowInfo.current.isWindowFocused
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val current by rememberUpdatedState(onShown)
    LaunchedEffect(chapter, focused, lifecycle) {
        if (focused && lifecycle == Lifecycle.State.RESUMED) {
            withFrameNanos { }
            current(chapter)
        }
    }
}

@Composable
internal fun MangaListReader(gateway: EngineGateway, ep: EngineEndpoint, volume: ReadListVolume,
                            loader: coil.ImageLoader, back: () -> Unit, next: (ReadListVolume) -> Unit) {
    val api = remember(gateway, ep) { ReadListApi(gateway, ep.port) }
    val scope = rememberCoroutineScope()
    var shown by remember { mutableStateOf(false) }
    var recorded by rememberSaveable { mutableStateOf(false) }
    var retry by remember { mutableIntStateOf(0) }
    var recordError by remember { mutableStateOf("") }
    var notice by remember { mutableStateOf("") }
    var looking by remember { mutableStateOf(false) }
    LaunchedEffect(volume, shown, retry) {
        if (shown && !recorded) {
            recordError = ""
            try {
                api.record(volume)
                recorded = true
            } catch (cancelled: CancellationException) { throw cancelled }
            catch (e: Exception) { recordError = "清单位置未保存 · " + e.message.orEmpty() }
        }
    }
    MangaReaderScreen(gateway, ep, volume.target.source, volume.target.comic, 0, 1, loader, back,
        startChapterId = volume.target.chapter, localCatalog = true, requireChapterId = true,
        onVisibleDecodedChapter = { if (it == volume.target.chapter) shown = true },
        readListControls = {
            Column {
                Row {
                    TextButton(onClick = back) { Text("返回清单") }
                    TextButton(enabled = !looking && (recorded || !shown || recordError.isNotEmpty()), onClick = {
                        looking = true
                        scope.launch {
                            try {
                                val entries = api.load(volume.listId).entries
                                val i = entries.indexOfFirst { it.id == volume.entryId && it.readable?.target == volume.target }
                                val row = entries.getOrNull(i + 1)
                                when {
                                    i < 0 -> notice = "本册已变更，请返回清单核对。"
                                    row == null -> notice = "已到清单末尾"
                                    row.readable == null -> notice = "下一册${row.stateLabel} · ${row.title}"
                                    else -> next(ReadListVolume(volume.listId, row.id!!, row.readable!!.target))
                                }
                            } catch (cancelled: CancellationException) { throw cancelled }
                            catch (e: Exception) { notice = e.message ?: "读取下一册失败" }
                            finally { looking = false }
                        }
                    }) { Text("清单下一册") }
                }
                if (notice.isNotEmpty()) Text(notice)
                if (recordError.isNotEmpty()) {
                    Text(recordError)
                    TextButton(onClick = { retry++ }) { Text("重试保存位置") }
                }
            }
        })
}
