package com.webnovel.mobile

import android.content.Context
import android.database.Cursor
import android.database.MatrixCursor
import android.net.Uri
import android.os.CancellationSignal
import android.os.Handler
import android.os.HandlerThread
import android.os.ParcelFileDescriptor
import android.provider.DocumentsContract
import android.provider.DocumentsContract.Document
import android.provider.DocumentsContract.Root
import android.provider.DocumentsProvider
import android.system.Os
import android.system.OsConstants
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import java.security.MessageDigest
import java.util.UUID
import java.util.zip.ZipFile

/** Published inodes are immutable. Only this app can replace their directory entry. */
internal class ManagedEpubs(private val ctx: Context) {
    val authority = ctx.packageName + ".epubs"
    private val root = File(ctx.filesDir, "managed-epubs")
    init {
        synchronized(lock) {
            if (initialized.add(root.absolutePath)) root.listFiles().orEmpty().forEach { dir ->
                if (dir.name.startsWith("copy-") && dir.name.removePrefix("copy-").matches(idPattern)) dir.deleteRecursively()
                else if (dir.name.matches(idPattern)) dir.listFiles().orEmpty().filter { it.name.endsWith(".tmp") }.forEach(File::delete)
            }
        }
    }

    private fun folder(id: String): File {
        if (!id.matches(idPattern)) throw FileNotFoundException("无效文档")
        return File(root, id)
    }
    fun owns(uri: Uri): Boolean = uri.authority == authority && DocumentsContract.isDocumentUri(ctx, uri) &&
        DocumentsContract.getDocumentId(uri).matches(idPattern)
    fun tree(uri: Uri): Boolean = uri.authority == authority && DocumentsContract.isTreeUri(uri) &&
        DocumentsContract.getTreeDocumentId(uri) == ROOT
    fun uri(id: String): Uri = DocumentsContract.buildDocumentUri(authority, id)
    private fun content(id: String): File = if (id.startsWith(PREVIOUS))
        File(folder(id.removePrefix(PREVIOUS)), "previous.epub") else File(folder(id), "current.epub")
    fun data(id: String): File {
        if (!id.startsWith(PREVIOUS) && File(folder(id),"removed").exists()) throw FileNotFoundException("文档已移除")
        return content(id).takeIf(File::isFile) ?: throw FileNotFoundException("文件尚未就绪")
    }
    fun label(id: String): String {
        val dir = folder(id.removePrefix(PREVIOUS))
        if (id.startsWith(PREVIOUS) && !content(id).isFile || !id.startsWith(PREVIOUS) && File(dir,"removed").exists())
            throw FileNotFoundException("文档已移除")
        val name = File(dir, "name").readText()
        return if (id.startsWith(PREVIOUS)) name.substringBeforeLast('.') + "-更新前.epub" else name
    }
    fun ids(): List<String> = root.listFiles().orEmpty().filter { it.name.matches(idPattern) && File(it, "name").isFile }
        .sortedBy { it.name }.flatMap { dir -> buildList {
            if (!File(dir,"removed").exists()) add(dir.name)
            if (File(dir, "previous.epub").isFile) add(PREVIOUS + dir.name)
        } }
    private fun ensureRoot() {
        if (!root.isDirectory && !root.mkdirs()) throw IOException("无法创建文档库。")
    }

    private fun writeName(dir: File, requested: String) {
        val stem = Export.safeFileName(requested.substringBeforeLast('.', requested), "电子书")
        val names = ids().map(::label).toSet()
        var name = "$stem.epub"
        var n = 1
        while (name in names) name = "$stem (${n++}).epub"
        File(dir, "name").also { file -> file.writeText(name); sync(file) }
    }

    fun create(requested: String): String = synchronized(lock) {
        ensureRoot()
        val id = UUID.randomUUID().toString()
        val dir = folder(id)
        check(dir.mkdir())
        try {
            writeName(dir, requested)
            syncDir(dir)
            syncDir(root)
            id
        } catch (e: Exception) { dir.deleteRecursively(); throw e }
    }

    fun open(id: String, mode: String): ParcelFileDescriptor = synchronized(lock) {
        if (mode == "r") return@synchronized ParcelFileDescriptor.open(data(id), ParcelFileDescriptor.MODE_READ_ONLY)
        if (id.startsWith(PREVIOUS) || !File(folder(id),"name").isFile || File(folder(id),"removed").exists() ||
            content(id).exists() || id in writing)
            throw FileNotFoundException("已发布的 EPUB 仅供读取，请从作品详情更新。")
        val stage = File.createTempFile("initial-", ".tmp", folder(id))
        writing.add(id)
        try {
            ParcelFileDescriptor.open(stage, ParcelFileDescriptor.MODE_WRITE_ONLY, closeHandler) { error ->
                try {
                    if (error == null) {
                        // Never publish an inode that another process has held open for writing.
                        val sealed = stage(folder(id), StagedEpub(stage, sha(stage)))
                        try {
                            synchronized(lock) {
                                check(!content(id).exists())
                                Os.rename(sealed.path, content(id).path)
                                syncDir(folder(id))
                            }
                            notifyFiles()
                        } finally { sealed.delete() }
                    }
                } catch (e: Exception) { android.util.Log.w("ManagedEpub", "初次写入未完成", e) }
                finally { synchronized(lock) { writing.remove(id); stage.delete() } }
            }
        } catch (e: Exception) { writing.remove(id); stage.delete(); throw e }
    }

