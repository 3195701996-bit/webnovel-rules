package com.webnovel.mobile

import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.util.AtomicFile
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import org.json.JSONObject
import java.io.File
import java.io.FileNotFoundException
import java.util.concurrent.TimeUnit

internal data class VaultStatus(val id: String, val label: String, val enabled: Boolean, val notes: Boolean,
                                val delivered: Boolean, val revision: String, val confirmedNotes: Boolean, val message: String)

internal object ExcerptVault {
    private const val JOB = 94001
    private val mutex = Mutex()
    val changes = MutableStateFlow(0L)
    fun sourceChanged() = changes.update { it + 1 }
    private fun settings(c: Context) = c.getSharedPreferences("excerpt-vault", Context.MODE_PRIVATE)
    fun tree(c: Context) = settings(c).getString("tree", "").orEmpty()
    private fun folder(c: Context, tree: String) = File(c.noBackupFilesDir, "excerpt-vault/" + vaultHash(tree))
    private fun file(c: Context, tree: String, token: String) = AtomicFile(File(folder(c, tree), "$token.json"))

    private fun save(out: AtomicFile, row: JSONObject) {
        val stream = out.startWrite()
        try { stream.write(row.toString().toByteArray(Charsets.UTF_8)); out.finishWrite(stream) }
        catch (e: Throwable) { out.failWrite(stream); throw e }
    }
    private fun rows(c: Context, tree: String): List<JSONObject> {
        val dir = folder(c, tree)
        if (!dir.exists()) return emptyList()
        return checkNotNull(dir.list()).map { it.removeSuffix(".bak") }.filter { it.endsWith(".json") }.distinct().map {
            JSONObject(AtomicFile(File(dir, it)).readFully().toString(Charsets.UTF_8))
        }
    }
    private fun schedule(c: Context, active: Boolean) {
        val scheduler = c.getSystemService(JobScheduler::class.java)
        if (active) {
            if (scheduler.getPendingJob(JOB) == null) {
                val job = JobInfo.Builder(JOB, ComponentName(c, ExcerptVaultJob::class.java))
                    .setPeriodic(TimeUnit.MINUTES.toMillis(15)).setPersisted(true).build()
                check(scheduler.schedule(job) == JobScheduler.RESULT_SUCCESS) { "系统未安排后台投递，请重试。" }
            }
        } else scheduler.cancel(JOB)
    }
    suspend fun select(c: Context, uri: Uri) = withContext(Dispatchers.IO) {
        mutex.withLock {
            c.contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
            VaultTree(c, uri).requireGrant()
            check(settings(c).edit().putString("tree", uri.toString()).commit())
            schedule(c, rows(c, uri.toString()).any { it.optBoolean("enabled") || it.has("pending") })
            sourceChanged()
        }
    }
    suspend fun books(c: Context) = withContext(Dispatchers.IO) {
        mutex.withLock { rows(c, tree(c)).map { it.getString("key") }.distinct() }
    }
    suspend fun statuses(c: Context, key: String) = withContext(Dispatchers.IO) {
        mutex.withLock { rows(c, tree(c)).filter { it.getString("key") == key }.map {
            VaultStatus(it.getString("id"), it.optString("label"), it.optBoolean("enabled"), it.optBoolean("notes"),
                it.optString("digest").isNotEmpty(), it.optString("revision"), it.optBoolean("confirmedNotes"), it.optString("message"))
        } }
    }

    suspend fun configure(c: Context, key: String, id: String, label: String, enabled: Boolean, notes: Boolean) =
        withContext(Dispatchers.IO) {
            mutex.withLock {
                val tree = tree(c)
                check(tree.isNotEmpty()) { "请先选择 vault 目录。" }
                if (enabled) VaultTree(c, Uri.parse(tree)).requireGrant()
                val out = file(c, tree, vaultToken(key, id))
                val row = try { JSONObject(out.readFully().toString(Charsets.UTF_8)) } catch (_: FileNotFoundException) {
                    JSONObject().put("key", key).put("id", id)
                }
                val plan = row.optJSONObject("pending")
                if (!enabled || plan != null && plan.getBoolean("notes") != notes) plan?.put("cancelled", true)
                row.put("label", label).put("enabled", enabled).put("notes", notes)
                    .put("message", if (enabled) "待投递" else "已停止投递，文件保留。")
                save(out, row)
                schedule(c, rows(c, tree).any { it.optBoolean("enabled") || it.has("pending") })
                sourceChanged()
            }
        }

    private fun finish(tree: VaultTree, record: JSONObject, out: AtomicFile, token: String) {
        val plan = record.optJSONObject("pending") ?: return
        val file = "webnovel-$token.md"
        if (plan.optBoolean("cancelled") && tree.cancel(file, plan)) {
            record.remove("pending")
            save(out, record)
            return
        }
        val dest = tree.apply(file, plan) { save(out, record) }
        record.put("doc", dest.toString()).put("digest", plan.getString("digest"))
            .put("revision", plan.getString("revision")).put("confirmedNotes", plan.getBoolean("notes"))
        record.remove("pending")
        save(out, record)
    }

