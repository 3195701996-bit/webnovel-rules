package com.webnovel.mobile

import android.net.Uri
import android.os.SystemClock
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Snackbar
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.platform.LocalInputModeManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.compose.viewModel
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

internal data class FavoriteEdition(val source: String, val comicId: String) {
    val path = "/api/manga/favorites/${Uri.encode(source)}/${Uri.encode(comicId)}"
    fun matches(other: FavoriteEdition) = comicId == other.comicId && sameMangaIdentitySource(source, other.source)

    suspend fun remove(gateway: MangaSearchGateway, port: Int) = gateway.httpDelete(port,
        "/api/manga/favorites/${Uri.encode(source)}/${Uri.encode(comicId)}?undo=1")

    suspend fun restore(gateway: MangaSearchGateway, port: Int, token: String) =
        gateway.httpPost(port, "$path/undo", JSONObject().put("undo_token", token).toString())
}

internal data class FavoriteReceipt(val edition: FavoriteEdition, val title: String, val token: String,
                                    val seconds: Int, val until: Long)
internal data class FavoriteNotice(val edition: FavoriteEdition, val text: String)

/** Activity memory only. A new process or a different engine cannot replay these receipts. */
internal class MangaFavoriteUndo : ViewModel() {
    val receipts = mutableStateListOf<FavoriteReceipt>()
    private val working = mutableStateMapOf<FavoriteEdition, Boolean>()
    var notice by mutableStateOf<FavoriteNotice?>(null)
        private set
    var revision by mutableIntStateOf(0)
        private set

    fun busy(edition: FavoriteEdition) = working.keys.any(edition::matches)
    fun dismiss() { notice = null }
    fun forget(edition: FavoriteEdition) {
        receipts.removeAll { it.edition.matches(edition) }
        if (notice?.edition?.matches(edition) == true) dismiss()
    }

    private fun mutate(edition: FavoriteEdition, title: String, action: suspend () -> Unit) {
        if (busy(edition)) return
        working[edition] = true
        dismiss()
        viewModelScope.launch {
            try {
                action()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                notice = FavoriteNotice(edition, "《$title》：${e.message ?: "连接失败"}")
            } finally {
                working.remove(edition)
                // Even a lost HTTP reply can follow a committed mutation.
                revision++
            }
        }
    }

    private fun HttpText.result(): JSONObject {
        val data = runCatching { JSONObject(body) }.getOrNull()
        if (!ok || data?.opt("ok") != true)
            error(EngineData.httpErrorMessage(body, fallback = "收藏操作未确认（HTTP $code）"))
        return data
    }

    fun remove(gateway: MangaSearchGateway, port: Int, edition: FavoriteEdition, title: String) =
        mutate(edition, title) {
            val start = SystemClock.elapsedRealtime()
            val data = edition.remove(gateway, port).result()
            if (data.opt("removed") == false) {
                notice = FavoriteNotice(edition, "《$title》已不在收藏中")
                return@mutate
            }
            val seconds = data.optInt("undo_seconds", 0)
            val token = data.opt("undo_token") as? String
            check(data.opt("removed") == true && !token.isNullOrBlank() && seconds > 0) {
                "未收到有效撤销凭据，请核对收藏"
            }
            forget(edition)
            val received = SystemClock.elapsedRealtime()
            val window = seconds * 1000L
            val expiresAt = data.optDouble("expires_at")
            val remaining = if (expiresAt.isFinite())
                ((expiresAt * 1000).toLong() - System.currentTimeMillis()).coerceIn(0L, window)
            else (start + window - received).coerceAtLeast(0L)
            if (remaining == 0L) {
                notice = FavoriteNotice(edition, "《$title》已移出收藏，撤销期限已过")
                return@mutate
            }
            val receipt = FavoriteReceipt(edition, title, token, seconds, received + remaining)
            receipts.add(0, receipt)
            viewModelScope.launch {
                delay((receipt.until - SystemClock.elapsedRealtime()).coerceAtLeast(0))
                if (busy(edition)) receipts.remove(receipt) else expire(receipt)
            }
        }

