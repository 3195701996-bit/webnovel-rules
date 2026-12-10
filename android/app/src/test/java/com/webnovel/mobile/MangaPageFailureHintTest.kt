package com.webnovel.mobile

import coil.network.HttpException
import java.net.SocketTimeoutException
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MangaPageFailureHintTest {
    private val failures = MangaPageCooldowns(8123)
    private val page = "http://127.0.0.1:8123/api/manga/jm/book/chapter/part/img/0"

    private fun error(status: Int, url: String = page, reason: String? = null): HttpException {
        val response = Response.Builder().request(Request.Builder().url(url).build())
            .protocol(Protocol.HTTP_1_1).code(status).message("fixture")
        if (reason != null) response.header("X-Reader-Image-Error", reason)
        return HttpException(response.build())
    }

    @Test fun distinguishesLocalAndOnlinePagesAndTransientFailures() {
        for (mode in listOf("local", "cached")) {
            assertEquals("本机没有这一页，可返回详情查看已下载内容。", failures.failureHint(error(404, "$page?catalog=$mode")))
        }
        assertEquals("找不到这一页，可返回目录重新打开本章。", failures.failureHint(error(404)))
        assertEquals("等待图片超时，可稍后再试。", failures.failureHint(SocketTimeoutException()))
        assertEquals("图片服务暂时不可用，可稍后再试。", failures.failureHint(error(503)))
        assertEquals("图片地址未通过公网校验，请检查当前网络的 DNS 或代理配置后重试。",
            failures.failureHint(error(502, reason = "image-address-rejected")))
        assertEquals("图片服务暂时不可用，可稍后再试。", failures.failureHint(error(502)))
        assertEquals("阅读器暂时未能取回这一页。", failures.failureHint(error(500)))
        assertEquals("图片请求过于频繁，请稍后再试。", failures.failureHint(error(429)))
    }

    @Test fun staleCacheRequiresAnExplicitReasonFromTheReader() {
        assertEquals("本地图片来自旧版，需联网重新获取本章。",
            failures.failureHint(error(409, reason = "stale-image-cache")))
        assertNull(failures.failureHint(error(409)))
        assertNull(failures.failureHint(error(409, page.replace(":8123", ":8124"), "stale-image-cache")))
        assertNull(failures.failureHint(error(503, "https://publisher.invalid/cover")))
    }
}
