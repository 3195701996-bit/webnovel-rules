package com.webnovel.mobile

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalWindowInfo
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.currentStateAsState
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject

private val reserveStates = mapOf("disabled" to "已关闭", "idle" to "等待读到下一话",
    "queued" to "已进入下载队列", "partial" to "还有缺页", "ready" to "已备好",
    "paused" to "下载已暂停", "offline" to "等待恢复联网", "end" to "已到目录末尾",
    "stale" to "目录已变化，请重新打开完整目录", "unavailable" to "当前作品无法备读")

private data class ReserveStatus(val available: Boolean, val enabled: Boolean, val storage: String,
                                 val requested: List<String>, val complete: List<String>, val state: String)

private fun HttpText.reserveStatus(): ReserveStatus {
    val data = parsed()
    check(data.getBoolean("ok"))
    fun ids(field: String) = data.getJSONArray(field).let { a -> List(a.length(), a::getString) }
    return ReserveStatus(data.getBoolean("available"), data.getBoolean("enabled"), data.getString("storage"),
        ids("requested"), ids("complete"), data.getString("state"))
}

@Composable
internal fun ReserveEntry(open: () -> Unit) {
    TextButton(open, modifier = Modifier.testTag("manga_reserve_entry")) { Text("离线备读") }
}

@Composable
internal fun MangaReserveDialog(gateway: MangaSearchGateway, port: Int, source: String, book: String,
                                readerNotice: String = "", close: () -> Unit) {
    var budget by androidx.compose.runtime.saveable.rememberSaveable(source, book) { mutableStateOf(false) }
    if (budget) {
        MangaReserveBudget(gateway, port, source, book) { budget = false }
        return
    }
    val path = mangaPath(source, book, "/offline-reserve")
    val scope = rememberCoroutineScope()
    var status by remember(path) { mutableStateOf<ReserveStatus?>(null) }
    var message by remember(path) { mutableStateOf(readerNotice) }
    var saving by remember { mutableStateOf(false) }
    var refresh by remember { mutableIntStateOf(0) }
    LaunchedEffect(gateway, port, path, refresh, saving) {
        if (saving) return@LaunchedEffect
        try {
            do {
                val fresh = gateway.httpText(port, path).reserveStatus()
                status = fresh
                if (fresh.state !in setOf("queued", "partial", "offline")) break
                delay(2000)
            } while (true)
        } catch (e: CancellationException) { throw e }
        catch (e: Exception) { message = e.message ?: "读取备读设置失败" }
    }

    fun setEnabled(enabled: Boolean) {
        if (saving) return
        saving = true
        message = ""
        scope.launch {
            try {
                status = gateway.httpPost(port, path, JSONObject().put("enabled", enabled).toString()).reserveStatus()
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { message = e.message ?: "未能确认备读设置" }
            finally { saving = false }
        }
    }

    val s = status
    val shownMessage = message
    AlertDialog(onDismissRequest = { if (!saving) close() }, title = { Text("离线备读") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            if (s != null) {
                Row(Modifier.fillMaxWidth().toggleable(s.enabled, enabled = !saving && (s.available || s.enabled),
                    role = Role.Switch, onValueChange = ::setEnabled).testTag("manga_reserve_switch"),
                    verticalAlignment = Alignment.CenterVertically) {
                    Text("自动备好后两话", Modifier.weight(1f))
                    Switch(s.enabled, onCheckedChange = null)
                }
                if (s.available) TextButton({ budget = true }, enabled = !saving) { Text("按字节预算备读") }
                Text("保存位置 · ${s.storage}")
                Text(reserveStates[s.state] ?: "正在核对备读状态")
                if (s.requested.isNotEmpty()) Text("已备好 ${s.complete.size} / ${s.requested.size} 话")
            } else if (shownMessage.isBlank()) Text("正在读取备读设置…")
            if (shownMessage.isNotBlank()) Text(shownMessage)
        }
    }, confirmButton = { TextButton(close, enabled = !saving) { Text("完成") } },
        dismissButton = { TextButton({ message = ""; refresh++ }, enabled = !saving) { Text("刷新状态") } })
}

private fun networkAvailable(context: Context) = callbackFlow {
    val manager = context.getSystemService(ConnectivityManager::class.java)
    fun report() { trySend(!NetState.header(context).startsWith("offline")) }
    val listener = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) = report()
        override fun onLost(network: Network) = report()
        override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) = report()
    }
    manager.registerDefaultNetworkCallback(listener)
    report()
    awaitClose { manager.unregisterNetworkCallback(listener) }
}.distinctUntilChanged()

// Serialize a slow advance with a subsequent chapter or recreated reader.
private val advanceLock = Mutex()

@Composable
internal fun AdvanceMangaReserve(gateway: MangaSearchGateway, port: Int, detail: MangaDetail, index: Int,
                                 onNotice: (String) -> Unit) {
    val ctx = LocalContext.current.applicationContext
    val focused = LocalWindowInfo.current.isWindowFocused
    val lifecycle by LocalLifecycleOwner.current.lifecycle.currentStateAsState()
    val notice by rememberUpdatedState(onNotice)
    LaunchedEffect(gateway, port, detail, index, focused, lifecycle) {
        if (!focused || lifecycle != Lifecycle.State.RESUMED) return@LaunchedEffect
        val catalog = detail.readingChapters
        val current = catalog.getOrNull(index)?.id ?: return@LaunchedEffect
        val next = catalog.subList(index + 1, minOf(index + 3, catalog.size)).map { it.id }
        val reservePath = mangaPath(detail.source, detail.comicId, "/offline-reserve")
        withFrameNanos { }
        val body = JSONObject().put("chapter_id", current).put("next_ids", JSONArray(next))
            .put("title", detail.title).put("cover", detail.cover).toString()
        var first = true
        networkAvailable(ctx).collect { online ->
            val shouldCheck = first || online
            first = false
            if (!shouldCheck) return@collect
            try {
                advanceLock.withLock {
                    val status = gateway.httpText(port, reservePath).reserveStatus()
                    if (!status.available || !status.enabled) return@withLock
                    if (status.requested == next && status.state in setOf("ready", "end", "paused")) return@withLock
                    val response = gateway.httpPost(port, "$reservePath/advance", body)
                    if (response.code == 409) notice("目录已变化，请重新打开完整目录。")
                    else {
                        response.reserveStatus()
                        notice("")
                    }
                }
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { notice(e.message ?: "未能核对离线备读") }
        }
    }
}