    private suspend fun deliver(tree: VaultTree, row: JSONObject, out: AtomicFile, api: AnnotationApi,
                                mark: BookAnnotation?, remove: Boolean = false) {
        val key = row.getString("key")
        val id = row.getString("id")
        val token = vaultToken(key, id)
        val block = VaultBlock(token)
        tree.requireGrant()
        row.optJSONObject("pending")?.let { plan ->
            if (remove || mark == null || plan.getString("revision") != mark.revision) plan.put("cancelled", true)
        }
        finish(tree, row, out, token)
        check(remove || mark != null) { "源摘录已缺失，已保留目标文件。" }
        val dest = tree.lookup("webnovel-$token.md")
        val prior = row.optString("digest")
        val known = row.optString("doc")
        if (known.isNotEmpty()) check(dest?.toString() == known) { "已投递文件已移动或被替换，请核对目录。" }
        else check(dest == null) { "目录已有同名文件，未接管该文件。" }
        val old = dest?.let(tree::read)
        val range = if (prior.isNotEmpty()) {
            checkNotNull(old)
            block.range(old).also { check(vaultHash(old.substring(it)) == prior) { "受管块已被编辑，请恢复标记和原块后重试。" } }
        } else null
        val notes = row.optBoolean("notes")
        if (!remove && range != null && row.optString("revision") == mark?.revision && row.optBoolean("confirmedNotes") == notes) return
        val replacement = if (remove) "" else {
            val current = requireNotNull(mark)
            block.make(api.export(mapOf(id to current.revision), notes).markdown, vaultLink(key, id))
        }
        val result = when {
            range != null -> requireNotNull(old).replaceRange(range, replacement)
            remove -> return
            old.isNullOrEmpty() -> replacement + "\n"
            else -> {
                check(!old.contains("webnovel:begin:v1:$token") && !old.contains("webnovel:end:v1:$token")) { "投递标记异常，请核对原文件。" }
                old + (if (old.endsWith('\n')) "" else "\n") + replacement + "\n"
            }
        }
        val plan = tree.plan(old, dest, result, mark?.revision.orEmpty(), replacement)
            .put("notes", notes).put("oldDigest", prior)
        row.put("pending", plan)
        save(out, row)
        finish(tree, row, out, token)
    }

    suspend fun remove(c: Context, api: AnnotationApi, id: String) = withContext(Dispatchers.IO) {
        mutex.withLock {
            val current = tree(c)
            val out = file(c, current, vaultToken(api.key, id))
            val row = JSONObject(out.readFully().toString(Charsets.UTF_8))
            row.put("enabled", false)
            row.optJSONObject("pending")?.put("cancelled", true)
            save(out, row)
            deliver(VaultTree(c, Uri.parse(current)), row, out, api, null, remove = true)
            save(out, row.put("message", "已移除投递块，保留文件及自写内容。"))
            schedule(c, rows(c, current).any { it.optBoolean("enabled") || it.has("pending") })
            sourceChanged()
        }
    }

    suspend fun sync(c: Context, gateway: EngineGateway, port: Int, only: String? = null) = withContext(Dispatchers.IO) {
        mutex.withLock {
            val current = tree(c)
            if (current.isEmpty()) return@withLock
            val tree = VaultTree(c, Uri.parse(current))
            val selected = rows(c, current).filter { it.optBoolean("enabled") || it.has("pending") }
            schedule(c, selected.isNotEmpty())
            val forBook = selected.filter { only == null || it.getString("key") == only }
            for ((key, group) in forBook.groupBy { it.getString("key") }) {
                val api = AnnotationApi(gateway, port, key)
                val marks = try { Result.success(api.list().associateBy { it.id }) }
                    catch (e: CancellationException) { throw e }
                    catch (e: Exception) { Result.failure(e) }
                for (row in group) {
                    val id = row.getString("id")
                    val out = file(c, current, vaultToken(key, id))
                    val message = try {
                        if (row.optBoolean("enabled")) {
                            if (marks.isFailure) {
                                row.optJSONObject("pending")?.let { plan ->
                                    plan.put("cancelled", true)
                                    save(out, row)
                                    finish(tree, row, out, vaultToken(key, id))
                                }
                                error("源书笔记暂不可读，保留投递文件。 " + marks.exceptionOrNull()?.localizedMessage.orEmpty())
                            }
                            deliver(tree, row, out, api, marks.getOrThrow()[id])
                            "已核对投递文件"
                        } else {
                            finish(tree, row, out, vaultToken(key, id))
                            "已停止投递，文件保留。"
                        }
                    } catch (e: CancellationException) { throw e }
                    catch (e: Exception) { e.localizedMessage ?: "投递未完成，请重试。" }
                    if (row.optString("message") != message) save(out, row.put("message", message))
                }
            }
        }
    }
}

class ExcerptVaultJob : JobService() {
    private var work: Job? = null
    override fun onStartJob(params: JobParameters): Boolean {
        work = CoroutineScope(Dispatchers.Main).launch {
            val gateway = EngineGateway(applicationContext)
            var retry = false
            try {
                val ready = gateway.connect() as? EngineState.Ready
                if (ready == null) retry = true else ExcerptVault.sync(applicationContext, gateway, ready.endpoint.port)
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { retry = true }
            finally { gateway.close(); if (isActive) jobFinished(params, retry) }
        }
        return true
    }
    override fun onStopJob(params: JobParameters): Boolean { work?.cancel(); return true }
    override fun onDestroy() { work?.cancel(); super.onDestroy() }
}
