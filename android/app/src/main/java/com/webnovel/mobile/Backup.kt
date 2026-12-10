package com.webnovel.mobile

import android.content.Context
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build
import android.util.Base64
import android.util.JsonReader
import android.util.JsonToken
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.util.zip.CRC32
import java.util.zip.ZipEntry
import java.util.zip.ZipInputStream
import java.util.zip.ZipOutputStream

/** 备份内容摘要（用于界面如实汇报，而不是只说"成功"） */
data class BackupReport(
    val files: Int,
    val bytes: Long,
    val createdAt: String,
    val appVersion: String,
    /** 需要提示用户的情况（例如书源目录为空），没有则为 null */
    val warning: String? = null,
)

/** 恢复结果 */
data class RestoreReport(
    val restored: Int,
    val skipped: Int,
    val createdAt: String,
)

data class BackupPreview(val createdAt: String, val entries: List<String>, val bytes: Long, val skipped: Int,
                       val samples: List<String> = emptyList())

/**
 * 备份与恢复：只处理**用户数据与配置**，不打包书籍正文与漫画章节图片。
 *
 * 备什么：
 *   sources 目录下的 .json          书源配置与启用状态
 *   book_progress.json      小说阅读位置
 *   manga/_library.json     漫画书库条目
 *   manga/_history.json     漫画阅读位置
 *   manga/_favorites.json   漫画收藏与更新基准
 *   manga/_personal_metadata/<sha256>.json  漫画个人资料及可选封面
 * 打包时同时写 manifest.json：格式版本、创建时间、文件大小与 SHA-256。
 *
 * 安全约束（恢复时必须守）：
 *   - 只接受白名单内的相对路径，拒绝绝对路径与 ".."（zip-slip）；
 *   - 逐文件校验 SHA-256，清单与内容不一致就整体失败，不做"部分恢复"；
 *   - 完整校验后才写入；提交前在私有磁盘保存新数据、不可变 journal 与旧文件快照，
 *     异常时回滚，进程被杀后由引擎启动前扫描恢复，避免一半新一半旧。
 *
 * 范围说明：书籍正文与漫画章节图片体积大且可重新下载，因此不在此备份范围内；
 * 界面对此必须明说，不能让用户以为"备份=整库离线可读"。
 */
object Backup {
    private val archiveLock = Any()
    private data class Checked(
        val files: List<Pair<File, ByteArray>>, val preview: BackupPreview,
        val raw: Map<String, ByteArray>, val manifestHash: String,
    )


    private data class StagedFile(
        val relativePath: String,
        val file: File,
        val size: Long,
        val sha256: String,
    )

    internal interface RestoreFileOps {
        fun exists(file: File): Boolean
        fun rename(from: File, to: File): Boolean
        fun delete(file: File): Boolean
        fun write(file: File, bytes: ByteArray)
        fun copy(from: File, to: File)
    }

    /** Roll back any restore transaction left by process death before the engine starts. */
    fun recoverInterruptedRestores(dataDir: File): List<String> {
        val issues = mutableListOf<String>()
        val transactions = dataDir.listFiles()
            ?.filter { it.isDirectory && it.name.startsWith(".restore-") }
            .orEmpty()
        for (transaction in transactions) {
            val journalFile = File(transaction, "journal.json")
            if (!journalFile.isFile) {
                // No journal means commit never began; live user data was untouched.
                transaction.deleteRecursively()
                continue
            }
            try {
                val committedMarker = File(transaction, "committed")
                if (committedMarker.isFile &&
                    committedMarker.readText(Charsets.UTF_8) == RESTORE_COMMITTED_MARKER) {
                    // The new data is authoritative. Cleanup may have been interrupted; never
                    // roll back a transaction whose durable commit marker was published.
                    transaction.deleteRecursively()
                    continue
                }
                val journal = JSONObject(journalFile.readText(Charsets.UTF_8))
                val entries = journal.optJSONArray("entries") ?: JSONArray()
                val failures = mutableListOf<String>()
                for (index in entries.length() - 1 downTo 0) {
                    val row = entries.optJSONObject(index) ?: continue
                    if (!File(transaction, "$index.started").isFile) continue
                    val relative = row.optString("path")
                    if (!isAllowedPath(relative) && relative != WidgetDiskReading.FILENAME) {
                        failures += "$relative: invalid journal path"
                        continue
                    }
                    val oldFile = File(transaction, "$index.old")
                    try {
                        val target = restoreTarget(dataDir, relative)
                        if (row.optBoolean("existed")) {
                            if (!oldFile.isFile) {
                                val expected = row.optString("old_sha256")
                                if (target.isFile && expected.isNotEmpty() &&
                                    sha256File(target) == expected) {
                                    continue // marker persisted, original rename not yet reached
                                }
                                throw IOException("原文件快照缺失且目标不匹配原始 SHA-256")
                            }
                            val expected = row.optString("old_sha256")
                            if (expected.isNotEmpty() && sha256File(oldFile) != expected) {
                                throw IOException("原文件快照 SHA-256 不匹配；保留现场供人工恢复")
                            }
                            val replacement = File(target.parentFile,
                                ".${target.name}.recovery-${java.util.UUID.randomUUID()}")
                            oldFile.inputStream().buffered().use { input ->
                                replacement.outputStream().buffered().use { output -> input.copyTo(output) }
                            }
                            if (target.exists() && !target.delete()) {
                                replacement.delete()
                                throw IOException("无法移除恢复中的文件")
                            }
                            if (!replacement.renameTo(target)) {
                                replacement.delete()
                                throw IOException("无法还原原文件")
                            }
                        } else if (target.exists() && !target.delete()) {
                            throw IOException("无法删除恢复时新建的文件")
                        }
                    } catch (t: Throwable) {
                        failures += "$relative: ${t.message ?: t.javaClass.simpleName}"
                    }
                }
                if (failures.isEmpty()) transaction.deleteRecursively()
                else issues += "${transaction.name}: ${failures.joinToString()}"
            } catch (t: Throwable) {
                issues += "${transaction.name}: journal recovery failed (${t.message ?: t.javaClass.simpleName})"
            }
        }
        return issues
    }

