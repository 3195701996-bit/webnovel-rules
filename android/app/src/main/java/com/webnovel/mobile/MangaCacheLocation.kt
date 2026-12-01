package com.webnovel.mobile

import android.app.Application
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.storage.StorageManager
import android.provider.DocumentsContract
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.UUID

class ReaderStorageApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        MangaCacheLocation.context = this
    }
}

internal fun mangaMediaRoots(runtime: File) =
    listOf(File(runtime, "manga/downloads"), MangaCacheLocation.rootFor(runtime))

internal data class MangaCacheTarget(val tree: String, val folder: String) {
    val internal get() = tree.isEmpty()
    val label get() = if (internal) "应用内原目录" else
        DocumentsContract.getTreeDocumentId(Uri.parse(tree)) + "/" + folder

    companion object { val Default = MangaCacheTarget("", "") }
}

internal object MangaCacheLocation {
    internal var context: Context? = null
    private const val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION
    private fun prefs(c: Context) = c.getSharedPreferences("manga_cache_location", Context.MODE_PRIVATE)
    private fun read(c: Context, key: String) = MangaCacheTarget(
        prefs(c).getString(key, "").orEmpty(), prefs(c).getString(key + "_folder", "").orEmpty())
    private fun android.content.SharedPreferences.Editor.target(key: String, t: MangaCacheTarget) =
        putString(key, t.tree).putString(key + "_folder", t.folder)

    fun active(c: Context) = read(c, "active")
    fun previous(c: Context) = read(c, "previous")
    fun pending(c: Context) = if (prefs(c).contains("pending")) read(c, "pending") else null
    fun message(c: Context) = prefs(c).getString("message", "").orEmpty()
    fun failed(c: Context) = prefs(c).getBoolean("failed", false)

    // Only ExternalStorageProvider identifies a local volume and relative path. A grant to
    // an arbitrary DocumentsProvider does not grant the embedded engine a filesystem path.
    private fun parent(c: Context, tree: Uri): File {
        require(tree.authority == "com.android.externalstorage.documents" && DocumentsContract.isTreeUri(tree)) {
            "请选择本机或存储卡中的文件夹，云端文件夹无法供离线引擎使用"
        }
        require(c.contentResolver.persistedUriPermissions.any { it.uri == tree && it.isReadPermission && it.isWritePermission }) {
            "目录读写授权已失效，请重新选择原文件夹"
        }
        val id = DocumentsContract.getTreeDocumentId(tree)
        val volume = id.substringBefore(':')
        val relative = id.substringAfter(':', "")
        require(relative.split('/').all { it.isNotEmpty() && it != "." && it != ".." && '\\' !in it })
        val manager = c.getSystemService(StorageManager::class.java)
        val storage = manager.storageVolumes.firstOrNull {
            (it.isPrimary && volume.equals("primary", true)) || volume.equals(it.uuid, true)
        } ?: throw IOException("存储卷未挂载")
        val root = if (Build.VERSION.SDK_INT >= 30) storage.directory else
            c.getExternalFilesDirs(null).filterNotNull().firstOrNull { manager.getStorageVolume(it) == storage }
                ?.let { dir -> File(dir.path.removeSuffix("/Android/data/" + c.packageName + "/files")) }
        require(root != null) { "存储卷未挂载" }
        val dir = File(root.canonicalFile, relative)
        require(dir == dir.canonicalFile && dir.isDirectory) { "目录不可用或包含链接" }
        return dir
    }

    private fun doc(tree: Uri, id: String) = DocumentsContract.buildDocumentUriUsingTree(tree, id)

