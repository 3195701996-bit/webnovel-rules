package com.webnovel.mobile

import android.net.Uri
import coil.ImageLoader
import coil.decode.ImageSource
import coil.fetch.Fetcher
import coil.fetch.SourceResult
import coil.request.Options
import coil.request.Tags
import kotlinx.coroutines.InternalCoroutinesApi
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.job
import okhttp3.Call
import okhttp3.Interceptor
import okhttp3.Response
import okio.ForwardingSource
import okio.buffer

/** Headers can finish before the decoder finishes consuming the HTTP body. */
private class MangaImageLease {
    private var call: Call? = null
    private var cancelled = false

    @Synchronized fun attach(value: Call) {
        if (cancelled) value.cancel() else call = value
    }

    fun cancel() {
        val active = synchronized(this) { cancelled = true; call }
        active?.cancel()
    }

    @Synchronized fun release() { call = null }
}

internal object MangaImageBodyCancellation : Interceptor {
    override fun intercept(chain: Interceptor.Chain): Response {
        chain.request().tag(MangaImageLease::class.java)?.attach(chain.call())
        return chain.proceed(chain.request())
    }
}

/** Keep Coil's transport, credentials and disk cache; extend cancellation through decoding. */
internal object MangaImageBodyFetcher : Fetcher.Factory<Uri> {
    override fun create(data: Uri, options: Options, imageLoader: ImageLoader): Fetcher? {
        if (data.scheme !in setOf("http", "https")) return null
        val lease = MangaImageLease()
        val tagged = options.copy(tags = Tags.from(options.tags.asMap() + (MangaImageLease::class.java to lease)))
        // Request-level factories are prepended to a copy, never imageLoader.components.
        val delegate = imageLoader.components.newFetcher(data, tagged, imageLoader)?.first ?: return null
        return Fetcher {
            @OptIn(InternalCoroutinesApi::class)
            val handle = currentCoroutineContext().job.invokeOnCompletion(onCancelling = true, invokeImmediately = true) {
                if (it != null) lease.cancel()
            }
            var transferred = false
            try {
                val result = delegate.fetch()
                if (result is SourceResult && result.source.fileOrNull() == null) {
                    val original = result.source
                    val stream = object : ForwardingSource(original.source()) {
                        override fun close() {
                            try { original.close() }
                            finally { handle.dispose(); lease.release() }
                        }
                    }.buffer()
                    transferred = true
                    SourceResult(ImageSource(stream, options.context), result.mimeType, result.dataSource)
                } else result // Already-local files keep Coil's zero-copy file path.
            } finally {
                if (!transferred) { handle.dispose(); lease.release() }
            }
        }
    }
}