    fun replace(uri: Uri, expected: String, result: StagedEpub) {
        require(owns(uri))
        val id = DocumentsContract.getDocumentId(uri)
        val dir = folder(id)
        val stage = stage(dir, result)
        try {
            synchronized(lock) {
                val old = content(id)
                if (File(dir,"removed").exists() || !old.isFile || sha(old) != expected) throw EpubConflict("原 EPUB 已被修改，请重新预览。")
                val backup = File(dir,"backup-${UUID.randomUUID()}.tmp")
                try {
                    // A verified private backup is durable before the pathname switches.
                    // Existing read descriptors still refer to the original inode.
                    old.inputStream().use { input -> backup.outputStream().use { out ->
                        input.copyTo(out, 65536)
                        out.fd.sync()
                    } }
                    check(sha(backup) == expected) { "更新前版本的校验失败。" }
                    Os.rename(backup.path, File(dir,"previous.epub").path)
                    syncDir(dir)
                    Os.rename(stage.path, old.path)
                    syncDir(dir)
                } finally { backup.delete() }
            }
            notifyFiles()
        } finally { stage.delete() }
    }

    fun createCopy(name: String, result: StagedEpub): Uri {
        val id = UUID.randomUUID().toString()
        val pending = File(root,"copy-$id")
        synchronized(lock) { ensureRoot(); check(pending.mkdir()) }
        try {
            val staged = stage(pending, result)
            Os.rename(staged.path, File(pending,"current.epub").path)
            synchronized(lock) {
                writeName(pending, name)
                syncDir(pending)
                Os.rename(pending.path, folder(id).path)
                syncDir(root)
            }
            notifyFiles()
            return uri(id)
        } finally { pending.deleteRecursively() }
    }

    private fun stage(dir: File, result: StagedEpub): File {
        val file = File.createTempFile("replacement-", ".tmp", dir)
        try {
            result.file.inputStream().use { src -> file.outputStream().use { dst -> src.copyTo(dst, 65536); dst.fd.sync() } }
            check(sha(file) == result.sha) { "暂存成品的校验失败。" }
            verifyEpub(file)
            return file
        } catch (e: Exception) { file.delete(); throw e }
    }

    fun delete(id: String) = synchronized(lock) {
        if (id == ROOT || id.removePrefix(PREVIOUS) in writing) throw FileNotFoundException("该文档正在使用。")
        val dir = folder(id.removePrefix(PREVIOUS))
        if (id.startsWith(PREVIOUS)) {
            check(content(id).delete()) { "删除失败。" }
            if (File(dir,"removed").exists()) dir.deleteRecursively()
        } else if (File(dir,"previous.epub").isFile) {
            // The previous version is a separate SAF document with its own grants.
            File(dir,"removed").createNewFile()
            syncDir(dir)
            content(id).delete()
        } else {
            check(dir.deleteRecursively()) { "删除失败。" }
        }
        notifyFiles()
    }

    fun notifyFiles() {
        ctx.contentResolver.notifyChange(DocumentsContract.buildChildDocumentsUri(authority, ROOT), null)
    }

    companion object {
        const val ROOT = "library"
        const val PREVIOUS = "previous:"
        private val lock = Any()
        private val writing = mutableSetOf<String>()
        private val initialized = mutableSetOf<String>()
        private val idPattern = Regex("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")
        private val closeHandler by lazy { Handler(HandlerThread("epub-publish").also { it.start() }.looper) }
        private fun sha(file: File): String {
            val digest = MessageDigest.getInstance("SHA-256")
            file.inputStream().use { input ->
                val buffer = ByteArray(65536)
                while (true) { val n = input.read(buffer); if (n < 0) break; digest.update(buffer,0,n) }
            }
            return digest.digest().joinToString("") { "%02x".format(it) }
        }
        private fun sync(file: File) = java.io.RandomAccessFile(file,"rw").use { it.fd.sync() }
        private fun syncDir(dir: File) {
            val fd = Os.open(dir.path, OsConstants.O_RDONLY, 0)
            try { Os.fsync(fd) } finally { Os.close(fd) }
        }
        fun verifyEpub(file: File) {
            ZipFile(file).use { zip ->
                val entry = zip.getEntry("mimetype")
                require(entry?.size == EPUB_MIME.length.toLong() && zip.getInputStream(entry).use { input ->
                    EPUB_MIME.all { input.read() == it.code } && input.read() == -1
                } && zip.getEntry("META-INF/container.xml") != null) { "成品未通过 EPUB 结构检查。" }
            }
        }
    }
}

