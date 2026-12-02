package com.webnovel.mobile

import android.content.ContentResolver
import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.nio.ByteBuffer

internal data class BuddyPosition(val url: String, val revision: String, val paragraph: Int,
                                  val start: Int, val end: Int, val chapter: String, val label: String) {
    fun anchor() = JSONObject().put("chapter_url", url).put("revision", revision)
        .put("paragraph", paragraph).put("start", start).put("end", end)
}

internal data class BuddyMessage(val id: String, val own: Boolean, val text: String, val chapter: String, val paragraph: Int)
internal data class BuddyPage(val edition: String, val title: String, val notes: List<BuddyMessage>,
                             val locked: Int, val positions: List<BuddyPosition>, val more: Boolean)
internal data class BuddyCounts(val added: Int, val existing: Int, val visible: Int, val locked: Int)

private fun <T> JSONArray.rows(read: (JSONObject) -> T) = List(length()) { read(getJSONObject(it)) }

internal class BuddyAttachment(private val original: String) {
    // Return the selected file verbatim. The server validates types, notes and edition.
    fun body(): String {
        val document = JSONObject(original)
        document.get("format")
        document.get("version")
        document.get("edition")
        document.get("notes")
        return original
    }
}

internal class BuddyNotesApi(private val gateway: EngineGateway, private val port: Int, key: String) {
    private val path = bookPath(key, "/buddy-notes")

    suspend fun list(chapter: String?, number: Int): BuddyPage {
        val query = "?position_page=$number" + chapter?.let { "&chapter_url=" + Uri.encode(it) }.orEmpty()
        val data = gateway.httpText(port, path + query).parsed()
        return BuddyPage(data.getString("edition"), data.getString("title"), data.getJSONArray("items").rows {
            BuddyMessage(it.getString("id"), it.getBoolean("own"), it.getString("text"), it.getString("chapter"), it.getInt("paragraph"))
        }, data.getInt("locked"), data.getJSONArray("positions").rows {
            BuddyPosition(it.getString("chapter_url"), it.getString("revision"), it.getInt("paragraph"),
                it.getInt("start"), it.getInt("end"), it.getString("chapter"), it.getString("label"))
        }, data.getBoolean("more_positions"))
    }

    suspend fun add(edition: String, position: BuddyPosition, text: String) {
        gateway.httpPost(port, path, JSONObject().put("edition", edition).put("position", position.anchor())
            .put("text", text).toString()).parsed().getString("id")
    }

    suspend fun delete(edition: String, id: String) {
        gateway.httpDelete(port, "$path/${Uri.encode(id)}?edition=${Uri.encode(edition)}").parsed()
    }

    suspend fun export(edition: String, ids: Set<String>): String {
        val reply = gateway.httpPost(port, "$path/export",
            JSONObject().put("edition", edition).put("ids", JSONArray(ids.toList())).toString())
        reply.parsed()
        return reply.body
    }

    suspend fun receive(attachment: BuddyAttachment, confirm: Boolean): BuddyCounts {
        val reply = try {
            if (confirm) gateway.httpPost(port, "$path/import", attachment.body())
            else gateway.httpPost(port, "$path/preview", attachment.body())
        } catch (_: org.json.JSONException) {
            throw IOException("请选择完整的共读 JSON 文件。")
        }
        // File contents and parser diagnostics must never reach the preview or accessibility tree.
        if (!reply.ok) throw IOException(when (reply.code) {
            409 -> "版次或文件内容不符，请核对所选书籍后重试。"
            413 -> "文件超过共读导入上限。"
            400, 422 -> "文件格式或留言位置无效，请选择完整的共读 JSON 文件。"
            else -> "本机引擎暂时无法核对这个文件（HTTP ${reply.code}）。"
        })
        val data = JSONObject(reply.body)
        return BuddyCounts(data.getInt("new"), data.getInt("existing"), data.getInt("visible"), data.getInt("locked"))
    }
}

internal suspend fun readBuddyFile(resolver: ContentResolver, uri: Uri): String = withContext(Dispatchers.IO) {
    val buffer = ByteArray(8192)
    val bytes = ByteArrayOutputStream()
    (resolver.openInputStream(uri) ?: throw IOException("无法打开所选文件。")).use { stream ->
        while (true) {
            val n = stream.read(buffer)
            if (n < 0) break
            if (bytes.size() + n > 512 * 1024) throw IOException("共读文件超过 512 KiB。")
            bytes.write(buffer, 0, n)
        }
    }
    Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes.toByteArray())).toString()
}

internal suspend fun saveBuddyFile(resolver: ContentResolver, uri: Uri, raw: String) = withContext(Dispatchers.IO) {
    (resolver.openOutputStream(uri, "wt") ?: throw IOException("无法写入所选文件。")).use {
        it.write(raw.toByteArray(Charsets.UTF_8))
    }
}
