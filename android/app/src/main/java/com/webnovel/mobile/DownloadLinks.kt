package com.webnovel.mobile

import android.net.Uri
import androidx.compose.runtime.*
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

internal data class LinkEdition(val kind: String, val source: String, val key: String)

internal data class LinkCommand(val edition: LinkEdition, val title: String, val sourceName: String, val body: JSONObject) {
    val sourceLabel get() = listOf(if (edition.kind == "novel") "小说" else "漫画",
        sourceName.takeUnless { it == edition.source }.orEmpty(), edition.source).filter(String::isNotBlank).joinToString(" · ")
}

internal data class DownloadLinkRow(val url: String, val title: String, val direct: LinkCommand?,
                                    val options: List<LinkCommand>, val error: String)

private fun JSONObject.string(key: String) = (opt(key) as? String).orEmpty()

private fun matchesMangaQueue(endpoint: String, source: String, key: String): Boolean {
    val uri = Uri.parse(endpoint)
    if (!endpoint.startsWith("/api/manga/") || uri.encodedQuery != null || uri.encodedFragment != null) return false
    // Flask and Android may spell punctuation differently when escaping one path segment.
    val parts = uri.encodedPath.orEmpty().split('/')
    return parts.size == 6 && parts.last() == "download" && Uri.decode(parts[3]) == source && Uri.decode(parts[4]) == key
}

private fun JSONObject.command(): LinkCommand? {
    val kind = string("kind")
    val source = string("source")
    val key = string("key")
    val endpoint = string("endpoint")
    val body = optJSONObject("body") ?: return null
    if (source.isBlank() || key.isBlank()) return null
    val matches = when (kind) {
        "novel" -> endpoint == "/api/tasks" && body.opt("source_uid") == source && body.string("book_url").isNotBlank() &&
            body.keys().asSequence().all { it in setOf("source_uid", "book_url") }
        "manga" -> matchesMangaQueue(endpoint, source, key) &&
            body.keys().asSequence().all { it in setOf("title", "cover", "chapters") }
        else -> false
    }
    return if (matches) LinkCommand(LinkEdition(kind, source, key), string("title"), string("source_name"), body) else null
}

private suspend fun previewLinks(gateway: MangaSearchGateway, port: Int, links: List<String>): List<DownloadLinkRow> {
    val data = gateway.httpPost(port, "/api/download-links/preview",
        JSONObject().put("links", JSONArray(links)).toString()).parsed()
    data.string("error").takeIf(String::isNotBlank)?.let { error(it) }
    val rows = data.getJSONArray("items")
    return List(rows.length()) { index ->
        val row = rows.getJSONObject(index)
        val options = row.optJSONArray("options")?.let { list ->
            (0 until list.length()).mapNotNull { list.getJSONObject(it).command() }.distinctBy { it.edition }
        }.orEmpty()
        val issue = row.string("error")
        val direct = row.command().takeIf { options.isEmpty() && issue.isBlank() }
        DownloadLinkRow(row.string("url"), row.string("title"), direct, options, issue.ifBlank {
            if (direct == null && options.isEmpty()) "没有可提交的下载任务" else ""
        })
    }
}

private suspend fun enqueue(gateway: MangaSearchGateway, port: Int, command: LinkCommand): String {
    val body = command.body
    if (command.edition.kind == "novel") {
        val response = gateway.httpPost(port, "/api/tasks", JSONObject().put("source_uid", body.getString("source_uid"))
            .put("book_url", body.getString("book_url")).toString())
        val result = response.parsed()
        check(result.string("id").isNotBlank()) { result.string("error").ifBlank { "未收到任务编号，请核对队列" } }
        return "已提交到队列"
    }
    val request = JSONObject()
    if (body.has("title")) request.put("title", body.getString("title"))
    if (body.has("cover")) request.put("cover", body.getString("cover"))
    if (body.has("chapters")) request.put("chapters", body.getJSONArray("chapters"))
    val result = gateway.httpPost(port, mangaPath(command.edition.source, command.edition.key, "/download"), request.toString()).parsed()
    check(result.optBoolean("ok")) { result.string("error").ifBlank { "漫画任务未确认" } }
    return result.optString("favorite_warning").ifBlank {
        when (result.getString("status")) {
            "done" -> "队列中已有已完成任务"
            "running" -> "已进入下载队列，正在处理"
            else -> "已提交到队列"
        }
    }
}