class ManagedEpubProvider : DocumentsProvider() {
    private val books get() = checkNotNull(context).let {
        if (LegacyShelfLock.pending(it)) throw java.io.FileNotFoundException("请先验证机主身份")
        ManagedEpubs(it)
    }
    override fun onCreate() = true
    private fun cursor(projection: Array<out String>?, defaults: Array<String>) =
        MatrixCursor(projection?.map(String::toString)?.toTypedArray() ?: defaults)
    private fun MatrixCursor.row(values: Map<String, Any?>) = addRow(columnNames.map(values::get))
    override fun queryRoots(projection: Array<out String>?): Cursor = cursor(projection,
        arrayOf(Root.COLUMN_ROOT_ID,Root.COLUMN_DOCUMENT_ID,Root.COLUMN_TITLE,Root.COLUMN_FLAGS,Root.COLUMN_MIME_TYPES,Root.COLUMN_ICON)).apply {
        row(mapOf(Root.COLUMN_ROOT_ID to ManagedEpubs.ROOT, Root.COLUMN_DOCUMENT_ID to ManagedEpubs.ROOT,
            Root.COLUMN_TITLE to "本应用 EPUB", Root.COLUMN_FLAGS to (Root.FLAG_SUPPORTS_CREATE or Root.FLAG_LOCAL_ONLY or Root.FLAG_SUPPORTS_IS_CHILD),
            Root.COLUMN_MIME_TYPES to EPUB_MIME, Root.COLUMN_ICON to android.R.drawable.ic_menu_save))
    }
    private fun documents(projection: Array<out String>?) = cursor(projection, arrayOf(Document.COLUMN_DOCUMENT_ID,
        Document.COLUMN_DISPLAY_NAME,Document.COLUMN_MIME_TYPE,Document.COLUMN_FLAGS,Document.COLUMN_SIZE,Document.COLUMN_LAST_MODIFIED))
    private fun add(c: MatrixCursor, id: String) {
        if (id == ManagedEpubs.ROOT) {
            c.row(mapOf(Document.COLUMN_DOCUMENT_ID to id, Document.COLUMN_DISPLAY_NAME to "本应用 EPUB",
                Document.COLUMN_MIME_TYPE to Document.MIME_TYPE_DIR,Document.COLUMN_FLAGS to Document.FLAG_DIR_SUPPORTS_CREATE))
        } else {
            val file = try { books.data(id) } catch (_: FileNotFoundException) { null }
            c.row(mapOf(Document.COLUMN_DOCUMENT_ID to id,Document.COLUMN_DISPLAY_NAME to books.label(id),
                Document.COLUMN_MIME_TYPE to EPUB_MIME,Document.COLUMN_SIZE to file?.length(),
                Document.COLUMN_LAST_MODIFIED to file?.lastModified(),Document.COLUMN_FLAGS to
                    (Document.FLAG_SUPPORTS_DELETE or if (file == null && !id.startsWith(ManagedEpubs.PREVIOUS)) Document.FLAG_SUPPORTS_WRITE else 0)))
        }
    }
    override fun queryDocument(documentId: String, projection: Array<out String>?): Cursor =
        documents(projection).also { add(it,documentId) }
    override fun queryChildDocuments(parentDocumentId: String, projection: Array<out String>?, sortOrder: String?): Cursor =
        documents(projection).also { c ->
            require(parentDocumentId == ManagedEpubs.ROOT)
            books.ids().forEach { add(c,it) }
            c.setNotificationUri(context!!.contentResolver,DocumentsContract.buildChildDocumentsUri(books.authority,parentDocumentId))
        }
    override fun isChildDocument(parentDocumentId: String, documentId: String) =
        parentDocumentId == ManagedEpubs.ROOT && documentId in books.ids()
    override fun createDocument(parentDocumentId: String, mimeType: String, displayName: String): String {
        require(parentDocumentId == ManagedEpubs.ROOT && mimeType == EPUB_MIME) { "此目录用于保存 EPUB。" }
        return books.create(displayName).also { books.notifyFiles() }
    }
    override fun openDocument(documentId: String, mode: String, signal: CancellationSignal?): ParcelFileDescriptor = books.open(documentId, mode)
    override fun deleteDocument(documentId: String) { books.delete(documentId) }
}