    fun choose(c: Context, tree: Uri, fresh: Boolean = false): MangaCacheTarget {
        require(tree.authority == "com.android.externalstorage.documents") { "请选择本机或存储卡的文件夹" }
        val resolver = c.contentResolver
        val hadGrant = resolver.persistedUriPermissions.any { it.uri == tree }
        resolver.takePersistableUriPermission(tree, flags)
        try {
            val current = active(c)
            if (!fresh && current.tree == tree.toString() && runCatching { resolve(c, current) }.isSuccess) return current
            val base = parent(c, tree)
            // A cache clear must never be able to remove another managed destination.
            require(generateSequence(base) { it.parentFile }.none { it.name.startsWith("WebNovelCache-") }) {
                "请选择应用缓存子目录以外的位置"
            }
            val id = DocumentsContract.getTreeDocumentId(tree)
            val name = "WebNovelCache-" + UUID.randomUUID()
            val dir = File(base, name)
            check(!dir.exists())
            // mkdir is exclusive. Never adopt a directory from the chosen tree by name.
            check(dir.mkdir()) { "引擎不能直接写入此处，请在 Documents 中新建并选择文件夹" }
            val marker = File(dir, "owner.txt")
            try {
                check(marker.createNewFile())
                marker.writeText(name)
                val markUri = doc(tree, "$id/$name/owner.txt")
                check(resolver.openInputStream(markUri)?.bufferedReader()?.use { it.readText() } == name) {
                    "系统授权与引擎读写位置不一致"
                }
                resolver.openOutputStream(markUri, "wt")?.use { it.write(name.toByteArray()) }
                    ?: throw IOException("系统文件授权不可写")
                check(marker.readText() == name)
                check(File(dir, ".nomedia").createNewFile())
                val pages = File(dir, "pages")
                check(pages.mkdir())
                val probe = File(pages, "probe.tmp")
                check(probe.createNewFile())
                probe.writeText(name)
                val published = File(pages, "probe.json")
                check(probe.renameTo(published) && published.readText() == name && published.delete()) {
                    "此目录不支持引擎读写和重命名"
                }
                // The engine stores JPEG pages and JSON side by side. A successful text
                // probe alone does not prove the volume supports media writes here.
                val page = File(pages, "probe.jpg")
                check(page.createNewFile()) { "此目录不能保存漫画页图" }
                page.writeBytes(byteArrayOf(-1, -40, -1, -39))
                check(page.readBytes().size == 4 && page.delete())
                return MangaCacheTarget(tree.toString(), name)
            } catch (e: Exception) {
                // Only remove files we just created. An unrelated document may have appeared.
                File(dir, "pages").delete()
                File(dir, ".nomedia").delete()
                marker.delete()
                dir.delete()
                throw e
            }
        } catch (e: Exception) {
            if (!hadGrant) runCatching { resolver.releasePersistableUriPermission(tree, flags) }
            throw e
        }
    }

    private fun resolve(c: Context, target: MangaCacheTarget): File {
        if (target.internal) return File(c.filesDir, "runtime/manga/_cache")
        require(Regex("WebNovelCache-[0-9a-f-]{36}").matches(target.folder))
        val tree = Uri.parse(target.tree)
        val dir = File(parent(c, tree), target.folder)
        require(dir == dir.canonicalFile)
        val marker = File(dir, "owner.txt")
        val id = DocumentsContract.getTreeDocumentId(tree)
        require(marker.length() in 1..128 && marker.readText() == target.folder &&
            c.contentResolver.openInputStream(doc(tree, "$id/${target.folder}/owner.txt"))
                ?.bufferedReader()?.use { it.readLine() } == target.folder) { "缓存目录标记已变化" }
        val pages = File(dir, "pages")
        check(pages == pages.canonicalFile && pages.isDirectory && pages.canRead() && pages.canWrite()) {
            "缓存目录不可读写"
        }
        return pages
    }

    @Volatile private var live: File? = null
    private val publication = Any()
    private var engineStarted = false
    fun rootFor(runtime: File): File {
        val c = context
        if (c == null || runtime != File(c.filesDir, "runtime")) return File(runtime, "manga/_cache")
        return live ?: synchronized(publication) {
            live ?: usable(c).second.also { live = it }
        }
    }

    private fun usable(c: Context): Pair<MangaCacheTarget, File> {
        val wanted = active(c)
        try { return wanted to resolve(c, wanted) } catch (e: Exception) {
            val last = previous(c)
            val alternative = runCatching { last to resolve(c, last) }.getOrElse {
                MangaCacheTarget.Default to resolve(c, MangaCacheTarget.Default)
            }
            prefs(c).edit().putString("message", "当前目录不可用，已退回" + alternative.first.label +
                "。重新授权后冷启动可重试。").commit()
            return alternative
        }
    }