internal data class LinkOutcome(val success: Boolean, val message: String)

/** Keep an in-flight batch and each acknowledgement across an Activity recreation. */
internal class DownloadLinksBatch : ViewModel() {
    var input by mutableStateOf("")
        private set
    var rows by mutableStateOf<List<DownloadLinkRow>?>(null)
        private set
    private val choices = mutableStateMapOf<Int, LinkCommand>()
    val selected = mutableStateListOf<Int>()
    val outcomes = mutableStateMapOf<Int, LinkOutcome>()
    val accepted = mutableStateMapOf<LinkEdition, String>()
    var loading by mutableStateOf(false)
        private set
    var current by mutableStateOf<Int?>(null)
        private set
    var error by mutableStateOf("")
    val busy get() = loading || current != null
    val finished get() = !busy && outcomes.isNotEmpty()

    fun command(index: Int) = choices[index] ?: rows?.getOrNull(index)?.direct

    fun choose(index: Int, option: LinkCommand) {
        if (busy || finished || command(index)?.edition in accepted || choices[index] == option) return
        selected.remove(index)
        choices[index] = option
    }

    fun selectable(): List<Int> {
        val indexes = rows?.indices ?: return emptyList()
        // Preserve earlier explicit checks if an ambiguous row now names the same edition.
        val seen = mutableSetOf<LinkEdition>()
        return (selected + indexes).distinct().filter { index ->
            command(index)?.let { it.edition !in accepted && seen.add(it.edition) } == true
        }
    }

    fun edit(value: String) {
        if (busy) return
        input = value
        rows = null
        error = ""
        choices.clear()
        outcomes.clear()
        selected.clear()
    }

    fun close() {
        if (busy) return
        edit("")
        accepted.clear()
    }

    fun backToPreview() {
        if (busy) return
        selected.removeAll { outcomes[it]?.success == true }
        outcomes.clear()
    }

    fun retryPreview(gateway: MangaSearchGateway, port: Int, index: Int) {
        val items = rows ?: return
        if (busy || items[index].options.isNotEmpty() || command(index) != null) return
        loading = true
        viewModelScope.launch {
            try {
                val old = items[index]
                val replacement = try {
                    previewLinks(gateway, port, listOf(old.url)).single()
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { old.copy(error = e.message ?: "重新识别失败") }
                rows = items.toMutableList().apply { set(index, replacement) }
            } finally { loading = false }
        }
    }

    fun preview(gateway: MangaSearchGateway, port: Int) {
        if (busy) return
        val links = input.lineSequence().map(String::trim).filter(String::isNotBlank).toList()
        if (links.isEmpty()) return
        if (links.size > 100) {
            error = "一次最多预览 100 行，当前有 ${links.size} 行。"
            return
        }
        edit(input)
        loading = true
        viewModelScope.launch {
            try { rows = previewLinks(gateway, port, links) }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { error = e.message ?: "读取预览失败" }
            finally { loading = false }
        }
    }

    fun submit(gateway: MangaSearchGateway, port: Int, retryIndex: Int? = null) {
        if (busy) return
        val batch = selected.sorted().filter { index ->
            (outcomes.isEmpty() || outcomes[index]?.success == false) && (retryIndex == null || retryIndex == index)
        }.mapNotNull { index -> command(index)?.takeUnless { it.edition in accepted }?.let { index to it } }.distinctBy { it.second.edition }
        if (batch.isEmpty()) return
        current = batch.first().first
        viewModelScope.launch {
            try {
                for ((index, command) in batch) {
                    current = index
                    outcomes[index] = try {
                        val message = enqueue(gateway, port, command)
                        accepted[command.edition] = message
                        LinkOutcome(true, message)
                    } catch (e: CancellationException) { throw e }
                    catch (e: Exception) { LinkOutcome(false, e.message ?: "任务提交失败") }
                }
            } finally { current = null }
        }
    }
}
