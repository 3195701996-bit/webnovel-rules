package com.webnovel.mobile

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import android.system.Os
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileNotFoundException
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.io.RandomAccessFile
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.TimeUnit

internal data class RecoveryPoint(val id: String, val tree: String, val doc: String, val time: String, val sha: String) {
    fun json() = JSONObject().put("id", id).put("tree", tree).put("doc", doc).put("time", time).put("sha", sha)
    constructor(o: JSONObject) : this(o.getString("id"), o.getString("tree"), o.getString("doc"),
        o.getString("time"), o.getString("sha"))
}

internal data class AutoBackupState(val enabled: Boolean = false, val tree: String = "",
    val days: Int = 1, val keep: Int = 3, val points: List<RecoveryPoint> = emptyList(),
    val message: String = "", val pending: String = "") {
    fun json() = JSONObject().put("enabled", enabled).put("tree", tree).put("days", days).put("keep", keep)
        .put("points", JSONArray(points.map { it.json() })).put("message", message).put("pending", pending)
    constructor(o: JSONObject) : this(o.getBoolean("enabled"), o.getString("tree"), o.getInt("days"),
        o.getInt("keep"), o.getJSONArray("points").let { a -> List(a.length()) { RecoveryPoint(a.getJSONObject(it)) } },
        o.optString("message"), o.optString("pending"))
}

/** The index names only read-back verified documents. A private copy of the newest one
 * survives loss of the tree grant. Commit the new index before retiring either copy. */
internal object AutoBackups {
    const val JOB = 83001
    private val lock = Mutex()
    val changes = MutableStateFlow(0L)
    private fun dir(c: Context) = File(c.noBackupFilesDir, "scheduled-backups")
    private fun index(c: Context) = File(dir(c), "index.json")
    private fun file(c: Context, id: String): File {
        require(UUID.fromString(id).toString() == id)
        return File(dir(c), "$id.zip")
    }

    private fun load(c: Context): AutoBackupState {
        val path = index(c)
        return if (path.exists()) AutoBackupState(JSONObject(path.readText())) else AutoBackupState()
    }
    suspend fun state(c: Context) = withContext(Dispatchers.IO) { lock.withLock { load(c) } }
    private fun save(c: Context, state: AutoBackupState) {
        val folder = dir(c)
        if (!folder.isDirectory && !folder.mkdirs()) throw IOException("无法创建恢复点目录")
        val next = File(folder, "index.new")
        next.outputStream().use { it.write(state.json().toString().toByteArray()); it.fd.sync() }
        Os.rename(next.path, index(c).path)
        changes.value++
    }

