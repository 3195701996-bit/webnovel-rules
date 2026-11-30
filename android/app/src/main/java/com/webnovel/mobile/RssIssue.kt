package com.webnovel.mobile

import java.io.IOException
import java.io.Serializable
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.GregorianCalendar
import java.util.Locale
import java.util.TimeZone
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject

internal enum class RssIssueOrder(val value: String, val label: String) {
    Feed("feed", "按订阅分组"), Newest("newest", "最新在前"), Oldest("oldest", "最早在前")
}

private val utc = TimeZone.getTimeZone("UTC")
private val dayPattern = Regex("[0-9]{4}-[0-9]{2}-[0-9]{2}")

private fun validDay(day: String): Boolean {
    if (day.isEmpty()) return true
    if (!dayPattern.matches(day)) return false
    // The engine uses the proleptic Gregorian calendar, also before October 1582.
    val calendar = GregorianCalendar(utc, Locale.ROOT).apply {
        gregorianChange = Date(Long.MIN_VALUE)
        isLenient = false
        clear()
        set(day.substring(0, 4).toInt(), day.substring(5, 7).toInt() - 1, day.substring(8).toInt())
    }
    return runCatching { calendar.timeInMillis }.isSuccess
}

private fun defaultIssueTitle(): String {
    val day = SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).apply { timeZone = utc }.format(Date())
    return "阅读周刊 $day"
}

private fun encode(value: String) = URLEncoder.encode(value, "UTF-8").replace("+", "%20")

internal data class RssIssueDraft(
    val title: String = defaultIssueTitle(),
    val feeds: List<String> = emptyList(),
    val unread: Boolean = false,
    val since: String = "",
    val until: String = "",
    val limit: String = "20",
    val order: RssIssueOrder = RssIssueOrder.Feed,
) : Serializable {
    fun validationError(): String? {
        val name = title.trim()
        return when {
            name.isEmpty() || name.codePointCount(0, name.length) > 100 || name.any { it < ' ' || it == '\u007f' } ->
                "请填写 1 至 100 个字符的期刊名称"
            feeds.size !in 1..32 || feeds.distinct().size != feeds.size ->
                "请选择 1 至 32 个不同的订阅源"
            feeds.any { it.isEmpty() || it.codePointCount(0, it.length) > 128 } -> "订阅源标识无效，请重新选择"
            !Regex("[0-9]{1,3}").matches(limit) || limit.toInt() !in 1..100 ->
                "每个订阅的篇数须为 1 至 100"
            !validDay(since) || !validDay(until) -> "请输入有效的日期，格式为 yyyy-MM-dd"
            since.isNotEmpty() && until.isNotEmpty() && since > until -> "结束日期不能早于开始日期"
            else -> null
        }
    }

    private fun query(): String {
        validationError()?.let { throw IllegalArgumentException(it) }
        return buildList {
            feeds.forEach { add("feed=" + encode(it)) }
            add("title=" + encode(title.trim()))
            add(if (unread) "unread=1" else "unread=0")
            add("order=" + order.value)
            add("per_feed=" + limit.toInt())
            if (since.isNotEmpty()) add("since=$since")
            if (until.isNotEmpty()) add("until=$until")
        }.joinToString("&")
    }

    fun previewPath() = "/api/rss/issue/preview?" + query()

    fun exportPath(revision: String): String {
        require(revision.isNotBlank()) { "请先预览本期内容" }
        return "/api/rss/issue.epub?" + query() + "&revision=" + encode(revision)
    }
}

internal data class RssIssueSource(val id: String, val title: String, val count: Int)
internal data class RssIssueSample(val title: String, val sourceTitle: String)
internal data class RssIssuePreview(
    val title: String, val total: Int, val revision: String, val sources: List<RssIssueSource>,
    val sample: List<RssIssueSample> = emptyList(),
)

internal fun rssIssueHttpMessage(code: Int): String = when (code) {
    400 -> "期刊规则无效，请检查筛选条件并重新预览"
    404 -> "所选订阅已移除，请返回订阅列表重新选择"
    409 -> "本期内容已变化，请重新预览后保存"
    422 -> "没有符合条件的缓存正文，或本期内容过大，请调整范围"
    else -> "本机引擎请求失败（HTTP $code），请重试"
}

// The generic engine gateway logs its request paths. Keep issue queries off that path.
internal suspend fun previewRssIssue(ep: EngineEndpoint, draft: RssIssueDraft): RssIssuePreview = withContext(Dispatchers.IO) {
    val connection = Export.openLocalGet(ep.port, ep.token, draft.previewPath(), 120_000)
    try {
        val code = connection.responseCode
        if (code != 200) throw ExportHttpException(code, rssIssueHttpMessage(code))
        val data = connection.inputStream.bufferedReader(Charsets.UTF_8).use { JSONObject(it.readText()) }
        val rows = data.getJSONArray("sources")
        val sources = List(rows.length()) { i ->
            val row = rows.getJSONObject(i)
            RssIssueSource(row.getString("id"), row.getString("title"), row.getInt("count"))
        }
        val labels = sources.associate { it.id to it.title }
        val sample = data.optJSONArray("sample")?.let { articles ->
            List(minOf(5, articles.length())) { i ->
                val article = articles.getJSONObject(i)
                RssIssueSample(article.getString("title"), labels.getValue(article.getString("feed")))
            }
        }.orEmpty()
        val result = RssIssuePreview(data.getString("title"), data.getInt("total"), data.getString("revision"), sources, sample)
        if (result.revision.isBlank() || result.title != draft.title.trim() || sources.map { it.id } != draft.feeds ||
            sources.any { it.count !in 0..draft.limit.toInt() } || result.total != sources.sumOf { it.count }) {
            throw IOException("期刊预览数据不完整")
        }
        result
    } finally {
        connection.disconnect()
    }
}
