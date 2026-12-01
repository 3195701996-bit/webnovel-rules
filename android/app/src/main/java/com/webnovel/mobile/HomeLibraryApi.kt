package com.webnovel.mobile

import android.net.Uri
import org.json.JSONObject

internal fun mangaCopyOrigin(source: String): String? = when (source) {
    "komga" -> "家庭书库副本"
    "local_cbz" -> "本地 CBZ 导入"
    else -> null
}

internal data class HomeLibraryItem(val id: String, val title: String, val detail: String = "", val url: String = "")
internal data class HomeLibraryPage(val items: List<HomeLibraryItem>, val pages: Int = 1, val pending: Int? = null)

internal data class ServerBookmark(val book: String, val title: String, val page: Int, val total: Int, val completed: Boolean)
internal data class ServerBookmarks(val items: List<ServerBookmark>, val pages: Int, val pending: Int)

internal class HomeLibraryFailure(message: String) : Exception(message)

internal fun Exception.homeLibraryMessage() = (this as? HomeLibraryFailure)?.message ?: "家庭书库响应异常，请重试。"

internal class HomeLibraryApi(private val gateway: MangaSearchGateway, private val port: Int) {
    // Error bodies are never presented or logged; a remote server can echo credentials.
    private fun HttpText.result(): JSONObject {
        if (!ok) throw HomeLibraryFailure(when (code) {
            400 -> "请核对服务器地址、名称和密钥。"
            401, 403 -> "账号或密钥无权访问，请核对权限或更新密钥。"
            409 -> "当前内容已变化或尚未完整，请核对目录和下载后重试。"
            404 -> "找不到该连接或书库，请返回并刷新。"
            else -> "无法访问家庭书库，请检查连接后重试。"
        })
        return JSONObject(body)
    }

    private fun connection(row: JSONObject) = HomeLibraryItem(row.getString("id"), row.getString("name"),
        row.getString("account"), row.getString("url"))

    suspend fun load(route: Dest.HomeLibraries, page: Int, query: String): HomeLibraryPage {
        val account = Uri.encode(route.connection)
        val library = Uri.encode(route.library)
        val path = when {
            route.connection.isEmpty() -> "/api/home-libraries/connections"
            route.library.isEmpty() -> "/api/home-libraries/$account/libraries"
            else -> "/api/home-libraries/$account/libraries/$library/series?page=$page&q=${Uri.encode(query)}"
        }
        val data = gateway.httpText(port, path).result()
        val rows = data.getJSONArray("items")
        return HomeLibraryPage(List(rows.length()) { i ->
            val row = rows.getJSONObject(i)
            when {
                route.connection.isEmpty() -> connection(row)
                route.library.isEmpty() -> HomeLibraryItem(row.getString("id"), row.getString("title"))
                else -> {
                    val work = row.getString("comic_id")
                    check(work == "${route.connection}~${row.getString("id")}")
                    HomeLibraryItem(work, row.getString("title"), (row.opt("books") as? Number)?.let { "${it.toInt()} 册" }.orEmpty())
                }
            }
        }, if (route.library.isEmpty()) 1 else data.getInt("pages"), data.opt("pending_progress") as? Int)
    }

    suspend fun connect(name: String, url: String, key: String): HomeLibraryItem {
        val payload = JSONObject().put("name", name).put("base_url", url).put("api_key", key)
        val reply = gateway.httpPost(port, "/api/home-libraries/connections", payload.toString()).result()
        return connection(reply.getJSONObject("item"))
    }

    suspend fun bookmarks(route: Dest.HomeLibraries, page: Int): ServerBookmarks {
        val account = Uri.encode(route.connection)
        val series = Uri.encode(route.series)
        val data = gateway.httpText(port, "/api/home-libraries/$account/series/$series/progress?page=$page").result()
        val rows = data.getJSONArray("items")
        return ServerBookmarks(List(rows.length()) { i ->
            val row = rows.getJSONObject(i)
            val position = ServerBookmark(row.getString("book"), row.getString("title"), row.getInt("page"),
                row.getInt("total"), row.getBoolean("completed"))
            check(position.book.isNotBlank() && position.page in 1..position.total)
            position
        }, data.getInt("pages"), data.getInt("pending_progress"))
    }

    suspend fun importCopy(work: String): String {
        val data = gateway.httpPost(port, "/api/manga/komga/${Uri.encode(work)}/import-local", JSONObject().toString()).result()
        check(data.getBoolean("ok") && data.getString("source") == "local_cbz")
        return data.getString("comic_id").also { check(it.isNotBlank()) }
    }

    suspend fun sync(account: String): Int = gateway.httpPost(port,
        "/api/home-libraries/${Uri.encode(account)}/sync-progress", JSONObject().toString()).result().getInt("pending_progress")

    suspend fun remove(id: String) {
        check(gateway.httpDelete(port, "/api/home-libraries/connections/${Uri.encode(id)}").result().getBoolean("ok")) {
            "移除连接失败，请重试。"
        }
    }
}
