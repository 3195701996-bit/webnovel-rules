package com.webnovel.mobile

import android.app.job.JobScheduler
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Color
import android.net.Uri
import android.system.Os
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import android.os.Build
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import java.io.File
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** Dedicated emulator; the host runs the persisted periodic job between these two phases. */
class AutoBackupDeviceTest {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".backup083qa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderBackup083")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ins get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = ins.targetContext
    private val dir get() = Backup.dataDir(ctx)
    private val progress get() = File(dir, "book_progress.json")
    private val shelves get() = File(dir, "personal_shelves.json")
    private fun state() = runBlocking { AutoBackups.state(ctx) }
    private fun await(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(40_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(m)[0]
    }
    private fun click(text: String) = await(hasText(text) and hasClickAction() and isEnabled()).performScrollTo().performClick()
    private fun open() {
        await(hasText("设置") and hasClickAction()).performClick()
        click("备份与恢复")
        click("自动备份")
        await(hasText("保存备份计划"))
    }
    private fun chooseFolder() {
        click("选择备份目录")
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        fun under(n: android.view.accessibility.AccessibilityNodeInfo, id: String) =
            generateSequence(n) { it.parent }.any { it.viewIdResourceName?.substringAfterLast('/') == id }
        ui.pickDocumentNode { it.text?.toString() in setOf(Build.MODEL, "Internal storage", "内部存储空间") && under(it,"roots_list") }
        ui.pickDocumentNode { it.text?.toString() == "Documents" && under(it,"dir_list") }
        ui.pickDocumentNode { it.text?.toString() == "ReaderBackup083" && under(it,"dir_list") }
        ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("use this folder", "使用此文件夹") }
        ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("allow","允许") }
    }

    private fun setEdition(group: String, pct: Int) {
        val data = JSONObject(shelves.readText())
        val groups = data.getJSONObject("groups")
        groups.getJSONObject(groups.keys().asSequence().single { it != "later" }).put("name", group)
        shelves.writeText(data.toString())
        val stats = JSONObject(progress.readText())
        stats.getJSONObject(stats.keys().next()).put("pct", pct)
        progress.writeText(stats.toString())
    }

    private fun proveLive(group: String, pct: Int) {
        val gateway = EngineGateway(ctx)
        try {
            val ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
            val result = runBlocking { gateway.httpText(ep.port, "/api/shelves") }
            assertTrue(result.body, result.ok && JSONObject(result.body).getJSONArray("groups").let { rows ->
                (0 until rows.length()).any { rows.getJSONObject(it).getString("name") == group }
            })
            val stats = JSONObject(progress.readText())
            val key = stats.keys().asSequence().single()
            val r = runBlocking { gateway.httpText(ep.port, bookPath(key, "/progress")) }
            assertTrue(r.body, r.ok)
            val row = JSONObject(r.body)
            assertFalse(row.getBoolean("needs_selection"))
            assertEquals(1, row.getInt("idx"))
            val chapter = runBlocking { gateway.httpText(ep.port, bookPath(key, "/chapter/1?chapter_url=" + Uri.encode(row.getString("chapter_url")))) }
            assertTrue(chapter.body, chapter.ok && JSONObject(chapter.body).getString("content").contains("沿岸测量"))
            assertEquals("第1章 航路", row.getString("name"))
            assertEquals(pct, row.getInt("pct"))
        } finally { gateway.close() }
    }

    /** This case runs on its own fresh ReaderBackup083 AVD with Wi-Fi and mobile data disabled. */
    @Test fun restorePreservesUnchangedCoverAndReopensDownloadedPages() {
        assertEquals("1", Shell.run("settings get global airplane_mode_on").trim())
        fun image(name: String, color: Int): File {
            val file = File(ctx.cacheDir, "$name.png")
            val bitmap = Bitmap.createBitmap(120, 180, Bitmap.Config.ARGB_8888)
            bitmap.eraseColor(color)
            file.outputStream().use { assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)) }
            bitmap.recycle()
            return file
        }
        val panel = image("survey-panel", Color.BLUE)
        val cover = image("survey-cover", Color.GREEN)
        val edited = image("revised-cover", Color.RED)
        val book = File(ctx.cacheDir, "survey.cbz")
        ZipOutputStream(book.outputStream()).use { zip ->
            zip.putNextEntry(ZipEntry("测线/1.png"))
            panel.inputStream().use { it.copyTo(zip) }
            zip.closeEntry()
        }
        val gateway = EngineGateway(ctx)
        try {
            val key = runBlocking {
                val ep = (gateway.connect() as EngineState.Ready).endpoint
                uploadDocument(ctx, ep, Uri.fromFile(book), "/api/manga/import?filename=survey.cbz").getString("key")
            }
            fun setCover(file: File, revision: Long) = runBlocking {
                val ep = (gateway.connect() as EngineState.Ready).endpoint
                val reply = saveMangaMetadata(ctx.contentResolver, ep, mangaPath("local_cbz", key) + "/personal-metadata",
                    revision, "", "", Uri.fromFile(file), false)
                assertTrue(reply.body, reply.ok)
            }
            setCover(cover, 0)
            val personal = File(dir, personalMetadataPath("local_cbz", key))
            val originalRecord = personal.readBytes()
            val inode = Os.stat(personal.path).st_ino
            val modified = personal.lastModified()
            val before = File(dir, "manga/downloads/local_cbz/$key")
            fun digest(file: File) = MessageDigest.getInstance("SHA-256").digest(file.readBytes())
                .joinToString("") { "%02x".format(it) }
            fun media() = before.walk().filter { it.isFile && it.extension in setOf("png", "cbz") }
                .associate { file -> file.relativeTo(before).path to
                    Triple(Os.stat(file.path).st_ino, file.lastModified(), digest(file)) }
            val snapshot = media()
            assertEquals(digest(book), snapshot.getValue("original.cbz").third)
            assertTrue(snapshot.filterKeys { "/" in it }.values.any { it.third == digest(panel) })
            open()
            Shell.run("mkdir -p /sdcard/Documents/ReaderBackup083")
            chooseFolder()
            click("保存备份计划")
            await(hasText("备份计划已保存"))
            click("立即备份到已保存目录")
            ui.waitUntil(40_000) { state().points.size == 1 }
            val lastGood = state().points.single()
            ctx.contentResolver.releasePersistableUriPermission(Uri.parse(state().tree),
                Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
            click("立即备份到已保存目录")
            await(hasText("备份目录授权已失效", substring = true))
            assertEquals(lastGood, state().points.single())
            fun restore() {
                await(hasTestTag("backup_point_0")).performScrollTo().performClick()
                click("确认恢复这些数据")
                await(hasText("恢复完成：写入", substring = true))
                assertArrayEquals(originalRecord, personal.readBytes())
                assertEquals(snapshot, media())
            }
            restore()
            assertEquals("相同封面原位保留", inode, Os.stat(personal.path).st_ino)
            assertEquals(modified, personal.lastModified())
            setCover(edited, 1)
            assertFalse(originalRecord.contentEquals(personal.readBytes()))
            restore()

            click("← 返回备份与恢复")
            await(hasText("← 返回") and hasClickAction()).performClick()
            ui.openCachedShelf()
            val card = hasTestTag("manga_cached:local_cbz:$key")
            await(hasTestTag("shelf_cached_list")).performScrollToNode(card)
            await(card).performClick()
            fun artwork(surface: SemanticsMatcher, expected: Int) {
                val node = await(surface)
                ui.waitUntil(25_000) {
                    val pixels = node.captureToImage().toPixelMap()
                    pixels[pixels.width / 2, pixels.height / 2].toArgb() == expected
                }
            }
            artwork(hasTestTag("open_full_cover"), Color.GREEN)
            val reader = hasTestTag("manga_read_primary")
            await(hasTestTag("manga_detail_list")).performScrollToNode(reader)
            await(reader).performClick()
            artwork(hasContentDescription("第 1 页"), Color.BLUE)
        } finally { gateway.close() }
    }

    @Test fun chooseTreePrepareAndRotate() {
        // Desktop-created format 1 fixture: read through Android's actual parser and restore transaction.
        open()
        val cross = File(ctx.cacheDir, "desktop-v1.zip")
        ins.context.assets.open("backup083/desktop-v1.zip").use { src -> cross.outputStream().use { src.copyTo(it) } }
        val sha = MessageDigest.getInstance("SHA-256").digest(cross.readBytes()).joinToString("") { "%02x".format(it) }
        assertEquals("f289bf1d7ddf8226efe5e095877d14b7757645c345470dfffa2b8ca0c697ae06", sha)
        val uri = Uri.fromFile(cross)
        val inspected = runBlocking { Backup.preview(ctx, uri) }
        assertEquals(setOf("book_progress.json","personal_shelves.json","sources/chart.json"), inspected.entries.toSet())
        assertTrue(inspected.samples.any { "海图书架" in it } && inspected.samples.any { "37%" in it })
        val engine = EngineGateway(ctx)
        try { runBlocking {
            val ep = (engine.connect() as EngineState.Ready).endpoint
            val novel = engine.httpPost(ep.port, "/api/books/import?filename=" + Uri.encode("航路.txt"),
                "第1章 航路\n沿岸测量。\n第2章 泊位\n测量水深。")
            assertTrue(novel.body, novel.ok)
            restoreFromVerifiedArchive(ctx, engine, uri)
        } }
        finally { engine.close() }
        proveLive("海图书架", 37)

        Shell.run("mkdir -p /sdcard/Documents/ReaderBackup083")
        Shell.run("touch /sdcard/Documents/ReaderBackup083/reader-unmanaged.zip")
        chooseFolder()
        click("启用定时备份")
        click("每周")
        click("减少")
        click("保存备份计划")
        await(hasText("备份计划已保存"))
        assertEquals(7, state().days)
        val scheduler = ctx.getSystemService(JobScheduler::class.java)
        assertTrue(scheduler.getPendingJob(AutoBackups.JOB)?.isPersisted == true)
        click("每天")
        click("保存备份计划")
        ui.waitUntil(10_000) { scheduler.getPendingJob(AutoBackups.JOB)?.intervalMillis == 86_400_000L }
        click("立即备份到已保存目录")
        ui.waitUntil(40_000) { state().points.size == 1 }
        File(ctx.cacheDir,"first-point").writeText(state().points.first().doc)
        setEdition("沿海书架", 52)
        click("立即备份到已保存目录")
        ui.waitUntil(40_000) { state().points.size == 2 }
        setEdition("灯塔书架", 64)
        File(ctx.cacheDir,"before-cold").writeText(state().points.first().id)
    }

    @Test fun previewAndRecoverAfterLoss() {
        open()
        val good = state()
        assertTrue(good.enabled && good.keep == 2 && good.points.size == 2)
        assertNotEquals(File(ctx.cacheDir, "before-cold").readText(), good.points.first().id)
        val retired = Uri.parse(File(ctx.cacheDir,"first-point").readText())
        assertTrue(runCatching { ctx.contentResolver.openInputStream(retired)?.use { it.read() } }.getOrNull() == null)
        assertTrue(Shell.run("ls /sdcard/Documents/ReaderBackup083/reader-unmanaged.zip").contains("reader-unmanaged.zip"))
        val previous = runBlocking { AutoBackups.withPoint(ctx, good.points.last().id) { Backup.preview(ctx, it) } }
        assertTrue(previous.samples.any { "沿海书架" in it } && previous.samples.any { "52%" in it })
        val export = File(ctx.cacheDir, "android-083-v1.zip")
        runBlocking { AutoBackups.withPoint(ctx, good.points.first().id) { uri ->
            ctx.contentResolver.openInputStream(uri)!!.use { src -> export.outputStream().use { src.copyTo(it) } }
        } }
        // Fail validation of a newly staged archive before publication.
        val sourceGroups = File(dir, "source_groups.json")
        sourceGroups.writeText("{broken")
        click("立即备份到已保存目录")
        await(hasText("备份未完成", substring = true))
        assertEquals(good.points, state().points)
        sourceGroups.delete()
        val tree = Uri.parse(good.tree)
        ctx.contentResolver.releasePersistableUriPermission(tree,
            Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_GRANT_WRITE_URI_PERMISSION)
        assertFalse(AutoBackups.granted(ctx,good.tree))
        click("立即备份到已保存目录")
        await(hasText("备份未完成 · 备份目录授权已失效", substring = true))
        assertEquals(good.points, state().points)
        setEdition("恢复前书架", 9)
        await(hasTestTag("backup_point_0")).performScrollTo().performClick()
        await(hasText("灯塔书架", substring = true))
        await(hasText("第1章 航路 · 64%", substring = true))
        proveLive("恢复前书架", 9)
        click("确认恢复这些数据")
        await(hasText("恢复完成：写入", substring = true))
        proveLive("灯塔书架", 64)
        click("启用定时备份")
        click("保存备份计划")
        ui.waitUntil(10_000) { ctx.getSystemService(JobScheduler::class.java).getPendingJob(AutoBackups.JOB) == null }
    }
}
