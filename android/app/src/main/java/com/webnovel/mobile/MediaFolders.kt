package com.webnovel.mobile

import android.content.ContentResolver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract as Docs
import android.provider.DocumentsContract.Document as Doc
import java.io.File
import java.io.IOException
import java.io.OutputStream
import java.security.MessageDigest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

internal data class MediaFolder(val tree: Uri, val label: String)
internal data class FolderDocument(val id: String, val path: String, val name: String, val size: Long,
                                   val digest: String, val changed: Boolean)
internal data class FolderScan(val files: List<FolderDocument>, val unchanged: Int, val unreadable: List<String>)

internal class MediaFolders(private val context: Context) {
    private val resolver = context.contentResolver
    private val state = context.getSharedPreferences("local_media_folders", Context.MODE_PRIVATE)
    private val roots get() = state.getStringSet("roots", emptySet()).orEmpty()
    private fun prefix(tree: Uri) = "document/${Uri.encode(tree.toString())}/"
    private fun version(name: String, sha: String) = "$sha/$name"
    private fun grant(tree: Uri) = resolver.persistedUriPermissions.find { it.uri == tree }

    fun all() = roots.map { MediaFolder(Uri.parse(it), state.getString("name/$it", null) ?: it) }.sortedBy { it.label }
    fun authorized(tree: Uri) = grant(tree)?.isReadPermission == true

