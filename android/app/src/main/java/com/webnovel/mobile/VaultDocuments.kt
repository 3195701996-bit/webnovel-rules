package com.webnovel.mobile

import android.content.Context
import android.net.Uri
import android.provider.DocumentsContract as Docs
import org.json.JSONObject
import java.nio.ByteBuffer
import java.security.MessageDigest
import java.util.UUID

internal fun vaultHash(text: String): String = MessageDigest.getInstance("SHA-256")
    .digest(text.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }

internal fun vaultToken(key: String, id: String) = vaultHash(key + '\u0000' + id)
internal fun vaultLink(key: String, id: String): Uri = Uri.Builder().scheme("webnovel").authority("annotation")
    .appendPath(key).appendPath(id).build()

internal class VaultBlock(val token: String) {
    private val begin = "<!-- webnovel:begin:v1:$token -->"
    private val end = "<!-- webnovel:end:v1:$token -->"
    fun make(markdown: String, link: Uri): String {
        val body = markdown.replace("\r\n", "\n").replace('\r', '\n').trimEnd('\n')
        val result = "$begin\n$body\n\n[回到原文](<$link>)\n$end"
        check(range(result) == result.indices) { "摘录含有重复的投递标记。" }
        return result
    }
    fun range(text: String): IntRange {
        fun marker(line: String): MatchResult {
            val start = if (text.startsWith('\uFEFF')) 1 else 0
            return Regex("(?:\\A|(?<=[\\r\\n]))" + Regex.escape(line) + "(?=[\\r\\n]|\\z)").findAll(text.substring(start)).singleOrNull()
                ?: error("投递标记缺失或重复，请核对原文件。")
        }
        val shift = if (text.startsWith('\uFEFF')) 1 else 0
        val first = marker(begin).range.first + shift
        val last = marker(end).range.last + shift
        check(first < last) { "投递标记顺序异常，请核对原文件。" }
        return first..last
    }
}

internal open class VaultTree(private val context: Context, val tree: Uri) {
    private val resolver get() = context.contentResolver
    private val parent = Docs.buildDocumentUriUsingTree(tree, Docs.getTreeDocumentId(tree))
    private val children = Docs.buildChildDocumentsUriUsingTree(tree, Docs.getTreeDocumentId(tree))

    fun requireGrant() {
        check(resolver.persistedUriPermissions.any { it.uri == tree && it.isReadPermission && it.isWritePermission }) {
            "目录授权已失效，请重新选择原目录后重试。"
        }
    }

