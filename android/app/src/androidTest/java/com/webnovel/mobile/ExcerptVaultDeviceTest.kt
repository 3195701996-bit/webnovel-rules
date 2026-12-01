package com.webnovel.mobile

import android.app.job.JobScheduler
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.DocumentsContract as Docs
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID

class ExcerptVaultDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = inst.targetContext
    private val fixture get() = ctx.getSharedPreferences("vault-test-only", 0)
    private val engine by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private val prefix = "\uFEFF我自己的题记 😀\r\n"
    private val suffix = "\r\n\r\n## 手记\r\n保留空格  \r\n"
    private val thought = "仅自己可见的想法"
    private val quote = "日落后第十四次测深𠀀"

    @Before fun isolated() {
        Assume.assumeTrue(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.boot.qemu.avd_name").trim() == "Vault094_API35")
        ep = runBlocking { (engine.connect() as EngineState.Ready).endpoint }
    }
    @After fun close() { engine.close() }
    private fun waitFor(label: String, check: () -> Boolean) = ui.waitUntil(label, 25_000, check)
    private fun find(m: SemanticsMatcher): SemanticsNodeInteraction {
        waitFor(m.description) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun label(s: String) = find(hasText(s) and isEnabled() and hasClickAction()).performClick()
    private fun vaultButton(s: String) {
        val match = hasTestTag(s) and isEnabled()
        find(hasTestTag("vault_list")).performScrollToNode(hasTestTag(s))
        find(match).performClick()
    }
    private fun chooseFolder(name: String) {
        vaultButton("vault_choose")
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        fun under(n: AccessibilityNodeInfo, id: String) = generateSequence(n) { it.parent }
            .any { it.viewIdResourceName?.substringAfterLast('/') == id }
        ui.pickDocumentNode { it.text?.toString() in setOf(Build.MODEL, "Internal storage", "内部存储空间") && under(it, "roots_list") }
        ui.pickDocumentNode { it.text?.toString() == "Documents" && under(it, "dir_list") }
        ui.pickDocumentNode { it.text?.toString() == name && under(it, "dir_list") }
        ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("use this folder", "使用此文件夹") }
        ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("allow", "允许") }
        waitFor("系统读写授权持久化") { ctx.contentResolver.persistedUriPermissions.any {
            it.isReadPermission && it.isWritePermission && Docs.getTreeDocumentId(it.uri).endsWith("/$name")
        } }
    }
    private fun import(name: String, edition: String): String {
        val tmp = File.createTempFile("vault", ".txt", ctx.cacheDir)
        try {
            tmp.bufferedWriter().use { writer ->
                for (ch in listOf("第一章 出港", "第二章 海湾")) {
                    writer.appendLine(ch)
                    repeat(42) { i -> writer.appendLine("$edition · $ch · 记录 $i。" + if (i == 13) quote else "风力正常。") }
                }
            }
            tmp.appendText("样本编号 $name\n")
            return runBlocking { uploadDocument(ctx, ep, Uri.fromFile(tmp), "/api/books/import?filename=" + Uri.encode("$name.txt")).getString("key") }
        } finally { tmp.delete() }
    }
    private fun seed(key: String, paragraph: Int, str: String): BookAnnotation = runBlocking {
        val api = AnnotationApi(engine, ep.port, key)
        val ch = requireNotNull(EngineData.chapter(engine.httpText(ep.port, bookPath(key, "/chapter/2")).body))
        val line = ch.paragraphs[paragraph]
        val a = line.codePointCount(0, line.indexOf(str))
        api.create(ch, NoteRange(NoteEdge(paragraph, a), NoteEdge(paragraph, a + str.codePointCount(0, str.length)), str),
            AnnotationColor.Blue, thought)
        api.list().single { it.range.quote == str }
    }
    private fun files(tree: Uri): Map<String, Uri> {
        val children = Docs.buildChildDocumentsUriUsingTree(tree, Docs.getTreeDocumentId(tree))
        return checkNotNull(ctx.contentResolver.query(children, arrayOf(Docs.Document.COLUMN_DISPLAY_NAME, Docs.Document.COLUMN_DOCUMENT_ID),
            null, null, null)).use { rows -> buildMap {
            while (rows.moveToNext()) {
                assertFalse(containsKey(rows.getString(0)))
                put(rows.getString(0), Docs.buildDocumentUriUsingTree(tree, rows.getString(1)))
            }
        } }
    }
    private fun read(uri: Uri) = ctx.contentResolver.openInputStream(uri)!!.use { it.readBytes().toString(Charsets.UTF_8) }
    private fun write(uri: Uri, s: String) { ctx.contentResolver.openOutputStream(uri, "wt")!!.use { it.write(s.toByteArray()) } }
    private fun changed(key: String, id: String, color: AnnotationColor, note: String) = runBlocking {
        val api = AnnotationApi(engine, ep.port, key)
        api.update(api.topicMark(id), color, note)
        api.topicMark(id).revision
    }
    private fun acknowledged(key: String, id: String) = runBlocking { ExcerptVault.statuses(ctx, key).single { it.id == id } }
    private fun status(key: String, id: String) = runBlocking { ExcerptVault.statuses(ctx, key).firstOrNull { it.id == id }?.message.orEmpty() }
    private fun notes() {
        label("书签/查找")
        label("本书笔记")
        find(hasTestTag("vault_entry") and isEnabled()).performClick()
        find(hasTestTag("vault_list"))
    }

    @Test fun selectRealTreeEditConflictRegrantAndOpenExactPassage() {
        val run = UUID.randomUUID().toString().take(8)
        val title = "潮表-$run"
        val key = import(title, "原版")
        val other = seed(key, 6, "记录 6")
        val note = seed(key, 13, quote)
        val folder = "Vault094-$run"
        Shell.run("mkdir -p /sdcard/Documents/$folder")
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(title)
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        notes()
        chooseFolder(folder)
        vaultButton("vault_start_" + note.id)
        val tree = Uri.parse(ExcerptVault.tree(ctx))
        val token = vaultToken(key, note.id)
        val file = "webnovel-$token.md"
        waitFor("首次回读已确认") { status(key, note.id) == "已核对投递文件" }
        val original = read(files(tree).getValue(file))
        assertTrue(original.contains(quote))
        assertFalse(original.contains(thought))
        assertEquals(setOf(file), files(tree).keys)
        assertFalse(original.contains(other.range.quote))
        write(files(tree).getValue(file), prefix + original.trimEnd('\n') + suffix)
        vaultButton("vault_notes_" + note.id)
        vaultButton("vault_start_" + note.id)
        waitFor("显式勾选后写入个人想法") { acknowledged(key, note.id).confirmedNotes }
        assertTrue(read(files(tree).getValue(file)).contains(thought))
        val revision = changed(key, note.id, AnnotationColor.Rose, "修改后的想法")
        waitFor("持续投递自动采用新修订") { acknowledged(key, note.id).revision == revision }
        assertEquals("已核对投递文件", status(key, note.id))
        val valid = read(files(tree).getValue(file))
        assertTrue(valid.startsWith(prefix) && valid.endsWith(suffix))
        assertEquals(setOf(file), files(tree).keys)

        val altered = valid.replace("修改后的想法", "用户直接编辑了受管块")
        write(files(tree).getValue(file), altered)
        val latest = changed(key, note.id, AnnotationColor.Green, "另一版想法")
        waitFor("受管块冲突可见") { status(key, note.id).contains("受管块") }
        assertEquals(altered, read(files(tree).getValue(file)))
        write(files(tree).getValue(file), valid)
        ctx.contentResolver.releasePersistableUriPermission(tree, Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        vaultButton("vault_retry")
        waitFor("授权失效可见") { status(key, note.id).contains("授权") }
        chooseFolder(folder)
        waitFor("重授权后回读同一文件") { acknowledged(key, note.id).revision == latest }
        val final = read(files(tree).getValue(file))
        assertTrue(final.contains("另一版想法"))
        assertTrue(final.startsWith(prefix) && final.endsWith(suffix))
        val link = Regex("\\[回到原文]\\(<([^>]+)>\\)").find(final)!!.groupValues[1]
        assertEquals(vaultLink(key, note.id).toString(), link)
        vaultButton("vault_stop_" + note.id)
        waitFor("停止投递") { !acknowledged(key, note.id).enabled }
        val paused = changed(key, note.id, AnnotationColor.Rose, "暂停期间修改")
        runBlocking { AnnotationApi(engine, ep.port, key).syncVault(ctx) }
        assertEquals(final, read(files(tree).getValue(file)))
        vaultButton("vault_start_" + note.id)
        waitFor("重启投递后追上源修订") { acknowledged(key, note.id).revision == paused }
        val secondKey = import(title, "异版")
        val twin = seed(secondKey, 13, quote)
        assertNotEquals(vaultToken(secondKey, twin.id), token)
        val open = Intent(Intent.ACTION_VIEW, Uri.parse(link)).addCategory(Intent.CATEGORY_BROWSABLE).setPackage(ctx.packageName)
        assertNotNull(open.resolveActivity(ctx.packageManager))
        ui.activityRule.scenario.onActivity { it.startActivity(open) }
        find(hasText("原版 · 第二章 海湾 · 记录 13。$quote") and hasAnyAncestor(hasTestTag("novel_chapter_body"))).assertIsDisplayed()
        assertTrue(ctx.getSystemService(JobScheduler::class.java).getPendingJob(94001)?.isPersisted == true)
        val evidence = File(ctx.getExternalFilesDir(null), "vault094").apply { mkdirs() }
        File(evidence, "readback.md").writeText(read(files(tree).getValue(file)))
        File(evidence, "target.txt").writeText("/sdcard/Documents/$folder/$file")
        assertTrue(fixture.edit().putString("tree", tree.toString()).putString("key", key).putString("id", note.id)
            .putString("file", file).commit())
    }

    @Test fun externalEditWhileReaderIsClosedAwaitsScheduledDelivery() {
        Assume.assumeTrue(InstrumentationRegistry.getArguments().getString("vaultRestart") == "true")
        val tree = Uri.parse(fixture.getString("tree", null)!!)
        val key = fixture.getString("key", null)!!
        val id = fixture.getString("id", null)!!
        val file = fixture.getString("file", null)!!
        waitFor("普通启动恢复持久周期任务") { ctx.getSystemService(JobScheduler::class.java).getPendingJob(94001) != null }
        ui.activityRule.scenario.close()
        runBlocking {
            val api = AnnotationApi(engine, ep.port, key)
            val mark = api.topicMark(id)
            val body = org.json.JSONObject().put("revision", mark.revision).put("note", "来自另一端的校订").put("color", "green")
            engine.httpPost(ep.port, bookPath(key, "/annotations/" + Uri.encode(id)), body.toString()).parsed()
        }
        assertFalse(read(files(tree).getValue(file)).contains("来自另一端的校订"))
    }

    @Test fun afterProcessRestartKeepGrantAndUserTextWhenSourceDisappears() {
        Assume.assumeTrue(InstrumentationRegistry.getArguments().getString("vaultRestart") == "true")
        val tree = Uri.parse(fixture.getString("tree", null)!!)
        val key = fixture.getString("key", null)!!
        val id = fixture.getString("id", null)!!
        val file = fixture.getString("file", null)!!
        assertTrue(ctx.contentResolver.persistedUriPermissions.any { it.uri == tree && it.isReadPermission && it.isWritePermission })
        val api = AnnotationApi(engine, ep.port, key)
        val original = read(files(tree).getValue(file))
        assertTrue(original.startsWith(prefix) && original.endsWith(suffix))
        assertTrue(original.contains("来自另一端的校订"))
        val sink = VaultTree(ctx, tree)
        val token = vaultToken(key, id)
        val block = VaultBlock(token)
        val replace = block.range(original)
        val prior = original.substring(replace)
        val altered = prior.replace("来自另一端的校订", "中断回读")
        val plan = sink.plan(original, files(tree).getValue(file), original.replaceRange(replace, altered), "receipt", altered)
            .put("oldDigest", vaultHash(prior))
        var interrupted = false
        try { sink.apply(file, plan) { throw java.io.IOException("模拟进程在第二次改名之前退出") } }
        catch (e: java.io.IOException) { interrupted = true }
        assertTrue(interrupted)
        assertTrue(files(tree).keys.any { it.endsWith("-old.md") })
        assertTrue(sink.cancel(file, plan))
        assertEquals(original, read(files(tree).getValue(file)))
        assertEquals(setOf(file), files(tree).keys)
        runBlocking {
            api.delete(api.topicMark(id))
            api.syncVault(ctx)
        }
        assertTrue(status(key, id).contains("缺失"))
        assertEquals(original, read(files(tree).getValue(file)))
        val book = File(OfflineStore.runtimeDir(ctx), "books/$key")
        val removed = File(ctx.cacheDir, "vault-removed-" + UUID.randomUUID())
        assertTrue(book.renameTo(removed))
        try {
            ui.openCachedShelf()
            label("收藏")
            label("摘录主题")
            label("Obsidian 投递记录")
            find(hasTestTag("vault_history_$key")).performClick()
            vaultButton("vault_remove_$id")
            label("取消")
            assertEquals(original, read(files(tree).getValue(file)))
            vaultButton("vault_remove_$id")
            label("确认移除投递块")
            waitFor("移除经回读确认") { !acknowledged(key, id).delivered }
        } finally { assertTrue(removed.renameTo(book)) }
        assertEquals(prefix + suffix, read(files(tree).getValue(file)))
        assertEquals(setOf(file), files(tree).keys)
        ui.activityRule.scenario.onActivity {
            it.startActivity(Intent(Intent.ACTION_VIEW, vaultLink(key, id)).setPackage(ctx.packageName))
        }
        find(hasText("原书或摘录暂不可用", substring = true)).assertIsDisplayed()
        ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
    }
}