    suspend fun bind(tree: Uri): MediaFolder = withContext(Dispatchers.IO) {
        changes.withLock {
            require(tree.scheme == ContentResolver.SCHEME_CONTENT && Docs.isTreeUri(tree)) { "请选择一个系统文档目录。" }
            val alreadyHeld = authorized(tree)
            resolver.takePersistableUriPermission(tree, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            try {
                val root = Docs.buildDocumentUriUsingTree(tree, Docs.getTreeDocumentId(tree))
                val label = resolver.query(root, arrayOf(Doc.COLUMN_DISPLAY_NAME, Doc.COLUMN_MIME_TYPE), null, null, null)?.use {
                    check(it.moveToFirst() && it.getString(1) == Doc.MIME_TYPE_DIR) { "所选目录已不存在。" }
                    it.getString(0)
                } ?: throw IOException("无法读取所选目录。")
                val edit = state.edit().putStringSet("roots", roots + tree.toString()).putString("name/$tree", label)
                if (!alreadyHeld) edit.putBoolean("owned/$tree", true)
                check(edit.commit()) { "目录绑定未能保存。" }
                MediaFolder(tree, label)
            } catch (e: Exception) {
                if (!alreadyHeld) resolver.releasePersistableUriPermission(tree, Intent.FLAG_GRANT_READ_URI_PERMISSION)
                throw e
            }
        }
    }

    suspend fun forget(tree: Uri) = withContext(Dispatchers.IO) {
        changes.withLock {
            val permission = grant(tree)
            // Other readers, backup destinations and vaults can already hold this same tree.
            if (state.getBoolean("owned/$tree", false) && permission?.isReadPermission == true && !permission.isWritePermission)
                resolver.releasePersistableUriPermission(tree, Intent.FLAG_GRANT_READ_URI_PERMISSION)
            val edit = state.edit().putStringSet("roots", roots - tree.toString()).remove("name/$tree").remove("owned/$tree")
            val start = prefix(tree)
            state.all.keys.filter { it.startsWith(start) }.forEach { edit.remove(it) }
            check(edit.commit()) { "目录绑定未能移除。" }
        }
    }

    private fun requireAccess(tree: Uri) {
        check(tree.toString() in roots) { "这项目录绑定已移除。" }
        check(authorized(tree)) { "目录授权已失效，请重新授权。" }
    }

    suspend fun scan(tree: Uri): FolderScan = withContext(Dispatchers.IO) {
        requireAccess(tree)
        val candidates = mutableListOf<FolderDocument>()
        val skipped = mutableListOf<String>()
        var same = 0
        val pending = ArrayDeque<Pair<String, String>>()
        val visited = mutableSetOf<String>()
        pending.add(Docs.getTreeDocumentId(tree) to "")
        val start = prefix(tree)
        while (pending.isNotEmpty()) {
            currentCoroutineContext().ensureActive()
            val (parent, path) = pending.removeFirst()
            if (!visited.add(parent)) continue
            val children = Docs.buildChildDocumentsUriUsingTree(tree, parent)
            try {
                val cursor = resolver.query(children, arrayOf(Doc.COLUMN_DOCUMENT_ID, Doc.COLUMN_DISPLAY_NAME,
                    Doc.COLUMN_MIME_TYPE), null, null, null) ?: throw IOException("目录不可读。")
                cursor.use {
                    if (!it.extras.getString(Docs.EXTRA_ERROR).isNullOrBlank()) throw IOException("文件提供方无法列出目录。")
                    if (it.extras.getBoolean(Docs.EXTRA_LOADING)) throw IOException("文件提供方尚未完成读取。")
                    while (it.moveToNext()) {
                        currentCoroutineContext().ensureActive()
                        val id = it.getString(0)
                        val name = it.getString(1) ?: continue
                        val relative = if (path.isEmpty()) name else "$path/$name"
                        if (it.getString(2) == Doc.MIME_TYPE_DIR) {
                            pending.add(id to relative)
                        } else if (localImportName(name).substringAfterLast('.', "").lowercase() in extensions && visited.add(id)) {
                            try {
                                val (digest, size) = fingerprint(Docs.buildDocumentUriUsingTree(tree, id))
                                val last = state.getString(start + id, null)
                                if (version(name, digest) == last) same++
                                else candidates.add(FolderDocument(id, relative, name, size, digest, last != null))
                            } catch (e: CancellationException) { throw e }
                            catch (e: SecurityException) { throw e }
                            catch (_: IOException) { skipped.add(relative) }
                        }
                    }
                }
            } catch (e: CancellationException) { throw e }
            catch (e: SecurityException) { throw IOException("目录权限不足，请重新授权。", e) }
            catch (e: IOException) { if (path.isEmpty()) throw e else skipped.add(path) }
        }
        FolderScan(candidates.sortedWith(compareBy({ it.path }, { it.id })), same, skipped)
    }

    private suspend fun fingerprint(uri: Uri, copy: OutputStream? = null): Pair<String, Long> {
        val digest = MessageDigest.getInstance("SHA-256")
        var size = 0L
        (resolver.openInputStream(uri) ?: throw IOException("文件已移除或无法打开。")).use { input ->
            val buffer = ByteArray(64 * 1024)
            while (true) {
                currentCoroutineContext().ensureActive()
                val n = input.read(buffer)
                if (n == -1) break
                size += n
                digest.update(buffer, 0, n)
                copy?.write(buffer, 0, n)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) } to size
    }

    suspend fun accept(tree: Uri, file: FolderDocument, ep: EngineEndpoint, gateway: EngineGateway): Dest =
        withContext(Dispatchers.IO) {
            changes.withLock {
                requireAccess(tree)
                val uri = Docs.buildDocumentUriUsingTree(tree, file.id)
                val changed = "文件已变化，请重新扫描并核对。"
                val currentName = resolver.query(uri, arrayOf(Doc.COLUMN_DISPLAY_NAME), null, null, null)?.use {
                    if (it.moveToFirst()) it.getString(0) else null
                }
                check(currentName == file.name) { changed }
                val dest = if (file.name.endsWith(".mp3", true) || file.name.endsWith(".m4b", true)) {
                    val preview = previewAudio(resolver, ep, uri)
                    val token = preview.getString("token")
                    if (preview.getJSONObject("book").getString("id") != file.digest) {
                        gateway.httpDelete(ep.port, "/api/audiobooks/preview/${Uri.encode(token)}")
                        error(changed)
                    }
                    Dest.Audio(confirmAudioImport(gateway, ep, token).id)
                } else {
                    val snapshot = File.createTempFile("folder-import-", ".tmp", context.cacheDir)
                    try {
                        val (sha, _) = snapshot.outputStream().use { fingerprint(uri, it) }
                        check(sha == file.digest) { changed }
                        importNamedDocument(context, ep, Uri.fromFile(snapshot), file.name)
                    } finally { snapshot.delete() }
                }
                check(state.edit().putString(prefix(tree) + file.id, version(file.name, file.digest)).commit()) {
                    "作品已入库，扫描记录未能保存，可重新核对。"
                }
                dest
            }
        }
    private companion object {
        val changes = Mutex()
        val extensions = setOf("txt", "epub", "cbz", "mp3", "m4b")
    }
}