    fun lookup(name: String): Uri? {
        val columns = arrayOf(Docs.Document.COLUMN_DOCUMENT_ID, Docs.Document.COLUMN_DISPLAY_NAME)
        val cursor = checkNotNull(resolver.query(children, columns, null, null, null)) { "无法读取目录，请重试。" }
        return cursor.use {
            var found: Uri? = null
            while (it.moveToNext()) if (it.getString(1) == name) {
                check(found == null) { "目录内有多个同名文件，请核对。" }
                found = Docs.buildDocumentUriUsingTree(tree, it.getString(0))
            }
            check(!it.extras.getBoolean(Docs.EXTRA_LOADING) && it.extras.getString(Docs.EXTRA_ERROR).isNullOrEmpty()) {
                "目录未完整读取，请重试。"
            }
            found
        }
    }
    open fun read(uri: Uri): String = checkNotNull(resolver.openInputStream(uri)).use {
        Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(it.readBytes())).toString()
    }
    private fun rename(uri: Uri, name: String): Uri {
        check(lookup(name) == null) { "目标名称已被占用，请核对文件。" }
        val moved = checkNotNull(Docs.renameDocument(resolver, uri, name)) { "此目录无法安全重命名文件。" }
        check(lookup(name) == moved) { "文档提供方更改了文件名称，请核对目录。" }
        return moved
    }
    private fun create(name: String): Uri {
        val uri = checkNotNull(Docs.createDocument(resolver, parent, "text/markdown", name)) { "无法在所选目录创建文件。" }
        check(lookup(name) == uri) { "文档提供方未保留指定文件名，请核对目录。" }
        return uri
    }

    // Return false only if the requested bytes have already been published and need acknowledging.
    fun cancel(file: String, plan: JSONObject): Boolean {
        requireGrant()
        val nonce = plan.getString("nonce")
        val dest = lookup(file)
        val backup = lookup(".webnovel-$nonce-old.md")
        val stage = lookup(".webnovel-$nonce-new.md")
        if (plan.optBoolean("publishing") && dest != null && stage == null) {
            val actual = read(dest)
            val block = VaultBlock(plan.optString("token", file.removePrefix("webnovel-").removeSuffix(".md")))
            if (actual == plan.getString("text") || runCatching {
                    vaultHash(actual.substring(block.range(actual))) == plan.getString("digest")
                }.getOrDefault(false)) return false
            check(backup == null && dest.toString() == plan.optString("original")) { "目标文件已变化，旧副本已保留。" }
        }
        if (backup != null) {
            check(dest == null) { "目标名称已被占用，原文件副本已保留。" }
            rename(backup, file)
        }
        if (stage != null) {
            val bytes = checkNotNull(resolver.openInputStream(stage)).use { it.readBytes() }
            val target = plan.getString("text").toByteArray()
            check(bytes.size <= target.size && bytes.indices.all { bytes[it] == target[it] }) { "暂存文件已被修改，已保留。" }
            check(Docs.deleteDocument(resolver, stage)) { "暂存文件清理失败，请重试。" }
        }
        return true
    }

    // Write and verify a new sibling before renaming the existing document. The journal survives
    // either rename and keeps the original available until the final file has been read back.
    fun apply(file: String, plan: JSONObject, save: () -> Unit): Uri {
        requireGrant()
        val nonce = plan.getString("nonce")
        val stageName = ".webnovel-$nonce-new.md"
        val backupName = ".webnovel-$nonce-old.md"
        val prepared = plan.getString("text")
        var target = prepared
        var before = plan.getString("before")
        val original = plan.optString("original")
        var dest = lookup(file)
        var backup = lookup(backupName)
        fun retireBackup() {
            backup?.let {
                check(vaultHash(read(it)) == before) { "原文件在写入期间被编辑，旧副本已保留，请核对。" }
                check(Docs.deleteDocument(resolver, it)) { "旧副本尚未清理，请重试。" }
            }
        }
        val disk = dest?.let(::read)
        val block = VaultBlock(plan.optString("token", file.removePrefix("webnovel-").removeSuffix(".md")))
        val expected = plan.getString("digest")
        val landed = disk == target || (disk != null && plan.optBoolean("publishing") && expected.isNotEmpty() &&
            runCatching { vaultHash(disk.substring(block.range(disk))) == expected }.getOrDefault(false))
        if (dest != null && landed && (plan.optBoolean("publishing") || dest.toString() == original)) {
            retireBackup()
            return dest
        }
        if (dest == null && original.isNotEmpty() && backup == null) error("已投递文件已被移动，请放回原目录。")
        if (dest != null) {
            check(dest.toString() == original && backup == null) { "目标已有同名文件，请核对。" }
            val latest = requireNotNull(disk)
            if (vaultHash(latest) != before) {
                val range = block.range(latest)
                check(vaultHash(latest.substring(range)) == plan.getString("oldDigest")) { "受管块已被编辑，请核对原文件。" }
                val replacement = if (expected.isEmpty()) "" else target.substring(block.range(target))
                target = latest.replaceRange(range, replacement)
                before = vaultHash(latest)
                plan.put("previousStage", vaultHash(prepared)).put("text", target).put("before", before)
                save()
            }
        }
        var stage = lookup(stageName)
        if (stage == null) stage = create(stageName)
        val stagedBytes = checkNotNull(resolver.openInputStream(stage)).use { it.readBytes() }
        if (!stagedBytes.contentEquals(target.toByteArray(Charsets.UTF_8))) {
            val priorStage = prepared.toByteArray()
            val previous = plan.optString("previousStage")
            check(stagedBytes.size <= priorStage.size && stagedBytes.indices.all { stagedBytes[it] == priorStage[it] } ||
                previous.isNotEmpty() && vaultHash(stagedBytes.toString(Charsets.UTF_8)) == previous) {
                "暂存文件已被编辑，已保留。"
            }
            // Only a transaction's verified staging document is ever truncated.
            writeStage(stage, target.toByteArray(Charsets.UTF_8))
            check(read(stage) == target) { "暂存文件回读不符，请重试。" }
        }
        if (dest != null) {
            check(vaultHash(read(dest)) == before) { "文件已被编辑，请重新检查。" }
            backup = rename(dest, backupName)
        }
        if (backup != null && vaultHash(read(backup)) != before) {
            if (lookup(file) == null) rename(backup, file)
            error("原文件被同时编辑，已保留，请重新检查。")
        }
        plan.put("publishing", true)
        save()
        dest = try { rename(stage, file) } catch (e: Exception) {
            // A provider may allow the first rename and reject the second. Put the original back
            // under its visible name if publication failed before the target appeared.
            val retained = backup
            if (retained != null && lookup(file) == null) {
                rename(retained, file)
                plan.put("publishing", false)
                save()
            }
            throw e
        }
        check(read(dest) == target) { "投递后回读不符，已保留旧副本。" }
        retireBackup()
        return dest
    }

    open fun writeStage(uri: Uri, bytes: ByteArray) {
        checkNotNull(resolver.openOutputStream(uri, "wt")).use { it.write(bytes) }
    }

    fun plan(old: String?, doc: Uri?, result: String, revision: String, block: String): JSONObject = JSONObject()
        .put("nonce", UUID.randomUUID().toString()).put("original", doc?.toString().orEmpty())
        .put("before", old?.let(::vaultHash).orEmpty()).put("text", result)
        .put("revision", revision).put("digest", block.takeIf(String::isNotEmpty)?.let(::vaultHash).orEmpty())
}