    fun granted(c: Context, tree: String) = c.contentResolver.persistedUriPermissions.any {
        it.uri.toString() == tree && it.isReadPermission && it.isWritePermission
    }
    fun take(c: Context, uri: Uri) {
        require(DocumentsContract.isTreeUri(uri))
        c.contentResolver.takePersistableUriPermission(uri,
            Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        check(granted(c, uri.toString())) { "目录未授予持久读写权限" }
    }

    private fun schedule(c: Context, plan: AutoBackupState) {
        val service = c.getSystemService(JobScheduler::class.java)
        if (!plan.enabled) { service.cancel(JOB); return }
        val interval = TimeUnit.DAYS.toMillis(plan.days.toLong())
        if (service.getPendingJob(JOB)?.intervalMillis == interval) return
        val job = JobInfo.Builder(JOB, ComponentName(c, AutoBackupJob::class.java))
            .setPeriodic(interval, interval / 10).setPersisted(true).build()
        check(service.schedule(job) == JobScheduler.RESULT_SUCCESS) { "系统未接受备份计划" }
    }
    suspend fun rearm(c: Context) = withContext(Dispatchers.IO) {
        lock.withLock { schedule(c, load(c)) }
    }

    suspend fun configure(c: Context, tree: String, days: Int, keep: Int, enabled: Boolean) =
        withContext(Dispatchers.IO) {
            lock.withLock {
                require(days in listOf(1, 7) && keep in 2..7)
                if (enabled) check(granted(c, tree)) { "请重新选择目录并允许读写" }
                val old = load(c)
                val plan = old.copy(tree = tree, days = days, keep = keep, enabled = enabled)
                schedule(c, plan)
                try { save(c, plan) } catch (e: Exception) { schedule(c, old); throw e }
            }
        }

    private suspend fun digest(input: InputStream, copy: OutputStream? = null): String {
        val sha = MessageDigest.getInstance("SHA-256")
        val buffer = ByteArray(32 * 1024)
        var bytes = 0L
        while (true) {
            currentCoroutineContext().ensureActive()
            val n = input.read(buffer)
            if (n == -1) break
            bytes += n
            if (bytes > 80L * 1024 * 1024) throw IOException("备份压缩包超过读取上限")
            sha.update(buffer, 0, n)
            copy?.write(buffer, 0, n)
        }
        return sha.digest().joinToString("") { "%02x".format(it) }
    }

    private fun read(c: Context, uri: String) = c.contentResolver.openInputStream(Uri.parse(uri))
        ?: throw FileNotFoundException("无法读取恢复点")

    private suspend fun rotate(c: Context, current: AutoBackupState): AutoBackupState {
        val old = current.points.filter { it.tree == current.tree }.drop(current.keep)
        val retired = mutableSetOf<String>()
        var warning = ""
        for (point in old) {
            try {
                // A document provider may reuse an ID if the user replaces an old ZIP.
                if (read(c, point.doc).use { digest(it) } == point.sha) {
                    check(DocumentsContract.deleteDocument(c.contentResolver, Uri.parse(point.doc)))
                } else warning = "目录中已改动的旧文件已保留。"
                retired += point.id
            } catch (e: CancellationException) { throw e }
            catch (_: FileNotFoundException) { retired += point.id }
            catch (_: Exception) { warning = "部分旧备份暂时无法清理，下次成功时重试。" }
        }
        return current.copy(points = current.points.filter { it.id !in retired }, message = current.message + warning)
    }

    suspend fun run(c: Context, scheduled: Boolean) = withContext(Dispatchers.IO) {
        lock.withLock {
            val prior = load(c)
            if (scheduled && !prior.enabled) return@withLock
            var stable = prior
            val id = UUID.randomUUID().toString()
            val local = file(c, id)
            var doc: Uri? = null
            try {
                check(granted(c, prior.tree)) { "备份目录授权已失效，请重新选择目录" }
                // A process death may leave an unpublished document. It has its own ID.
                if (prior.pending.isNotEmpty() && prior.points.none { it.doc == prior.pending }) {
                    runCatching { DocumentsContract.deleteDocument(c.contentResolver, Uri.parse(prior.pending)) }
                }
                val report = Backup.create(c, Uri.fromFile(local), BuildConfig.VERSION_NAME)
                val preview = Backup.preview(c, Uri.fromFile(local))
                check(preview.skipped == 0 && preview.entries.size == report.files) { "新备份未通过恢复校验" }
                RandomAccessFile(local, "rw").use { it.fd.sync() }
                val expected = local.inputStream().use { digest(it) }
                val tree = Uri.parse(prior.tree)
                val parent = DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))
                val name = "阅读器备份-" + report.createdAt.replace(Regex("[^0-9-]"), "") + "-" + id.take(8) + ".zip"
                doc = DocumentsContract.createDocument(c.contentResolver, parent, "application/zip", name)
                    ?: throw IOException("目录未能创建新备份")
                check(prior.points.none { it.doc == doc.toString() }) { "目录返回了已有恢复点，已停止写入" }
                stable = prior.copy(pending = doc.toString())
                save(c, stable)
                val output = c.contentResolver.openOutputStream(doc, "w") ?: throw IOException("无法写入目标目录")
                output.use { dest -> local.inputStream().use { digest(it, dest) } }
                check(read(c, doc.toString()).use { digest(it) } == expected) { "目标文件读回校验失败" }
                currentCoroutineContext().ensureActive()
                val point = RecoveryPoint(id, prior.tree, doc.toString(), report.createdAt, expected)
                val published = prior.copy(points = listOf(point) + prior.points,
                    message = "备份完成 · " + report.createdAt, pending = "")
                save(c, published)
                stable = published
                val rotated = rotate(c, published)
                if (rotated != published) save(c, rotated)
                dir(c).listFiles().orEmpty().filter { it.extension == "zip" && it != local }.forEach { it.delete() }
            } catch (e: Exception) {
                if (stable.points.none { it.id == id }) {
                    if (doc != null && prior.points.none { it.doc == doc.toString() }) {
                        runCatching { DocumentsContract.deleteDocument(c.contentResolver, doc) }
                    }
                    local.delete()
                }
                val message = if (e is CancellationException) "系统中断备份" else e.localizedMessage ?: "读写失败"
                save(c, stable.copy(message = "备份未完成 · $message"))
                throw e
            }
        }
    }

    /** Use a private immutable copy for validation and application, including older SAF points. */
    suspend fun <T> withPoint(c: Context, id: String, action: suspend (Uri) -> T): T = withContext(Dispatchers.IO) {
        lock.withLock {
            val point = load(c).points.firstOrNull { it.id == id } ?: error("恢复点已轮转，请刷新")
            val local = file(c, id)
            if (local.isFile && local.inputStream().use { digest(it) } == point.sha)
                return@withLock action(Uri.fromFile(local))
            check(c.contentResolver.persistedUriPermissions.any { it.uri.toString() == point.tree && it.isReadPermission }) {
                "此恢复点保存在原目录，请重新选择该目录并授权读取"
            }
            val tmp = File.createTempFile("restore-point-", ".zip", c.cacheDir)
            try {
                val actual = tmp.outputStream().use { dest -> read(c, point.doc).use { digest(it, dest) } }
                check(actual == point.sha) { "恢复点内容已变动，请核对原文件" }
                action(Uri.fromFile(tmp))
            } finally { tmp.delete() }
        }
    }
}

class AutoBackupJob : JobService() {
    private var work: Job? = null
    override fun onStartJob(params: JobParameters): Boolean {
        work = CoroutineScope(Dispatchers.Main).launch {
            try { AutoBackups.run(applicationContext, scheduled = true) }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { android.util.Log.w("AutoBackup", "自动备份未完成", e) }
            finally { if (isActive) jobFinished(params, false) }
        }
        return true
    }
    override fun onStopJob(params: JobParameters): Boolean { work?.cancel(); return true }
    override fun onDestroy() { work?.cancel(); super.onDestroy() }
}