    private fun expire(receipt: FavoriteReceipt) {
        if (receipts.remove(receipt))
            notice = FavoriteNotice(receipt.edition, "《${receipt.title}》撤销期限已过")
    }

    fun expireElapsed() {
        val now = SystemClock.elapsedRealtime()
        receipts.filter { it.until <= now && !busy(it.edition) }.forEach(::expire)
    }

    fun restore(gateway: MangaSearchGateway, port: Int, receipt: FavoriteReceipt) {
        if (receipt !in receipts || busy(receipt.edition)) return
        if (SystemClock.elapsedRealtime() >= receipt.until) { expire(receipt); return }
        mutate(receipt.edition, receipt.title) {
            try {
                val response = receipt.edition.restore(gateway, port, receipt.token)
                if (response.code == 409 || response.code == 410) receipts.remove(receipt)
                check(response.result().opt("restored") == true) { "恢复未确认，请核对收藏" }
                receipts.remove(receipt)
                notice = FavoriteNotice(receipt.edition, "已恢复收藏《${receipt.title}》")
            } finally {
                if (SystemClock.elapsedRealtime() >= receipt.until) receipts.remove(receipt)
            }
        }
    }
}

@Composable
internal fun favoriteUndoModel(ep: EngineEndpoint): MangaFavoriteUndo =
    viewModel(key = "manga-favorite-undo:${ep.instanceId}")

@Composable
internal fun FavoriteUndoBar(model: MangaFavoriteUndo, gateway: MangaSearchGateway, port: Int,
                            only: FavoriteEdition? = null, enabled: Boolean = true) {
    LifecycleResumeEffect(model) {
        model.expireElapsed()
        onPauseOrDispose {}
    }
    val items = model.receipts.filter { only == null || only.matches(it.edition) }
    val status = model.notice?.takeIf { only == null || only.matches(it.edition) }
    if (items.isEmpty() && status == null) return
    val colors = ButtonDefaults.textButtonColors(contentColor = MaterialTheme.colorScheme.inversePrimary)
    LazyColumn(Modifier.fillMaxWidth().heightIn(max = 192.dp)) {
        if (status != null) item {
            Snackbar(action = { TextButton(onClick = model::dismiss, colors = colors) { Text("关闭提示") } }) {
                Text(status.text, Modifier.semantics { liveRegion = LiveRegionMode.Polite })
            }
        }
        items(items, key = { it.edition.path }) { receipt ->
            val sameTitle = items.count { it.title == receipt.title } > 1
            val editionLabel = if (sameTitle) "${receipt.edition.source} · ${receipt.edition.comicId}" else receipt.edition.source
            val focus = remember { FocusRequester() }
            val input = LocalInputModeManager.current
            LaunchedEffect(receipt.token) {
                if (receipt == items.first() && input.inputMode == InputMode.Keyboard) focus.requestFocus()
            }
            Snackbar(action = {
                TextButton(enabled = enabled && !model.busy(receipt.edition), colors = colors,
                    modifier = Modifier.focusRequester(focus).testTag("favorite_undo:${receipt.edition.source}:${receipt.edition.comicId}")
                        .semantics { contentDescription = "撤销移出《${receipt.title}》（$editionLabel）" },
                    onClick = { model.restore(gateway, port, receipt) }) { Text("撤销") }
            }) {
                Column(Modifier.semantics(mergeDescendants = true) { liveRegion = LiveRegionMode.Polite }) {
                    Text("已取消收藏")
                    Text("《${receipt.title}》" + (if (sameTitle) "（$editionLabel）" else "") +
                        "移出后 ${receipt.seconds} 秒内可撤销。本地文件和阅读历史已保留。")
                }
            }
        }
    }
}