    @Synchronized fun queue(c: Context, target: MangaCacheTarget, copy: Boolean) {
        resolve(c, target)
        check(prefs(c).edit().target("pending", target).putBoolean("copy", copy)
            .remove("collision").putBoolean("failed", false).putString("message", "下次启动引擎时切换").commit())
    }
    @Synchronized fun cancel(c: Context) {
        check(prefs(c).edit().remove("pending").remove("pending_folder").remove("failed")
            .putString("message", "已取消切换").commit())
    }
    @Synchronized fun retry(c: Context) {
        val target = pending(c) ?: return
        // A killed write or a different existing file belongs to the previous attempt.
        // Retry in a fresh managed child; leave every byte in that generation intact.
        val next = if (prefs(c).getBoolean("collision", false) && !target.internal)
            choose(c, Uri.parse(target.tree), fresh = true) else target
        check(prefs(c).edit().target("pending", next).remove("collision").putBoolean("failed", false)
            .putString("message", "下次启动引擎时重试").commit())
    }

    /** No engine writers exist at first boot. Service reconnects keep the same root for this process. */
    @Synchronized fun beforeEngineStart(c: Context): File {
        if (engineStarted) return checkNotNull(live)
        val (source, old) = usable(c)
        var current = old
        val target = pending(c)
        if (target != null && !failed(c)) {
            try {
                val dest = resolve(c, target)
                val copy = prefs(c).getBoolean("copy", true)
                if (copy) {
                    check(source == active(c)) { "原目录暂不可读，无法复制；可取消或重新授权" }
                    if (old != dest) {
                        if (old.exists()) copyMangaCache(old, dest)
                        else check(source.internal) { "迁移期间原目录已离线" }
                    }
                    resolve(c, source)
                }
                resolve(c, target)
                check(prefs(c).edit().apply { if (source != target) target("previous", source) }.target("active", target)
                    .remove("pending").remove("pending_folder").remove("failed")
                    .putString("message", if (copy) "已校验并切换；原缓存保留供退回" else "已切换，原缓存保留").commit())
                current = dest
            } catch (e: Exception) {
                prefs(c).edit().putBoolean("failed", true).putBoolean("collision", e is CacheCollision).putString("message",
                    "切换失败，沿用原目录。" + (e.message ?: "读写失败")).commit()
            }
        }
        synchronized(publication) { live = current }
        engineStarted = true
        return current
    }
}

private class CacheCollision(name: String) : IOException("目标已有不同内容 " + name + "，重试将在新子目录复制")

/** The source stays intact throughout. Identical completed files are reusable on retry. */
internal fun copyMangaCache(source: File, dest: File) {
    fun digest(file: File): ByteArray {
        val hash = MessageDigest.getInstance("SHA-256")
        file.inputStream().buffered().use { stream ->
            val buf = ByteArray(65536)
            while (true) {
                val n = stream.read(buf)
                if (n < 0) break
                hash.update(buf, 0, n)
            }
        }
        return hash.digest()
    }
    fun copy(from: File, to: File) {
        check(from == from.canonicalFile && to == to.canonicalFile) { "缓存目录含链接，停止复制" }
        if (from.isDirectory) {
            if (to.exists() && !to.isDirectory) throw CacheCollision(to.name)
            check(to.isDirectory || to.mkdirs()) { "不能创建目录 ${to.name}" }
            val children = from.listFiles() ?: throw IOException("不能读取目录 ${from.name}")
            children.forEach { copy(it, File(to, it.name)) }
            return
        }
        check(from.isFile) { "缓存条目无法读取" }
        val expected = digest(from)
        val created = try {
            to.createNewFile()
        } catch (e: IOException) {
            // Scoped storage can hide a foreign image from stat and deny its open.
            if ((e.cause as? android.system.ErrnoException)?.errno == android.system.OsConstants.EACCES)
                throw CacheCollision(to.name)
            throw e
        }
        if (created) {
            try {
                from.inputStream().use { input -> to.outputStream().use { out -> input.copyTo(out); out.fd.sync() } }
                check(expected.contentEquals(digest(to))) { "写后校验失败" }
            } catch (e: Exception) {
                to.delete()
                throw e
            }
        } else {
            if (!to.isFile || !runCatching { expected.contentEquals(digest(to)) }.getOrDefault(false))
                throw CacheCollision(to.name)
        }
    }
    val from = source.canonicalFile
    val to = dest.canonicalFile
    require(!to.startsWith(from) && !from.startsWith(to)) { "迁移的两个位置不能相互包含" }
    copy(from, to)
}
