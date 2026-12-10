package com.webnovel.mobile

import android.os.SystemClock
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.height
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import coil.ImageLoader
import coil.compose.AsyncImagePainter
import coil.compose.SubcomposeAsyncImage
import coil.compose.SubcomposeAsyncImageScope
import coil.network.HttpException
import coil.request.ImageRequest
import kotlinx.coroutines.delay
import okhttp3.Response
import java.net.SocketTimeoutException

internal data class MangaPageCooldown(val startedAt: Long, val until: Long, val hint: String?)

/** A response applies to this image request in this reader, including when a prefetched page becomes visible. */
internal class MangaPageCooldowns(private val imagePort: Int) {
    private val failures = mutableStateMapOf<String, MangaPageCooldown>()

    operator fun get(request: ImageRequest) = failures[request.data.toString()]

    private fun readerResponse(cause: Throwable): Response? {
        val response = (cause as? HttpException)?.response ?: return null
        val url = response.request.url
        return response.takeIf { url.scheme == "http" && url.host == "127.0.0.1" &&
            url.port == imagePort && url.encodedPath.startsWith("/api/manga/") }
    }

    fun failureHint(cause: Throwable): String? {
        if (cause is SocketTimeoutException) return "等待图片超时，可稍后再试。"
        val response = readerResponse(cause) ?: return null
        val catalog = response.request.url.queryParameter("catalog")
        return when (response.code) {
            404 -> if (catalog == "local" || catalog == "cached") "本机没有这一页，可返回详情查看已下载内容。"
                else "找不到这一页，可返回目录重新打开本章。"
            409 -> if (response.header("X-Reader-Image-Error") == "stale-image-cache")
                "本地图片来自旧版，需联网重新获取本章。" else null
            429 -> "图片请求过于频繁，请稍后再试。"
            502 -> if (response.header("X-Reader-Image-Error") == "image-address-rejected")
                "图片地址未通过公网校验，请检查当前网络的 DNS 或代理配置后重试。"
                else "图片服务暂时不可用，可稍后再试。"
            503, 504 -> "图片服务暂时不可用，可稍后再试。"
            in 500..599 -> "阅读器暂时未能取回这一页。"
            else -> null
        }
    }

    fun localRepairReason(cause: Throwable): String? {
        val response = readerResponse(cause) ?: return null
        return when (response.header("X-Reader-Image-Error")) {
            "unreadable-local-page" -> if (response.code == 422) "本地图片损坏" else null
            "stale-image-cache" -> if (response.code == 409) "本地图片来自旧版" else null
            else -> null
        }
    }

    fun record(request: ImageRequest, cause: Throwable) {
        val response = readerResponse(cause) ?: return
        val value = response.header("Retry-After")?.trim() ?: return
        if (value.isEmpty() || !value.all { it in '0'..'9' }) return
        val seconds = value.toLongOrNull() ?: Long.MAX_VALUE
        if (seconds == 0L) return
        val now = SystemClock.elapsedRealtime()
        val millis = seconds.coerceAtMost((Long.MAX_VALUE - now) / 1000) * 1000
        failures[request.data.toString()] = MangaPageCooldown(now, now + millis, failureHint(cause))
    }

    fun allowRetry(request: ImageRequest): Boolean {
        val key = request.data.toString()
        val cooldown = failures[key] ?: return true
        if (SystemClock.elapsedRealtime() < cooldown.until) return false
        failures.remove(key)
        return true
    }
}

@Composable
internal fun RetryableMangaPage(
    model: ImageRequest,
    imageLoader: ImageLoader,
    contentDescription: String,
    contentScale: ContentScale,
    modifier: Modifier,
    failureModifier: Modifier,
    index: Int,
    attempt: Int,
    cooldowns: MangaPageCooldowns,
    onRetry: (Int, ImageRequest) -> Unit,
    onLocalRepair: ((String) -> Unit)? = null,
    markFailed: @Composable () -> Unit,
    success: @Composable SubcomposeAsyncImageScope.(AsyncImagePainter.State.Success) -> Unit,
    loading: @Composable SubcomposeAsyncImageScope.(AsyncImagePainter.State.Loading) -> Unit,
) {
    val cooldown = cooldowns[model]
    val failure: @Composable (String?) -> Unit = { hint ->
        markFailed()
        FailedMangaPage(index, contentDescription, attempt, cooldown, hint, failureModifier) {
            onRetry(attempt, model)
        }
    }
    if (cooldown != null) {
        // Re-entering the viewport must not start another Coil request during cooldown.
        Box(modifier, contentAlignment = Alignment.Center) { failure(cooldown.hint) }
    } else {
        SubcomposeAsyncImage(model, contentDescription, imageLoader, modifier = modifier,
            contentScale = contentScale, success = success, loading = loading,
            onError = { state -> cooldowns.record(state.result.request, state.result.throwable) },
            error = { state ->
                val reason = cooldowns.localRepairReason(state.result.throwable)
                if (onLocalRepair != null && reason != null) {
                    markFailed()
                    LaunchedEffect(model, reason) { onLocalRepair(reason) }
                    Box(failureModifier, contentAlignment = Alignment.Center) {
                        Text("$contentDescription$reason", color = WnColors.danger)
                    }
                } else failure(cooldowns.failureHint(state.result.throwable))
            })
    }
}

@Composable
private fun FailedMangaPage(index: Int, pageLabel: String, attempt: Int, cooldown: MangaPageCooldown?, hint: String?, modifier: Modifier, retry: () -> Unit) {
    val start = remember(attempt, cooldown) { cooldown?.startedAt ?: SystemClock.elapsedRealtime() }
    val until = cooldown?.until ?: 0L
    val currentRetry by rememberUpdatedState(retry)
    var remaining by remember(until) { mutableLongStateOf((until - SystemClock.elapsedRealtime()).coerceAtLeast(0)) }
    if (until > 0) LaunchedEffect(until) {
        while (remaining > 0) {
            delay((remaining - 1) % 1000 + 1)
            remaining = (until - SystemClock.elapsedRealtime()).coerceAtLeast(0)
        }
    }
    if (attempt < 2) LaunchedEffect(attempt, start, until) {
        val automaticAt = maxOf(until, start + if (attempt == 0) 3000 else 8000)
        // Recheck the same monotonic deadline even if the UI timer wakes early.
        var wait = automaticAt - SystemClock.elapsedRealtime()
        while (wait > 0) {
            delay(wait)
            wait = automaticAt - SystemClock.elapsedRealtime()
        }
        currentRetry()
    }
    Column(modifier, verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
        Text("${pageLabel}加载失败" + if (attempt < 2) "，自动重试中…" else "",
            color = WnColors.danger, style = MaterialTheme.typography.labelSmall, textAlign = TextAlign.Center)
        if (hint != null) Text(hint, style = MaterialTheme.typography.bodySmall, textAlign = TextAlign.Center)
        Spacer(Modifier.height(6.dp))
        OutlinedButton(onClick = retry, enabled = remaining == 0L, modifier = Modifier.testTag("manga_page_retry_$index")) {
            Text(if (remaining > 0) "${(remaining - 1) / 1000 + 1} 秒后可重试" else "重试这一页")
        }
    }
}