    private object SystemRestoreFileOps : RestoreFileOps {
        override fun exists(file: File) = file.exists()
        override fun rename(from: File, to: File) = from.renameTo(to)
        override fun delete(file: File) = !file.exists() || file.delete()
        override fun write(file: File, bytes: ByteArray) {
            file.outputStream().buffered().use { it.write(bytes) }
        }
        override fun copy(from: File, to: File) {
            from.inputStream().buffered().use { input ->
                to.outputStream().buffered().use { output -> input.copyTo(output) }
            }
        }
    }

    /** Commit a fully validated restore plan, retaining disk snapshots for rollback. */
    internal fun commitRestorePlan(
        plan: List<Pair<File, ByteArray>>,
        transactionDir: File,
        ops: RestoreFileOps = SystemRestoreFileOps,
        progress: (String, Int, Int?) -> Unit = { _, _, _ -> },
    ) {
        if (!transactionDir.mkdirs()) throw IOException("无法创建恢复事务暂存目录")
        val staged = mutableListOf<Triple<File, File, File?>>()
        try {
            progress("正在准备恢复文件", 0, plan.size)
            plan.forEachIndexed { index, (target, bytes) ->
                val stagedNew = File(transactionDir, "$index.new")
                ops.write(stagedNew, bytes)
                val oldSnapshot = if (ops.exists(target)) {
                    File(transactionDir, "$index.old")
                } else null
                staged += Triple(target, stagedNew, oldSnapshot)
            }

            val journal = JSONObject().put("version", 1).put("entries", JSONArray().apply {
                staged.forEach { (target, _, oldSnapshot) ->
                    put(JSONObject().put("path", target.relativeTo(transactionDir.parentFile!!)
                        .invariantSeparatorsPath)
                        .put("existed", oldSnapshot != null)
                        .put("old_sha256", if (oldSnapshot != null) sha256File(target) else ""))
                }
            })
            val journalFile = File(transactionDir, "journal.json")
            java.io.FileOutputStream(journalFile).use {
                it.write(journal.toString().toByteArray(Charsets.UTF_8))
                it.fd.sync()
            }
            var attempted = 0
            try {
                progress("正在写入恢复文件", 0, staged.size)
                staged.forEachIndexed { index, (target, stagedNew, oldSnapshot) ->
                    target.parentFile?.let { parent ->
                        if (!parent.isDirectory && !parent.mkdirs()) {
                            throw IOException("无法创建恢复目录：${parent.name}")
                        }
                    }
                    val marker = File(transactionDir, "$index.started")
                    java.io.FileOutputStream(marker).use { it.fd.sync() }
                    attempted = index + 1
                    if (oldSnapshot != null && ops.exists(target) &&
                        !ops.rename(target, oldSnapshot)) {
                        throw IOException("无法保留原文件快照：${target.name}")
                    }
                    val replacement = File(target.parentFile,
                        ".${target.name}.restore-${java.util.UUID.randomUUID()}")
                    ops.copy(stagedNew, replacement)
                    if (!ops.rename(replacement, target)) {
                        ops.delete(replacement)
                        throw IOException("无法提交恢复文件：${target.name}")
                    }
                    progress("正在写入恢复文件", index + 1, staged.size)
                }
                progress("正在确认恢复事务", staged.size, staged.size)
                val markerTemp = File(transactionDir, "committed.tmp")
                java.io.FileOutputStream(markerTemp).use {
                    it.write(RESTORE_COMMITTED_MARKER.toByteArray(Charsets.UTF_8))
                    it.fd.sync()
                }
                if (!markerTemp.renameTo(File(transactionDir, "committed"))) {
                    throw IOException("无法持久化恢复事务提交标记")
                }
            } catch (commitFailure: Throwable) {
                progress("正在回滚恢复事务", 0, null)
                val rollbackFailures = mutableListOf<String>()
                staged.take(attempted).asReversed().forEach { (target, _, oldSnapshot) ->
                    try {
                        if (oldSnapshot == null) {
                            if (!ops.delete(target)) throw IOException("无法删除新建文件")
                        } else {
                            if (!ops.delete(target)) throw IOException("无法移除部分恢复文件")
                            target.parentFile?.mkdirs()
                            if (!ops.rename(oldSnapshot, target)) {
                                throw IOException("无法还原原文件")
                            }
                        }
                    } catch (rollbackFailure: Throwable) {
                        rollbackFailures += "${target.name}: ${rollbackFailure.message ?: rollbackFailure.javaClass.simpleName}"
                    }
                }
                if (rollbackFailures.isNotEmpty()) {
                    throw IOException(
                        "恢复提交失败，且部分回滚失败；原数据快照保留在 ${transactionDir.name}。" +
                            "失败文件：${rollbackFailures.joinToString()}", commitFailure)
                }
                throw IOException(
                    "恢复失败，已回滚：${commitFailure.message ?: commitFailure.javaClass.simpleName}",
                    commitFailure)
            }
        } catch (t: Throwable) {
            if (!t.message.orEmpty().contains("原数据快照保留")) {
                transactionDir.deleteRecursively()
            }
            throw t
        }
        transactionDir.deleteRecursively()
    }

    private const val TAG = "Backup"
    private const val RESTORE_COMMITTED_MARKER = "RESTORE_COMMITTED_V1"
    const val FORMAT = 1
    const val MANIFEST = "manifest.json"
    // Restore buffers validated payloads and a rollback copy before committing. Bound the
    // decompressed input, not only the ZIP's compressed size, to prevent zip bombs/OOM.
    private const val MAX_CONFIG_ENTRIES = 128 // includes the manifest
    private const val MAX_SUBSCRIPTIONS = 2048
    private const val MAX_PERSONAL_RECORDS = 2048
    private const val MAX_ANNOTATION_EDITIONS = 2048
    private const val MAX_ARCHIVE_ENTRIES = MAX_CONFIG_ENTRIES + MAX_SUBSCRIPTIONS + MAX_PERSONAL_RECORDS + MAX_ANNOTATION_EDITIONS
    private val annotationPath = Regex("novel_annotations/[a-f0-9]{64}[.]json")
    private val personalPath = Regex("$PERSONAL_DIR/[a-f0-9]{64}[.]json")
    private const val MAX_RECORD_BYTES = 6 * 1024 * 1024 // manga_metadata.read_record
    private val subscriptionPath = Regex("manga/_subscriptions/[a-f0-9]{64}[.]json")
    private const val MAX_MANIFEST_BYTES = 2 * 1024 * 1024
    private const val MAX_FILE_BYTES = 16 * 1024 * 1024
    private const val MAX_TOTAL_BYTES = 64 * 1024 * 1024

