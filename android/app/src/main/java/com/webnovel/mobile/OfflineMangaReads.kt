package com.webnovel.mobile

import org.json.JSONObject
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import java.security.MessageDigest
import java.util.UUID

/** Publish immutable observations. The engine removes a file only after committing its contents. */
internal object OfflineMangaReads {
    private var previous: Pair<File, String>? = null
    private var lastTimestamp = 0.0

    private fun directory(root: File) = File(root, "manga/_offline_reads")
    private fun prefix(source: String, comic: String): String {
        val key = OfflineStore.canonicalMangaSource(source) + ":" + OfflineStore.canonicalMangaId(source, comic)
        return MessageDigest.getInstance("SHA-256").digest(key.toByteArray()).joinToString("") { "%02x".format(it) } + "-"
    }

    @Synchronized fun record(root: File, source: String, comic: String, index: Int, row: JSONObject, title: String = "") {
        val dir = directory(root)
        if (!dir.mkdirs() && !dir.isDirectory) throw IOException("无法创建本地阅读记录")
        val unique = prefix(source, comic) + UUID.randomUUID()
        val entry = File(dir, "$unique.json")
        val staged = File(dir, "$unique.tmp")
        // Some devices report the same wall-clock millisecond for two observations.
        val ts = maxOf(System.currentTimeMillis() / 1000.0, Math.nextUp(lastTimestamp))
        lastTimestamp = ts
        val event = JSONObject(row.toString()).put("source", source).put("comic_id", comic)
            .put("idx", index).put("ts", ts).put("title", title)
        try {
            staged.outputStream().use {
                it.write(event.toString().toByteArray())
                it.fd.sync()
            }
            if (!staged.renameTo(entry)) throw IOException("无法保存本地阅读记录")
        } finally { staged.delete() }
        val chapterKey = "$source:$comic:" + row.getString("chapter_id")
        previous?.let { (file, key) ->
            if (file.parentFile == dir && key == chapterKey) file.delete()
        }
        previous = entry to chapterKey
    }

    @Synchronized fun pending(root: File, source: String, comic: String): List<JSONObject> {
        val dir = directory(root)
        if (!dir.isDirectory) return emptyList()
        val start = prefix(source, comic)
        val entries = dir.listFiles { _, name -> name.startsWith(start) && name.endsWith(".json") }
            ?: throw IOException("无法读取本地阅读记录")
        return entries.mapNotNull {
            try { JSONObject(it.readText()) }
            catch (_: FileNotFoundException) { null } // Already in engine history, read immediately afterwards.
        }
    }
}
