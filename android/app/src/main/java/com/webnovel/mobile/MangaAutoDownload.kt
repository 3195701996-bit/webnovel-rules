package com.webnovel.mobile

import android.net.Uri
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.State
import androidx.compose.runtime.key
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch
import org.json.JSONObject

internal data class MangaAutoDownloadStatus(
    val enabled: Boolean,
    val available: Boolean,
    val baselinePending: Boolean,
    val pendingCount: Int,
    val lastError: String,
)

private fun HttpText.autoDownloadStatus(): MangaAutoDownloadStatus {
    if (!ok) error(EngineData.httpErrorMessage(body, fallback = "HTTP $code"))
    fun malformed(): Nothing = error("自动下载状态响应格式异常")
    val data = runCatching { JSONObject(body) }.getOrNull() ?: malformed()
    if (data.opt("ok") == false) error(EngineData.httpErrorMessage(body))
    return MangaAutoDownloadStatus(
        data.opt("enabled") as? Boolean ?: malformed(),
        data.opt("available") as? Boolean ?: malformed(),
        data.opt("baseline_pending") as? Boolean ?: malformed(),
        (data.opt("pending_count") as? Int)?.takeIf { it >= 0 } ?: malformed(),
        data.opt("last_error") as? String ?: malformed(),
    )
}

/** Owned by this detail's current favorite. Scrolling the header offscreen must not cancel a save. */
internal class MangaAutoDownloadControl(
    private val gateway: MangaSearchGateway,
    private val port: Int,
    source: String,
    comicId: String,
    private val scope: CoroutineScope,
) {
    private val path = "/api/manga/favorites/${Uri.encode(source)}/${Uri.encode(comicId)}/auto-download"

    var status by mutableStateOf<MangaAutoDownloadStatus?>(null)
        private set
    var busy by mutableStateOf(false)
        private set
    var requested by mutableStateOf<Boolean?>(null)
        private set
    var errorMessage by mutableStateOf("")
        private set
    val saving get() = busy && requested != null

    fun submit(enabled: Boolean?) {
        scope.launch { request(enabled) }
    }

    suspend fun request(enabled: Boolean? = null) {
        if (busy) return
        val reconcile = enabled != null && requested == enabled && errorMessage.isNotEmpty()
        busy = true
        requested = enabled
        errorMessage = ""
        try {
            // A failed reply may follow a committed write. Read it back before repeating the intent.
            if (reconcile) {
                val latest = gateway.httpText(port, path).autoDownloadStatus()
                currentCoroutineContext().ensureActive()
                status = latest
                if (!latest.available || latest.enabled == enabled) return
            }
            val response = if (enabled == null) gateway.httpText(port, path)
                else gateway.httpPost(port, path, JSONObject().put("enabled", enabled).toString())
            currentCoroutineContext().ensureActive()
            status = response.autoDownloadStatus()
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            val action = when (enabled) {
                true -> "开启结果未确认"
                false -> "关闭结果未确认"
                null -> "读取自动下载状态失败"
            }
            errorMessage = "$action · ${e.localizedMessage ?: "连接失败"}"
        } finally {
            busy = false
        }
    }
}

@Composable
internal fun MangaAutoDownloadSubscription(
    gateway: MangaSearchGateway, ep: EngineEndpoint, source: String, comicId: String,
    membership: State<Boolean?>, currentControl: MutableState<MangaAutoDownloadControl?>,
) {
    if (membership.value != true || source == "local_cbz") return
    key(gateway, ep, source, comicId) {
        val scope = rememberCoroutineScope()
        val control = remember { MangaAutoDownloadControl(gateway, ep.port, source, comicId, scope) }
        DisposableEffect(control) {
            currentControl.value = control
            onDispose { currentControl.value = null }
        }
        val lifecycle = LocalLifecycleOwner.current.lifecycle
        LaunchedEffect(control, lifecycle) {
            lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
                if (control.errorMessage.isEmpty()) control.request()
                // A favorite check can finish while the user is on this page.
                while (true) {
                    delay(15_000)
                    if (control.status?.enabled == true && control.errorMessage.isEmpty()) control.request()
                }
            }
        }
    }
}

@Composable
internal fun MangaAutoDownloadRow(control: MangaAutoDownloadControl, canEdit: Boolean, modifier: Modifier) {
    val status = control.status
    if (status?.available == false) return
    Column(modifier.padding(bottom = 6.dp)) {
        if (status != null) {
            val interactive = canEdit && !control.busy && control.errorMessage.isEmpty()
            Row(Modifier.fillMaxWidth()
                .toggleable(status.enabled, enabled = interactive, role = Role.Switch, onValueChange = control::submit)
                .heightIn(min = 48.dp),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Text("自动下载新章", modifier = Modifier.weight(1f))
                Switch(checked = status.enabled, onCheckedChange = null, enabled = interactive)
            }
            if (!status.enabled) {
                Text("开启后，下次检查成功时会记住当前目录，以后只下载新章。", style = MaterialTheme.typography.bodySmall)
            } else {
                val hint = if (status.baselinePending) "等待建立基线。下次收藏检查成功后，将以当时的目录为起点。"
                    else "目录基线已建立。"
                Text(hint, style = MaterialTheme.typography.bodySmall)
                Text("仅下载基线后首次发现、可明确识别的新章和番外。跳过已下载、同名待核和历史章节。",
                    style = MaterialTheme.typography.bodySmall)
                Text("关闭后停止新增任务，已有任务可在下载页管理。", style = MaterialTheme.typography.bodySmall)
                if (status.pendingCount > 0) {
                    Text("待入队 ${status.pendingCount} 章，下次收藏检查时重试。", style = MaterialTheme.typography.bodyMedium)
                }
                if (status.lastError.isNotBlank()) {
                    val retryHint = if (status.pendingCount == 0) "。下次收藏检查时重试。" else ""
                    Text("上次检查或入队失败 · ${status.lastError}$retryHint",
                        color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall,
                        modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                }
            }
        }
        if (control.saving || (status == null && control.errorMessage.isEmpty())) {
            Text(if (control.saving) "正在保存自动下载设置…" else "正在读取自动下载设置…",
                style = MaterialTheme.typography.bodySmall)
        }
        if (control.errorMessage.isNotEmpty()) {
            Text(control.errorMessage, color = MaterialTheme.colorScheme.error,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            TextButton(onClick = { control.submit(control.requested) }, enabled = canEdit) {
                Text(when (control.requested) {
                    true -> "重试开启"
                    false -> "重试关闭"
                    null -> "重试读取自动下载状态"
                })
            }
            if (control.requested != null) {
                TextButton(onClick = { control.submit(null) }, enabled = canEdit) { Text("重新读取状态") }
            }
        }
    }
}