    /** 白名单：相对数据目录的路径。目录项按前缀匹配 sources/ 下的 .json */
    private const val RELEASE_PREFERENCES = "manga/_release_preferences.json"
    private val FIXED_FILES = listOf(
        RELEASE_PREFERENCES,
        "book_progress.json", "novel_bookmarks.json", "novel_cleaning_exceptions.json", "personal_shelves.json", "saved_searches.json", "source_groups.json", "reading_status.json", "manga/_bookmarks.json", "manga/_library.json", "manga/_history.json", "manga/_favorites.json",
    )

    /** 备份范围（写进清单，也与界面/服务端 /api/backup/scope 同一口径） */
    private val INCLUDES = listOf(
        "sources/*.json（书源配置与启用状态）",
        "book_progress.json（小说阅读进度）",
        "novel_bookmarks.json（小说段落书签）",
        "novel_annotations/（各版本的小说划线和私人批注）",
        "novel_cleaning_exceptions.json（小说章节清洗例外）",
        "reading_status.json（作品阅读状态）",
        "personal_shelves.json（自建书架与稍后读）",
        "saved_searches.json（搜索和分类条件）",
        "source_groups.json（个人来源分组）",
        "manga/_bookmarks.json（漫画原页书签与备注）",
        "manga/_library.json（漫画书库）",
        "manga/_history.json（漫画阅读历史）",
        "manga/_favorites.json（漫画收藏与更新基准）",
        "manga/_subscriptions/（逐章追更记录）",
        "$RELEASE_PREFERENCES（作品语言和首选翻译组）",
        "$PERSONAL_DIR/（漫画个人显示名、简介、版本身份、修订号及可选封面，单张最多 4 MiB）",
    )
    private val EXCLUDES = listOf(
        "小说目录、书名作者修复记录、正文缓存、原始TXT与清洗前原文存档（不在配置备份内；修复记录与存档不可由重新下载等价恢复）",
        "漫画已下载图片（可从源站重新下载，体积最大）",
        "临时缓存与日志（可再生）",
        "回收站内容（已删除的东西）",
    )

    fun dataDir(ctx: Context): File = File(ctx.filesDir, "runtime")

    private fun collectFiles(dir: File): List<File> {
        val out = mutableListOf<File>()
        for (rel in FIXED_FILES) {
            val f = File(dir, rel)
            if (f.isFile) out.add(f)
        }
        val srcDir = File(dir, "sources")
        srcDir.listFiles { f -> f.isFile && f.name.endsWith(".json") }
            ?.sortedBy { it.name }?.forEach { out.add(it) }
        File(dir, "manga/_subscriptions").listFiles { f ->
            f.isFile && subscriptionPath.matches(rel(dir, f))
        }?.sortedBy { it.name }?.let(out::addAll)
        val metadata = File(dir, PERSONAL_DIR)
        if (metadata.canonicalFile == File(dir.canonicalFile, PERSONAL_DIR) && metadata.isDirectory) {
            val records = metadata.listFiles() ?: throw IOException("无法列出漫画个人资料")
            records.filter { personalPath.matches(rel(dir, it)) &&
                it.canonicalFile == File(metadata.canonicalFile, it.name) && it.isFile }
                .sortedBy { it.name }.let(out::addAll)
        }
        return out
    }

    // A hash-shaped name (or its parent directory) may itself be a symlink.
    private fun restoreTarget(dir: File, path: String): File {
        val file = File(dir, path)
        if ((personalPath.matches(path) || annotationPath.matches(path)) && file.canonicalFile != File(dir.canonicalFile, path)) {
            throw IOException("个人记录路径异常：$path")
        }
        return file
    }

    private fun rel(dir: File, f: File): String = f.absolutePath.removePrefix(dir.absolutePath + File.separator)

