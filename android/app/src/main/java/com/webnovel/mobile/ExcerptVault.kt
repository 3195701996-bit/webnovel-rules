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
import java.util.UUID
import java.util.concurrent.TimeUnit

internal data class VaultStatus(val id: String, val label: String, val enabled: Boolean, val notes: Boolean,
                                val delivered: Boolean, val revision: String, val confirmedNotes: Boolean, val message: String, val filename: String)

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
                it.optString("digest").isNotEmpty(), it.optString("revision"), it.optBoolean("confirmedNotes"), it.optString("message"), it.optString("filename"))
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
                if (!enabled || notes != row.optBoolean("notes")) row.remove("merge")
                if (!enabled || plan != null && plan.getBoolean("notes") != notes) plan?.put("cancelled", true)
                row.put("label", label).put("enabled", enabled).put("notes", notes)
                    .put("message", if (enabled) "待投递" else "已停止投递，文件保留。")
                save(out, row)
                schedule(c, rows(c, tree).any { it.optBoolean("enabled") || it.has("pending") })
                sourceChanged()
            }
        }

    private fun name(row: JSONObject, token: String) = row.optString("filename", "webnovel-$token.md")

    private fun finish(tree: VaultTree, record: JSONObject, out: AtomicFile, token: String) {
        val plan = record.optJSONObject("pending") ?: return
        val file = name(record, token)
        if (plan.optBoolean("cancelled") && tree.cancel(file, plan)) {
            record.remove("pending")
            save(out, record)
            return
        }
        val dest = tree.apply(file, plan) { save(out, record) }
        record.put("doc", dest.toString()).put("digest", plan.getString("digest"))
            .put("revision", plan.getString("revision")).put("confirmedNotes", plan.getBoolean("notes"))
        if (plan.has("block")) record.put("base", plan.getString("block")) else record.remove("base")
        if (plan.has("mergeId") && record.optJSONObject("merge")?.optString("nonce") == plan.optString("mergeId"))
            record.remove("merge")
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
        val dest = tree.lookup(name(row, token))
        val prior = row.optString("digest")
        val known = row.optString("doc")
        if (known.isNotEmpty()) check(dest?.toString() == known) { "已投递文件已移动或被替换，请核对目录。" }
        else check(dest == null) { "目录已有同名文件，未接管该文件。" }
        val old = dest?.let(tree::read)
        val intent = if (remove) null else row.optJSONObject("merge")
        val accepted = intent?.getString("disk") ?: prior
        val range = if (prior.isNotEmpty()) {
            checkNotNull(old)
            block.range(old).also { check(vaultHash(old.substring(it)) == accepted) { "受管块已被编辑，请恢复标记和原块后重试。" } }
        } else null
        val notes = row.optBoolean("notes")
        var current = mark
        if (intent != null) {
            check(notes == intent.getBoolean("notes")) { "想法选项已变，请重新对照。" }
            val applied = api.vaultMerge(id, intent.getString("revision"), intent.getJSONObject("fields"), notes)
            if (intent.optString("applied") != applied) { intent.put("applied", applied); save(out, row) }
            if (current?.revision != applied) current = api.topicMark(id)
            check(current.revision == applied) { "批注在合并后已变，请重新对照。" }
        }
        if (!remove && intent == null && row.has("base") && range != null &&
            row.optString("revision") == current?.revision && row.optBoolean("confirmedNotes") == notes) return
        val replacement = if (remove) "" else {
            block.make(api.export(mapOf(id to requireNotNull(current).revision), notes, vaultFields = true).markdown, vaultLink(key, id))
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
        val plan = tree.plan(old, dest, result, current?.revision.orEmpty(), replacement)
            .put("token", token).put("notes", notes).put("block", replacement).put("oldDigest", accepted)
        if (intent != null) plan.put("mergeId", intent.getString("nonce"))
        row.put("pending", plan)
        save(out, row)
        finish(tree, row, out, token)
    }

    suspend fun review(c: Context, api: AnnotationApi, id: String): VaultReview = withContext(Dispatchers.IO) {
        mutex.withLock {
            val grant = tree(c)
            val tree = VaultTree(c, Uri.parse(grant))
            tree.requireGrant()
            val token = vaultToken(api.key, id)
            val row = JSONObject(file(c, grant, token).readFully().toString(Charsets.UTF_8))
            check(row.optBoolean("enabled")) { "请先启用这条摘录。" }
            api.topicMark(id)
            val notes = row.getBoolean("notes")
            val filename = name(row, token)
            val base = row.optString("base")
            val trusted = !row.has("pending") && base.isNotEmpty() && vaultHash(base) == row.optString("digest") &&
                row.optBoolean("confirmedNotes") == notes
            val disk = if (!trusted) null else try {
                val dest = tree.lookup(filename)
                if (dest == null || dest.toString() != row.optString("doc")) null
                else tree.read(dest).let { it.substring(VaultBlock(token).range(it)) }
            } catch (_: java.nio.charset.CharacterCodingException) { null }
              catch (_: IllegalStateException) { null }
            val preview = if (disk != null) api.vaultPreview(id, base, disk, notes)
                else JSONObject().put("copy_only", true).put("reason", if (row.has("pending"))
                    "上次写入还未核对。可返回重新检查，或另存本机摘录并保留原目录文件。"
                else "没有可核对的共同基线或目录块，可另存本机摘录。")
            VaultReview(grant, id, filename, notes, row.optString("digest"), disk?.let(::vaultHash), preview)
        }
    }

    suspend fun accept(c: Context, api: AnnotationApi, review: VaultReview, fields: JSONObject?) = withContext(Dispatchers.IO) {
        mutex.withLock {
            check(tree(c) == review.grant) { "所选目录已变，请重新对照。" }
            val tree = VaultTree(c, Uri.parse(review.grant))
            tree.requireGrant()
            val token = vaultToken(api.key, review.id)
            val out = file(c, review.grant, token)
            val row = JSONObject(out.readFully().toString(Charsets.UTF_8))
            check(row.optBoolean("enabled") && row.optBoolean("notes") == review.notes && name(row, token) == review.filename) {
                "绑定或想法选项已变，请重新对照。"
            }
            if (fields == null) {
                api.topicMark(review.id)
                row.optJSONObject("pending")?.let { plan ->
                    // A visible file can be left exactly as found when the user explicitly
                    // rebinds. If it is between renames, restore it before detaching.
                    if (tree.lookup(review.filename) == null) {
                        plan.put("cancelled", true)
                        save(out, row)
                        finish(tree, row, out, token)
                    }
                    row.remove("pending")
                }
                row.put("filename", "webnovel-$token-${UUID.randomUUID()}.md")
                for (key in listOf("base", "revision", "digest", "doc", "confirmedNotes", "merge")) row.remove(key)
            } else {
                check(!row.has("pending") && !review.data.getBoolean("copy_only") && row.optString("digest") == review.baseline) {
                    "投递记录已变，请重新对照。"
                }
                val dest = tree.lookup(review.filename)
                check(dest != null && dest.toString() == row.optString("doc")) { "文件已移动，请重新对照。" }
                val text = tree.read(dest)
                check(vaultHash(text.substring(VaultBlock(token).range(text))) == review.disk) { "文件在核对后已变，请重新对照。" }
                row.put("merge", JSONObject().put("nonce", UUID.randomUUID().toString()).put("notes", review.notes)
                    .put("fields", fields).put("revision", review.data.getString("revision")).put("disk", review.disk))
            }
            save(out, row.put("message", "等待投递"))
        }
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

    suspend fun sync(c: Context, gateway: EngineGateway, port: Int, only: String? = null,
                     openTree: (Context, Uri) -> VaultTree = ::VaultTree) = withContext(Dispatchers.IO) {
        mutex.withLock {
            val current = tree(c)
            if (current.isEmpty()) return@withLock
            val tree = openTree(c, Uri.parse(current))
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
                    catch (e: Exception) {
                        val saved = row.optJSONObject("merge")?.has("applied") == true
                        (if (saved) "本机字段已保存，目录文件待核对。" else "") + (e.localizedMessage ?: "投递未完成，请重试。")
                    }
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