    private fun sha256File(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().buffered().use { input ->
            val buffer = ByteArray(8192)
            while (true) {
                val count = input.read(buffer)
                if (count < 0) break
                digest.update(buffer, 0, count)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    /** 是否白名单路径（恢复时用于拒绝任何越界条目） */
    fun isAllowedPath(rel: String): Boolean {
        if (rel.isBlank()) return false
        if (rel.startsWith("/") || rel.startsWith("\\")) return false
        if (rel.contains("..")) return false
        if (rel.contains(':')) return false          // 盘符/协议
        val normalized = rel.replace('\\', '/')
        if (normalized in FIXED_FILES || subscriptionPath.matches(rel) || personalPath.matches(rel) || annotationPath.matches(rel)) return true
        return normalized.startsWith("sources/") && normalized.endsWith(".json") &&
            !normalized.removePrefix("sources/").contains('/')
    }

    /** 生成备份到目标 URI（用户通过 SAF 选定）；返回实际写入的摘要 */
    suspend fun create(
        ctx: Context,
        uri: Uri,
        appVersion: String,
        now: () -> String = { java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss", java.util.Locale.US)
            .format(java.util.Date()) },
    ): BackupReport = withContext(Dispatchers.IO) {
        synchronized(archiveLock) { createSnapshot(ctx, uri, appVersion, now) }
    }

    private fun createSnapshot(ctx: Context, uri: Uri, appVersion: String, now: () -> String): BackupReport {
        val dir = dataDir(ctx)
        check(dir.listFiles().orEmpty().none { it.isDirectory && it.name.startsWith(".restore-") }) {
            "检测到未收尾的恢复事务，请先打开应用处理恢复"
        }
        // 先确保内置书源已解压：全新安装、还没启动过引擎时书源目录可能还不存在，
        // 这种情况下备份会"悄悄少一半内容"（实测踩到）
        BundledSources.ensure(ctx, File(dir, "sources"))
        val srcCount = BundledSources.count(File(dir, "sources"))
        val warning = if (srcCount == 0) {
            "书源目录为空：备份里没有书源配置（可能 APK 未内置书源）"
        } else null
        val createdAt = now()
        val snapshotDir = File(ctx.cacheDir, "backup-snapshot-${java.util.UUID.randomUUID()}")
        if (!snapshotDir.mkdirs()) throw IOException("无法创建备份临时快照")
        return try {
        flushOfflineMangaReads(ctx)
        val files = collectFiles(dir).map { rel(dir, it) to it }.toMutableList()
        if (File(dir, "novel_annotations").isDirectory ||
            File(dir, "books").listFiles()?.any { File(it, "_annotations.sqlite3").isFile } == true) {
            annotationModule(ctx).callAttr("write_backup", dir.absolutePath, snapshotDir.absolutePath)
        }
        File(snapshotDir, "novel_annotations").listFiles()?.sortedBy { it.name }?.forEach {
            files.add(rel(snapshotDir, it) to it)
        }
        if (files.isEmpty()) throw IOException("没有可备份的数据")
        val counts = EntryCounts()
        counts.add(MANIFEST)
        files.forEach { counts.add(it.first) }
        // Read each live file exactly once into bounded app-cache staging. Both the manifest
        // digest and ZIP payload then come from the same byte snapshot, without holding the
        // complete user backup in memory while reading/writing it.
        var filesBytes = 0L
        val snapshots = ArrayList<StagedFile>(files.size)
        val copyBuffer = ByteArray(8192)
        files.forEachIndexed { index, (path, source) ->
            val personal = personalPath.matches(path)
            val byteLimit = if (personal) MAX_RECORD_BYTES else MAX_FILE_BYTES
            val staged = File(snapshotDir, "${index}.snapshot")
            val digest = MessageDigest.getInstance("SHA-256")
            var size = 0L
            source.inputStream().buffered().use { input ->
                staged.outputStream().buffered().use { output ->
                    while (true) {
                        val n = input.read(copyBuffer)
                        if (n < 0) break
                        size += n
                        filesBytes += n
                        if (size > byteLimit) throw IOException("备份文件过大：$path")
                        if (filesBytes > MAX_TOTAL_BYTES) {
                            throw IOException("备份数据超过 ${MAX_TOTAL_BYTES / (1024 * 1024)} MiB 上限")
                        }
                        digest.update(copyBuffer, 0, n)
                        output.write(copyBuffer, 0, n)
                    }
                }
            }
            val hash = digest.digest().joinToString("") { "%02x".format(it) }
            if (path == RELEASE_PREFERENCES) validateReleasePreferences(staged.readBytes())
            if (personal) validatePersonalBackup(path, staged.readBytes())
            snapshots += StagedFile(path, staged, size, hash)
        }
        val manifest = JSONObject().apply {
            put("format", FORMAT)
            put("app", "com.webnovel.mobile")
            put("version", appVersion)
            put("created_at", createdAt)
            // 备份**范围**写进清单（路线 P1-2："完整备份范围明确"）：
            // 拿到这份 zip 的人（包括几年后的用户自己）不必猜"里面有没有正文"，
            // 清单里就写着包含什么、明确不含什么。界面展示的同口径文案见
            // BackupScreen（数字取自 GET /api/backup/scope 的磁盘实扫）。
            put("scope", JSONObject().apply {
                put("includes", JSONArray(INCLUDES))
                put("excludes", JSONArray(EXCLUDES))
                put("note", "备份是配置与进度，不是离线全文副本；" +
                    "不含正文、章节图片、原始TXT与清洗前原文存档；需要保留的文本请另行导出。" +
                    "个人封面按 Base64 文本大小计入，所有文件和清单解压后合计最多 ${MAX_TOTAL_BYTES / (1024 * 1024)} MiB。")
            })
            put("entries", JSONArray().apply {
                snapshots.forEach { snapshot ->
                    put(JSONObject().apply {
                        put("path", snapshot.relativePath)
                        put("size", snapshot.size)
                        put("sha256", snapshot.sha256)
                    })
                }
            })
        }
        val manifestBytes = manifest.toString().toByteArray(Charsets.UTF_8)
        if (manifestBytes.size > MAX_MANIFEST_BYTES) throw IOException("备份清单过大")
        if (filesBytes + manifestBytes.size > MAX_TOTAL_BYTES) {
            throw IOException("备份数据超过 ${MAX_TOTAL_BYTES / (1024 * 1024)} MiB 上限")
        }
        var total = 0L
        val out = ctx.contentResolver.openOutputStream(uri, "w")
            ?: throw IOException("无法写入所选位置（系统未返回可写流）")
        ZipOutputStream(out.buffered()).use { zos ->
            fun write(name: String, bytes: ByteArray) {
                if (bytes.size > if (name == MANIFEST) MAX_MANIFEST_BYTES else MAX_FILE_BYTES) {
                    throw IOException("备份文件过大：$name")
                }
                if (total + bytes.size > MAX_TOTAL_BYTES) {
                    throw IOException("备份数据超过 ${MAX_TOTAL_BYTES / (1024 * 1024)} MiB 上限")
                }
                zos.putNextEntry(ZipEntry(name))
                zos.write(bytes)
                zos.closeEntry()
                total += bytes.size
            }
            write(MANIFEST, manifestBytes)
            snapshots.forEach { snapshot ->
                if (total + snapshot.size > MAX_TOTAL_BYTES) {
                    throw IOException("备份数据超过 ${MAX_TOTAL_BYTES / (1024 * 1024)} MiB 上限")
                }
                if (snapshot.file.length() != snapshot.size) {
                    throw IOException("备份临时快照大小异常：${snapshot.relativePath}")
                }
                zos.putNextEntry(ZipEntry(snapshot.relativePath))
                val stagedDigest = MessageDigest.getInstance("SHA-256")
                var copied = 0L
                snapshot.file.inputStream().buffered().use { input ->
                    while (true) {
                        val n = input.read(copyBuffer)
                        if (n < 0) break
                        if (total + n > MAX_TOTAL_BYTES) {
                            throw IOException("备份数据超过 ${MAX_TOTAL_BYTES / (1024 * 1024)} MiB 上限")
                        }
                        zos.write(copyBuffer, 0, n)
                        stagedDigest.update(copyBuffer, 0, n)
                        copied += n
                        total += n
                    }
                }
                zos.closeEntry()
                val actualHash = stagedDigest.digest().joinToString("") { "%02x".format(it) }
                if (actualHash != snapshot.sha256 || copied != snapshot.size) {
                    throw IOException("备份临时快照校验失败：${snapshot.relativePath}")
                }
            }
        }
        val report = BackupReport(files.size, total, createdAt, appVersion, warning)
        Log.i(TAG, "备份完成 文件=${report.files} 字节=${report.bytes} 书源=$srcCount")
        report
        } finally {
            snapshotDir.deleteRecursively()
        }
    }

    /**
     * 从备份恢复。任何一步不满足就整体失败（不部分恢复）；
     * 写入过程异常会回滚已改动的文件。
     */
    suspend fun restore(ctx: Context, uri: Uri, progress: (String, Int, Int?) -> Unit = { _, _, _ -> }) =
        commitArchive(ctx, uri, progress) { context, document -> readArchive(context, document) }

    internal suspend fun restoreReviewed(ctx: Context, uri: Uri, revision: String, progress: (String, Int, Int?) -> Unit) =
        commitArchive(ctx, uri, progress) { context, document ->
            val checked = readArchive(context, document, strict = true)
            reviewModule(context).callAttr("native_review", dataDir(context).path, checked.raw, checked.manifestHash, revision)
            checked
        }

    private suspend fun commitArchive(
        ctx: Context, uri: Uri, progress: (String, Int, Int?) -> Unit, readArchive: (Context, Uri) -> Checked,
    ): RestoreReport = withContext(Dispatchers.IO) {
        synchronized(archiveLock) {
            val checked = synchronized(OfflineMangaReads) {
                val archive = readArchive(ctx, uri)
                flushOfflineMangaReads(ctx)
                archive
            }
            val data = dataDir(ctx)
            val personal = File(data, PERSONAL_DIR)
            // The personal record contains the cover bytes. Keep an identical file's cache identity.
            val changed = checked.files.filterNot { (file, bytes) ->
                file.parentFile == personal && file.isFile && file.length() == bytes.size.toLong() &&
                    sha256File(file) == sha256(bytes)
            }
            val transaction = File(data, ".restore-${java.util.UUID.randomUUID()}")
            synchronized(WidgetDiskReading) {
                val plan = changed.toMutableList()
                // The widget also supplies the offline detail screen's recent cursor.
                // Roll its derived state back with the history if the transaction fails.
                if (changed.any { it.first == File(data, "manga/_history.json") } &&
                    WidgetDiskReading.latest(data)?.manga == true) {
                    plan.add(File(data, WidgetDiskReading.FILENAME) to
                        JSONObject().put("restored", true).toString().toByteArray())
                }
                commitRestorePlan(plan, transaction, progress = progress)
            }
            RestoreReport(changed.size, checked.preview.skipped, checked.preview.createdAt)
        }
    }

    private fun reviewModule(ctx: Context): com.chaquo.python.PyObject {
        annotationModule(ctx)
        return Python.getInstance().getModule("engine.restore_review")
    }

    suspend fun review(ctx: Context, uri: Uri): JSONObject = withContext(Dispatchers.IO) {
        synchronized(archiveLock) {
            val archive = readArchive(ctx, uri, strict = true)
            val review = synchronized(OfflineMangaReads) {
                reviewModule(ctx).callAttr("native_review", dataDir(ctx).path, archive.raw, archive.manifestHash)
            }
            JSONObject(review.toString()).apply {
                put("created", archive.preview.createdAt)
                put("files", archive.files.size)
                put("bytes", archive.preview.bytes)
            }
        }
    }

    suspend fun trial(ctx: Context, uri: Uri, revision: String): JSONArray = withContext(Dispatchers.IO) {
        synchronized(archiveLock) {
            val archive = readArchive(ctx, uri, strict = true)
            val scratch = File(ctx.cacheDir, "trial-" + java.util.UUID.randomUUID())
            check(scratch.mkdir()) { "无法创建隔离书库" }
            try {
                val module = reviewModule(ctx)
                synchronized(OfflineMangaReads) {
                    module.callAttr("native_review", dataDir(ctx).path, archive.raw, archive.manifestHash, revision, scratch.path)
                }
                val plan = archive.raw.map { (name, bytes) ->
                    val target = restoreTarget(scratch, name)
                    val merged = if (annotationPath.matches(name)) {
                        annotationModule(ctx).callAttr("restore_json", scratch.path, target.nameWithoutExtension,
                            bytes.toString(Charsets.UTF_8)).toString().toByteArray(Charsets.UTF_8)
                    } else bytes
                    target to merged
                }
                commitRestorePlan(plan, File(scratch, ".restore-trial"))
                JSONArray(module.callAttr("native_readback", scratch.path).toString())
            } finally {
                scratch.deleteRecursively()
            }
        }
    }

    suspend fun preview(ctx: Context, uri: Uri): BackupPreview = withContext(Dispatchers.IO) {
        synchronized(archiveLock) {
            val checked = readArchive(ctx, uri)
            val samples = mutableListOf<String>()
            for ((file, bytes) in checked.files) {
                if (file.name !in setOf("personal_shelves.json", "book_progress.json", "source_groups.json")) continue
                val data = runCatching { JSONObject(bytes.toString(Charsets.UTF_8)) }.getOrNull() ?: continue
                if (file.name == "book_progress.json") {
                    samples += "小说进度 · ${data.length()} 部"
                    data.keys().asSequence().take(3).forEach { key ->
                        data.optJSONObject(key)?.let { row ->
                            samples += listOf(row.optString("book_title", key), row.optString("name"),
                                row.opt("pct")?.let { "$it%" }.orEmpty()).filter { it.isNotBlank() }.joinToString(" · ")
                        }
                    }
                } else {
                    val groups = if (file.name == "personal_shelves.json") data.optJSONObject("groups") else data
                    if (groups != null) {
                        val label = if (file.name == "personal_shelves.json") "书架分组" else "来源分组"
                        val names = groups.keys().asSequence().take(4).mapNotNull { groups.optJSONObject(it)?.optString("name") }
                        samples += "$label · ${groups.length()} 组 · " + names.joinToString("、")
                    }
                }
            }
            checked.preview.copy(samples = samples)
        }
    }

    private fun readArchive(ctx: Context, uri: Uri, strict: Boolean = false): Checked {
        val dir = dataDir(ctx)
        val payload = LinkedHashMap<String, ByteArray>()
        var manifestBytes: ByteArray? = null
        var firstBadPath: String? = null
        val seenNames = HashSet<String>()
        val counts = EntryCounts()
        var totalBytes = 0L
        val accountBytes: (Long) -> Unit = { count ->
            totalBytes += count
            if (totalBytes > MAX_TOTAL_BYTES) {
                throw IOException("备份解压后过大（最多 ${MAX_TOTAL_BYTES / (1024 * 1024)} MiB）")
            }
        }
        ctx.contentResolver.openInputStream(uri)?.use { ins ->
            ZipInputStream(ins.buffered()).use { zis ->
                var e: ZipEntry? = zis.nextEntry
                while (e != null) {
                    val name = e.name
                    counts.add(name)
                    if (!seenNames.add(name)) throw IOException("备份包含重复路径：$name")
                    if (name == MANIFEST) {
                        manifestBytes = readEntryBounded(zis, MAX_MANIFEST_BYTES, name, accountBytes)
                    } else if (!isAllowedPath(name)) {
                        // 先记下不合规路径并**丢弃其内容**（不占内存），
                        // 等读完再决定报错顺序：外来的 zip 更该先告诉用户"这不是本应用的备份"
                        if (firstBadPath == null) firstBadPath = name
                        drainEntryBounded(zis, accountBytes)
                    } else {
                        val limit = if (personalPath.matches(name)) MAX_RECORD_BYTES else MAX_FILE_BYTES
                        payload[name] = readEntryBounded(zis, limit, name, accountBytes)
                    }
                    zis.closeEntry()
                    e = zis.nextEntry
                }
            }
        } ?: throw IOException("无法读取所选文件")

        val rawManifest = manifestBytes ?: throw IOException("这不是本应用的备份：缺少 $MANIFEST")
        val hasPersonalRecords = payload.keys.any { personalPath.matches(it) || annotationPath.matches(it) }
        val m = try {
            if (hasPersonalRecords || strict) strictBackupObject(rawManifest) else JSONObject(String(rawManifest, Charsets.UTF_8))
        } catch (e: Exception) {
            throw IOException("备份清单损坏（$MANIFEST 不是合法 JSON）", e)
        }
        firstBadPath?.let { throw IOException("备份包含不允许的路径，已拒绝恢复：$it") }
        val fmt = m.optInt("format", 0)
        if (fmt != FORMAT) throw IOException("备份格式版本不支持：$fmt（当前支持 $FORMAT）")
        val entries = m.optJSONArray("entries") ?: JSONArray()
        if (entries.length() == 0) throw IOException("备份清单为空")
        if (entries.length() > MAX_ARCHIVE_ENTRIES - 1) {
            throw IOException("备份清单条目过多（最多 ${MAX_ARCHIVE_ENTRIES - 1} 个文件）")
        }

        // 1) 先逐条校验（路径 + 完整性），全通过才动磁盘
        val plan = mutableListOf<Pair<File, ByteArray>>()
        var planBytes = 0L
        var skipped = 0
        val declaredPaths = HashSet<String>()
        val declaredCounts = EntryCounts()
        declaredCounts.add(MANIFEST)
        for (i in 0 until entries.length()) {
            val o = entries.optJSONObject(i) ?: throw IOException("备份清单第 ${i + 1} 项格式无效")
            val path = o.optString("path")
            if (!isAllowedPath(path)) throw IOException("清单里有不允许的路径：$path")
            declaredCounts.add(path)
            val personal = personalPath.matches(path)
            if (!declaredPaths.add(path)) throw IOException("清单包含重复路径：$path")
            val bytes = payload[path]
            if (bytes == null) {
                if (strict || personal || annotationPath.matches(path) || hasPersonalRecords) throw IOException("备份缺失清单中的文件：$path")
                if (path == "source_groups.json") throw IOException("备份缺失 source_groups.json")
                if (subscriptionPath.matches(path)) throw IOException("备份缺失追更记录文件")
                skipped++
                continue
            }
            if (hasPersonalRecords || strict) {
                val size = o.opt("size")
                val hash = o.opt("sha256")
                if ((size !is Int && size !is Long) || hash !is String || hash.isEmpty()) {
                    throw IOException("备份清单缺少大小或校验值：$path")
                }
            }
            if (o.has("size") && o.optLong("size", -1L) != bytes.size.toLong()) {
                throw IOException("备份文件大小与清单不一致：$path")
            }
            val expect = o.optString("sha256")
            if (expect.isNotEmpty() && sha256(bytes) != expect) {
                throw IOException("备份内容校验失败（SHA-256 不一致）：$path")
            }
            if (path == RELEASE_PREFERENCES) validateReleasePreferences(bytes)
            if (path == "source_groups.json") validateSourceGroupBackup(bytes)
            if (personal) validatePersonalBackup(path, bytes)
            val target = restoreTarget(dir, path)
            val checked = if (annotationPath.matches(path)) {
                val text = Charsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString()
                annotationModule(ctx).callAttr("restore_json", dir.absolutePath, target.nameWithoutExtension, text)
                    .toString().toByteArray(Charsets.UTF_8)
            } else bytes
            planBytes += checked.size
            if (planBytes > MAX_TOTAL_BYTES) throw IOException("合并后的恢复数据超过大小上限")
            plan.add(target to checked)
        }
        if ((hasPersonalRecords || strict) && declaredPaths != payload.keys) throw IOException("备份文件与清单不一致")
        if (plan.isEmpty()) throw IOException("备份里没有可恢复的文件")

        return Checked(plan, BackupPreview(m.optString("created_at"),
            plan.map { rel(dir, it.first) }, planBytes, skipped), payload, sha256(rawManifest))
    }

    internal class EntryCounts {
        private var configs = 0
        private var subscriptions = 0
        private var personalRecords = 0
        private var annotations = 0

        fun add(path: String) {
            when {
                annotationPath.matches(path) -> if (++annotations > MAX_ANNOTATION_EDITIONS) {
                    throw IOException("小说批注版本数超过上限")
                }
                personalPath.matches(path) -> personalRecords++
                subscriptionPath.matches(path) -> subscriptions++
                else -> configs++
            }
            if (configs > MAX_CONFIG_ENTRIES || subscriptions > MAX_SUBSCRIPTIONS || personalRecords > MAX_PERSONAL_RECORDS) {
                throw IOException("备份条目过多（配置含清单最多 $MAX_CONFIG_ENTRIES 项，" +
                    "追更记录最多 $MAX_SUBSCRIPTIONS 部，漫画个人资料最多 $MAX_PERSONAL_RECORDS 部）")
            }
        }
    }

    @Synchronized
    private fun flushOfflineMangaReads(ctx: Context): Unit = synchronized(OfflineMangaReads) {
        val manga = File(dataDir(ctx), "manga")
        val pending = File(manga, "_offline_reads")
        if (!pending.exists()) return@synchronized
        val entries = pending.list() ?: throw IOException("无法读取本地漫画阅读记录")
        if (entries.none { it.endsWith(".json") }) return@synchronized
        if (!Python.isStarted()) Python.start(AndroidPlatform(ctx.applicationContext))
        Python.getInstance().getModule("engine.manga.history").callAttr("commit_offline_reads", manga.path)
    }

    private fun annotationModule(ctx: Context): com.chaquo.python.PyObject {
        if (!Python.isStarted()) Python.start(AndroidPlatform(ctx.applicationContext))
        return Python.getInstance().getModule("engine.annotation_archive")
    }

    /** Read one compressed entry while enforcing its decompressed size before allocation grows. */
    private fun readEntryBounded(
        zis: ZipInputStream,
        maxBytes: Int,
        name: String,
        onBytes: (Long) -> Unit,
    ): ByteArray {
        val out = java.io.ByteArrayOutputStream(minOf(maxBytes, 8192))
        val buf = ByteArray(8192)
        var size = 0
        while (true) {
            val n = zis.read(buf)
            if (n < 0) break
            size += n
            onBytes(n.toLong())
            if (size > maxBytes) throw IOException("备份文件过大：$name")
            out.write(buf, 0, n)
        }
        return out.toByteArray()
    }

    /** Drain a rejected path without retaining it, while still charging it to the archive budget. */
    private fun drainEntryBounded(zis: ZipInputStream, onBytes: (Long) -> Unit) {
        val buf = ByteArray(8192)
        while (true) {
            val n = zis.read(buf)
            if (n < 0) break
            onBytes(n.toLong())
        }
    }

    /** 备份文件名建议：webnovel-backup-YYYYMMDD-HHmm.zip */
    fun suggestName(): String {
        val ts = java.text.SimpleDateFormat("yyyyMMdd-HHmm", java.util.Locale.US).format(java.util.Date())
        return "webnovel-backup-$ts.zip"
    }
}

private fun sha256(bytes: ByteArray): String =
    MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

// JsonReader enforces delimiters in strict mode. Some Android releases still accept
// unknown string escapes, raw controls or uppercase literals that Python's json rejects.
private val strictJsonToken = Regex(
    """[{}\[\]:, \t\r\n]++|true|false|null|""" +
    """-?(?:0|[1-9][0-9]*+)(?:\.[0-9]++)?(?:[eE][+-]?[0-9]++)?|""" +
    """["](?:[^"\\\x00-\x1f]++|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*+["]"""
).toPattern()

private fun strictBackupObject(bytes: ByteArray, flat: Boolean = false): JSONObject {
    val text = bytes.decodeToString(throwOnInvalidSequence = true)
    // Android's JSONObject accepts comments, unquoted names and trailing input.
    // The engine opens the file as UTF-8 and expects a single JSON document.
    val tokens = strictJsonToken.matcher(text)
    var offset = 0
    while (offset < text.length) {
        require(tokens.region(offset, text.length).lookingAt())
        offset = tokens.end()
    }
    JsonReader(text.reader()).use { reader ->
        reader.isLenient = false
        if (flat) {
            reader.beginObject()
            while (reader.hasNext()) {
                reader.nextName()
                val type = reader.peek()
                require(type == JsonToken.STRING || type == JsonToken.NUMBER)
                reader.skipValue()
            }
            reader.endObject()
        } else {
            reader.skipValue()
        }
        require(reader.peek() == JsonToken.END_DOCUMENT)
    }
    return JSONObject(text)
}

private fun validateReleasePreferences(bytes: ByteArray) {
    try {
        validateReleasePreferenceSchema(strictBackupObject(bytes))
    } catch (e: Exception) {
        throw IOException("备份中的漫画译本偏好格式异常", e)
    }
}

internal fun validateReleasePreferenceSchema(records: JSONObject) {
    for (id in records.keys()) {
        require(id.isNotEmpty())
        val entry = records.getJSONObject(id)
        require((entry.get("revision") as? String)?.matches(Regex("[a-f0-9]{32}")) == true)
        val pref = entry.getJSONObject("preference")
        require(pref.keys().asSequence().toSet() == setOf("language", "group_id", "allow_fallback"))
        val language = pref.get("language") as String
        val group = pref.get("group_id") as String
        require(language.matches(Regex("(?:[a-z]{2,3}(?:-[a-z0-9]{2,8})*)?")))
        require(group.matches(Regex("[A-Za-z0-9_-]{0,128}")) && (group.isEmpty() || language.isNotEmpty()))
        require(pref.get("allow_fallback") is Boolean)
    }
}

/** Validate the bytes the engine will read. Keep recoverable numeric member names intact for it. */
private fun validateSourceGroupBackup(bytes: ByteArray) {
    try {
        validateSourceGroupSchema(strictBackupObject(bytes))
    } catch (e: Exception) {
        throw IOException("备份中的 source_groups.json 无法读取或格式不兼容", e)
    }
}

private val sourceGroupRevisionHex = Regex("[0-9a-f]{32}")

internal fun validateSourceGroupSchema(store: JSONObject) {
    for (id in store.keys()) {
        val group = store.getJSONObject(id)
        val revision = group.get("revision")
        require(revision is Int || revision is Long || revision is java.math.BigInteger ||
            revision is String && sourceGroupRevisionHex.matches(revision))
        require(group.get("name") is String)
        val members = group.getJSONArray("members")
        for (index in 0 until members.length()) {
            val member = members.getJSONObject(index)
            val kind = member.get("kind")
            require(kind == "novel" || kind == "manga")
            require(member.get("key") is String)
            val name = member.get("name")
            require(name is String || name is Number)
        }
    }
}

private const val PERSONAL_DIR = "manga/_personal_metadata"
private const val MAX_PERSONAL_COVER = 4 * 1024 * 1024
private val personalFields = setOf("source", "comic_id", "revision", "title", "description", "cover_b64")
private val coverBase64 = Regex("[A-Za-z0-9+/]*+={0,2}")
private val prefixedJmId = Regex("""(?i)jm[\s\p{Z}\u001c-\u001f\u0085]*\p{Nd}+""")

// Python json.dumps([source, comic_id], ensure_ascii=False, separators=(",", ":")).
// Android and JVM JSONObject.quote disagree on which Unicode characters to escape.
private fun identityJsonString(value: String) = buildString {
    append('"')
    for (c in value) when (c) {
        '"', '\\' -> append('\\').append(c)
        '\b' -> append("\\b")
        '\u000c' -> append("\\f")
        '\n' -> append("\\n")
        '\r' -> append("\\r")
        '\t' -> append("\\t")
        in '\u0000'..'\u001f' -> append("\\u").append(c.code.toString(16).padStart(4, '0'))
        else -> append(c)
    }
    append('"')
}

internal fun personalMetadataPath(source: String, comic: String): String {
    val identity = "[${identityJsonString(source)},${identityJsonString(comic)}]"
    return "$PERSONAL_DIR/${sha256(identity.encodeToByteArray(throwOnInvalidSequence = true))}.json"
}

/** Mirrors manga_metadata.record_path / validate_record. Preserve the original JSON bytes on disk. */
internal fun validatePersonalMetadataSchema(path: String, record: JSONObject): String {
    require(record.keys().asSequence().toSet() == personalFields)
    val source = record.get("source") as? String ?: throw IllegalArgumentException("source")
    val comic = record.get("comic_id") as? String ?: throw IllegalArgumentException("comic_id")
    // Identity strings are hash input only. Only the allowlisted hash path is opened.
    require(source == OfflineStore.canonicalMangaSource(source))
    if (source == "jm") {
        require(comic == comic.trim { it.isWhitespace() || it == '\u0085' } && !prefixedJmId.matches(comic))
    }
    require(path == personalMetadataPath(source, comic))

    val revision = record.get("revision")
    require((revision is Int || revision is Long) && (revision as Number).toLong() in 1 until (1L shl 53))
    fun text(field: String, limit: Int): String {
        val value = record.get(field) as? String ?: throw IllegalArgumentException(field)
        require(value.codePointCount(0, value.length) <= limit)
        return value
    }
    require(text("title", 256).none { it.code < 32 })
    require(text("description", 8000).none { it.code < 32 && it !in "\n\r\t" })
    val cover = record.get("cover_b64") as? String ?: throw IllegalArgumentException("cover_b64")
    require(cover.length <= 4 * ((MAX_PERSONAL_COVER + 2) / 3) && cover.length % 4 == 0)
    require(coverBase64.matches(cover))
    val padding = when {
        cover.endsWith("==") -> 2
        cover.endsWith('=') -> 1
        else -> 0
    }
    require(cover.length / 4 * 3 - padding <= MAX_PERSONAL_COVER)
    return cover
}

private fun validatePersonalBackup(path: String, bytes: ByteArray) {
    try {
        val cover = validatePersonalMetadataSchema(path, strictBackupObject(bytes, flat = true))
        if (cover.isNotEmpty()) validatePersonalCoverImage(Base64.decode(cover, Base64.NO_WRAP))
    } catch (e: Exception) {
        throw IOException("备份中的漫画个人资料损坏或与作品不匹配：$path", e)
    }
}

private fun validatePersonalCoverImage(data: ByteArray) {
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(data, 0, data.size, bounds)
    val width = bounds.outWidth
    val height = bounds.outHeight
    require(width > 0 && height > 0 && width.toLong() * height <= 32_000_000)
    // Native decoders can display partial images. Check the container as well as the pixels.
    when (bounds.outMimeType) {
        "image/png" -> validatePersonalPng(data)
        "image/jpeg" -> require(hasJpegEndOfImage(data))
        "image/webp" -> {
            val riffSize = ByteBuffer.wrap(data, 4, 4).order(ByteOrder.LITTLE_ENDIAN).int.toLong() and 0xffffffffL
            require(riffSize + 8 <= data.size)
        }
        else -> throw IllegalArgumentException("封面格式")
    }

    // Keep the validation bitmap small even for a highly compressed 32 MP cover.
    val sample = Integer.highestOneBit((maxOf(width, height) / 1024).coerceAtLeast(1))
    if (Build.VERSION.SDK_INT >= 28) {
        ImageDecoder.decodeBitmap(ImageDecoder.createSource(ByteBuffer.wrap(data))) { decoder, _, _ ->
            decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
            decoder.setTargetSampleSize(sample)
        }.recycle()
    } else {
        val options = BitmapFactory.Options().apply { inSampleSize = sample }
        requireNotNull(BitmapFactory.decodeByteArray(data, 0, data.size, options)).recycle()
    }
}

// Skip length-delimited JPEG segments: EXIF may contain a thumbnail with its own EOI.
// A complete main image may also be followed by application data.
private fun hasJpegEndOfImage(data: ByteArray): Boolean {
    var offset = 2 // SOI was recognized by BitmapFactory.
    var sawScan = false
    while (offset < data.size) {
        while (offset < data.size && data[offset] != 0xff.toByte()) offset++
        while (offset < data.size && data[offset] == 0xff.toByte()) offset++
        if (offset >= data.size) break
        val marker = data[offset++].toInt() and 0xff
        when (marker) {
            0xd9 -> return sawScan
            0x00, 0x01, in 0xd0..0xd7 -> continue // stuffed byte, TEM or restart
        }
        if (offset + 2 > data.size) break
        val length = ((data[offset].toInt() and 0xff) shl 8) or (data[offset + 1].toInt() and 0xff)
        if (length !in 2..data.size - offset) break
        if (marker == 0xda) sawScan = true
        offset += length
    }
    return false
}

// Pillow verifies PNG chunk CRCs; manga_metadata._image also requires a final IEND.
private fun validatePersonalPng(data: ByteArray) {
    val png = ByteBuffer.wrap(data)
    png.position(8) // BitmapFactory already identified the PNG signature.
    val crc = CRC32()
    while (png.remaining() >= 12) {
        val length = png.int
        require(length in 0..png.remaining() - 8)
        val typeOffset = png.position()
        val type = png.int
        crc.reset()
        crc.update(data, typeOffset, 4 + length)
        png.position(png.position() + length)
        require(png.int == crc.value.toInt())
        if (type == 0x49454e44) { // IEND
            require(length == 0 && !png.hasRemaining())
            return
        }
    }
    throw IllegalArgumentException("PNG 封面不完整")
}
