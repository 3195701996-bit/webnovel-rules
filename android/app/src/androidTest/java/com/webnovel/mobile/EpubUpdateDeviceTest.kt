package com.webnovel.mobile

import android.graphics.Bitmap
import android.net.Uri
import android.provider.DocumentsContract
import android.os.FileObserver
import java.security.MessageDigest
import android.os.Build
import android.os.ParcelFileDescriptor
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID
import java.util.zip.ZipInputStream
import java.util.zip.CRC32
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

class EpubUpdateDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ins get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = ins.targetContext
    private val automation get() = ins.uiAutomation
    private val arguments get() = InstrumentationRegistry.getArguments()
    private val crashPhase get() = arguments.getString("epubCrash")
    private val id = arguments.getString("epubRun")?.takeIf { it.matches(Regex("[a-z0-9]{8}")) }
        ?: UUID.randomUUID().toString().take(8)
    private val folder = "Epub070-$id"
    private val base = "/sdcard/Documents/$folder"
    private val name = "Harbor.epub"
    private val book by lazy { SelfTestBook("epub070-$id","港湾记录-$id") }
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private lateinit var original: ByteArray
    private val dir get() = File(OfflineStore.runtimeDir(ctx),"books/${book.bookKey}")
    private fun cache(id: String) = File(dir, OfflineStore.cacheKeyOf("urn:harbor:$id") + ".cache")
    private val names = mapOf("a" to "同名观测", "b" to "同名观测", "c" to "旧船票", "d" to "新航标")
    private fun catalog(vararg ids: String, author: String = "观测员") {
        val file = File(dir,"_state.json")
        val state = JSONObject(file.readText())
        state.getJSONObject("book").put("author", author)
        val rows = JSONArray()
        val completed = JSONArray()
        for (id in ids) {
            rows.put(JSONObject().put("url", "urn:harbor:$id").put("name", names.getValue(id)))
            completed.put("urn:harbor:$id")
        }
        file.writeText(state.put("chapters",rows).put("completed",completed).toString())
    }

    private fun write(bytes: ByteArray, filename: String = name) {
        val pipe = automation.executeShellCommandRw("dd of=$base/$filename")
        ParcelFileDescriptor.AutoCloseOutputStream(pipe[1]).use { it.write(bytes) }
        ParcelFileDescriptor.AutoCloseInputStream(pipe[0]).use { it.readBytes() }
        assertArrayEquals(bytes, read(filename))
    }
    private fun read(filename: String): ByteArray =
        ParcelFileDescriptor.AutoCloseInputStream(automation.executeShellCommand("cat $base/$filename")).use { it.readBytes() }
    private fun files() = Shell.run("ls -1 $base").lineSequence().filter(String::isNotBlank).toList()

    @Before fun setup() {
        Assume.assumeTrue(Shell.run("getprop ro.kernel.qemu").trim() == "1" && ctx.packageName.endsWith(".inboxqa"))
        if (crashPhase in setOf("recover","managedrecover")) {
            ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
            original = File(ctx.cacheDir, "original-$id.bin").readBytes()
            if (crashPhase == "recover") assertArrayEquals(original,read(name))
            openUpdate()
            return
        }
        book.create()
        for (id in names.keys) cache(id).writeText("港湾记录 $id：第一个版本中的潮位与雨声。")
        catalog("a","b","c")
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val options = "clean=1&omit_promotions=0&vertical=0"
        val revision = runBlocking {
            val r = gateway.httpText(ep.port, bookPath(book.bookKey, "/epub/preview?$options"))
            assertEquals(200,r.code)
            JSONObject(r.body).getString("revision")
        }
        val path = bookPath(book.bookKey,"/epub?$options&revision=$revision")
        val c = URL("http://127.0.0.1:${ep.port}$path").openConnection() as HttpURLConnection
        try {
            c.setRequestProperty("X-Mobile-Token",ep.token)
            assertEquals(200,c.responseCode)
            original = c.inputStream.use { it.readBytes() }
        } finally { c.disconnect() }
        Shell.run("mkdir -p $base")
        write(original)
        openUpdate()
    }
    private fun openUpdate() {
        ui.activityRule.scenario.recreate()
        ui.openCachedNovel(book.title)
        ui.novelTool(hasTestTag("reader_edition_button")).performClick()
        wait(hasTestTag("reader_edition_format_epub")).performClick()
        tag("reader_edition_preview_list").performScrollToNode(hasTestTag("epub_update_entry"))
        tag("epub_update_entry").performClick()
    }
    @After fun cleanup() {
        if (!::ep.isInitialized) return
        ui.runOnUiThread {
            androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry.getInstance()
                .getActivitiesInStage(androidx.test.runner.lifecycle.Stage.RESUMED)
                .filterIsInstance<EpubUpdateActivity>().forEach { it.finish() }
        }
        ui.activityRule.scenario.close()
        gateway.close()
        book.cleanupFixtureOnly()
        File(ctx.cacheDir, "original-$id.bin").delete()
        File(ctx.cacheDir, "managed-$id.txt").let { file ->
            if (file.exists()) {
                val store = ManagedEpubs(ctx)
                val row = file.readText()
                runCatching { store.delete(row) }
                runCatching { store.delete(ManagedEpubs.PREVIOUS + row) }
                file.delete()
            }
        }
        Shell.run("rm -r $base")
    }
    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description,25_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun tag(t: String) = wait(hasTestTag(t))
    private fun tap(label: String) = wait(hasText(label) and hasClickAction()).performClick()
    private fun waitPicker() = ui.waitUntil("系统文件选择器", 15_000) {
        automation.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true
    }
    private fun cancelPicker() {
        waitPicker()
        repeat(6) {
            automation.waitForIdle(350,5000)
            if (automation.rootInActiveWindow?.packageName?.toString() == ctx.packageName) return
            Shell.run("input keyevent KEYCODE_BACK")
            android.os.SystemClock.sleep(250)
        }
        error("未返回更新页")
    }
    private fun navigateFolder() {
        waitPicker()
        val inFolder = automation.rootInActiveWindow?.findAccessibilityNodeInfosByText(folder).orEmpty().any { n ->
            n.text?.toString() == folder && generateSequence(n) { it.parent }.any {
                it.viewIdResourceName?.substringAfterLast('/') in setOf("dir_path","toolbar","breadcrumb")
            }
        }
        if (inFolder) return
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
        fun under(node: android.view.accessibility.AccessibilityNodeInfo, id: String) =
            generateSequence(node) { it.parent }.any { it.viewIdResourceName?.substringAfterLast('/') == id }
        ui.pickDocumentNode { it.text?.toString() in setOf(Build.MODEL,"Internal storage","内部存储空间") && under(it,"roots_list") }
        ui.pickDocumentNode { it.text?.toString() == "Documents" && under(it,"dir_list") }
        ui.pickDocumentNode { it.text?.toString() == folder }
    }
    private fun pick(filename: String = name, first: Boolean = true) {
        if (first) tag("epub_update_pick").performClick() else tap("另选原件")
        navigateFolder()
        ui.pickDocumentNode { it.text?.toString() == filename }
    }
    private fun chooseFolder() {
        tag("epub_update_copy").performClick()
        navigateFolder()
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" ||
            it.text?.toString()?.lowercase() in setOf("use this folder","使用此文件夹") }
        ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("allow","允许") }
    }
    private fun changed() {
        cache("b").writeText("修订后的观测员听到了第二声汽笛。")
        catalog("d","b","a",author = "新版观测组")
    }
    private fun report(text: String) {
        tag("epub_update_report").performScrollToNode(hasText(text))
        wait(hasText(text)).assertIsDisplayed()
    }
    private fun shot(label: String) {
        automation.waitForIdle(350,5000)
        val image = automation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null),"epub-${ctx.resources.configuration.screenWidthDp}dp-$label.png")
            .outputStream().use { assertTrue(image.compress(Bitmap.CompressFormat.PNG,100,it)) } }
        finally { image.recycle() }
    }
    private fun members(raw: ByteArray): Map<String,ByteArray> = buildMap {
        ZipInputStream(ByteArrayInputStream(raw)).use { zip ->
            while (true) {
                val entry = zip.nextEntry ?: break
                put(entry.name, zip.readBytes())
            }
        }
    }
    private fun zip(contents: Map<String,ByteArray>): ByteArray {
        val bytes = ByteArrayOutputStream()
        ZipOutputStream(bytes).use { archive -> for ((path,data) in contents) {
            val entry = ZipEntry(path)
            if (path == "mimetype") {
                entry.method = ZipEntry.STORED
                entry.size = data.size.toLong()
                entry.crc = CRC32().also { it.update(data) }.value
            }
            archive.putNextEntry(entry); archive.write(data); archive.closeEntry()
        } }
        return bytes.toByteArray()
    }

    @Test fun actualSafEditionDiffConfirmCancelAndInspectDeliveredHistory() {
        if (crashPhase == "recover") {
            wait(hasText("上次另存中断",substring = true)).assertIsDisplayed()
            wait(hasText("Harbor-更新版-",substring = true)).assertIsDisplayed()
            shot("中断恢复")
            tap("已核对")
            ui.onNodeWithText("上次另存中断",substring = true).assertDoesNotExist()
            assertArrayEquals(original,read(name))
            return
        }
        tag("epub_update_pick").performClick()
        cancelPicker()
        wait(hasText("已取消选择。"))
        pick()
        wait(hasText("当前 EPUB 已是此版本。")).assertIsDisplayed()
        ui.onNodeWithTag("epub_update_confirm").assertDoesNotExist()
        changed()
        tap("重新预览")
        tag("epub_update_confirm")
        report("新增 1 · 修订 1 · 移除 1")
        report("目录顺序有变化"); report("书籍资料有变化")
        report("3 · 旧船票"); report("1 · 新航标"); report("2 · 同名观测")
        shot("变更预览")
        assertEquals(listOf(name), files())
        tag("epub_update_confirm").performClick()
        tag("epub_update_copy").performClick()
        cancelPicker()
        wait(hasText("已取消保存，可重新选择目录。"))
        assertEquals(listOf(name),files())
        if (crashPhase == "arm") {
            File(ctx.cacheDir,"original-$id.bin").writeBytes(original)
            val prefs = ctx.getSharedPreferences("epub_copy_receipts", android.content.Context.MODE_PRIVATE)
            val hook = android.content.SharedPreferences.OnSharedPreferenceChangeListener { store, key ->
                if (key != null && store.getString(key,null)?.contains(book.bookKey) == true) {
                    android.util.Log.i("EpubCrashProof", "Copy journal committed. Killing the QA process during SAF save.")
                    android.os.Process.killProcess(android.os.Process.myPid())
                }
            }
            prefs.registerOnSharedPreferenceChangeListener(hook)
            try { chooseFolder(); java.util.concurrent.CountDownLatch(1).await(15, java.util.concurrent.TimeUnit.SECONDS); error("另存中断未触发") }
            finally { prefs.unregisterOnSharedPreferenceChangeListener(hook) }
        }
        chooseFolder()
        wait(hasText("已保存并校验",substring = true))
        assertArrayEquals(original,read(name))
        val output = read(files().single { it != name })
        val content = members(output)
        assertTrue(content.getValue("EPUB/nav.xhtml").decodeToString().contains("revisions.xhtml"))
        assertTrue(content.getValue("EPUB/package.opf").decodeToString().contains("idref=\"revisions\""))
        val history = content.getValue("EPUB/revisions.xhtml").decodeToString()
        for (word in listOf("新航标","旧船票","同名观测","调整了章节顺序")) assertTrue(word, history.contains(word))
        assertEquals(1, JSONObject(content.getValue("META-INF/webnovel-edition.json").decodeToString()).getJSONArray("history").length())
        assertTrue(content.any { it.key.startsWith("EPUB/chapter") && it.value.decodeToString().contains("第二声汽笛") })
        File(ctx.getExternalFilesDir(null),"更新成品.epub").writeBytes(output)
        shot("成品")
    }

    @Test fun editsToSourceAndLibraryConflictBeforeAnyDestinationWrite() {
        changed(); pick(); tag("epub_update_confirm")
        val external = zip(members(original).toMutableMap().apply { put("outside.txt","第三方编辑".toByteArray()) })
        write(external)
        tag("epub_update_confirm").performClick()
        wait(hasText("原 EPUB 已被修改",substring = true))
        assertEquals(listOf(name),files())
        assertArrayEquals(external,read(name))
        tap("重新预览")
        wait(hasText("HTTP 409",substring = true) or hasText("HTTP 400",substring = true))
        write(original); tap("重新预览"); tag("epub_update_confirm")
        cache("b").writeText("预览完成后书库又收到了新的章节修订。")
        tag("epub_update_confirm").performClick()
        wait(hasText("HTTP 409",substring = true))
        ui.onNodeWithTag("epub_update_copy").assertDoesNotExist()
        tap("重新预览"); tag("epub_update_confirm").performClick()
        tag("epub_update_copy")
        write(external); chooseFolder()
        wait(hasText("原 EPUB 已被修改",substring = true))
        assertEquals(listOf(name),files()); assertArrayEquals(external,read(name))
    }

    @Test fun originalExportIntoManagedSafAndUpdateSameUriWithBackup() {
        val managed = ManagedEpubs(ctx)
        val idFile = File(ctx.cacheDir,"managed-$id.txt")
        fun bytes(uri: Uri) = ctx.contentResolver.openInputStream(uri)!!.use { it.readBytes() }
        if (crashPhase == "managedrecover") {
            val doc = idFile.readText()
            val before = File(ctx.cacheDir,"original-$id.bin").readBytes()
            val current = bytes(managed.uri(doc))
            assertArrayEquals(before, bytes(managed.uri(ManagedEpubs.PREVIOUS + doc)))
            if (!before.contentEquals(current)) {
                val content = members(current)
                assertTrue(content.getValue("EPUB/revisions.xhtml").decodeToString().contains("新航标"))
                assertEquals(1, JSONObject(content.getValue("META-INF/webnovel-edition.json").decodeToString()).getJSONArray("history").length())
            }
            return
        }

        // Use the existing export dialog and the real CREATE_DOCUMENT picker for the first version.
        tap("返回")
        tag("reader_edition_confirm").performClick()
        tap("保存阅读版")
        fun root() {
            waitPicker()
            automation.waitForIdle(350,5000)
            ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots","显示根目录","显示根文件夹") }
            ui.pickDocumentNode { node -> node.text?.toString() == "本应用 EPUB" && generateSequence(node) { it.parent }.any {
                it.viewIdResourceName?.substringAfterLast('/') == "roots_list" } }
        }
        root()
        ui.pickDocumentNode { it.viewIdResourceName == "android:id/button1" || it.text?.toString()?.lowercase() in setOf("save","保存") }
        var doc = ""
        ui.waitUntil("旧导出实际写入托管库",25_000) {
            doc = managed.ids().firstOrNull { managed.label(it).contains(book.title) }.orEmpty()
            doc.isNotEmpty() && runCatching { managed.data(doc).length() > 0 }.getOrDefault(false)
        }
        idFile.writeText(doc)
        val uri = managed.uri(doc)
        val before = bytes(uri)
        File(ctx.cacheDir,"original-$id.bin").writeBytes(before)
        val label = managed.label(doc)
        changed()
        ui.novelTool(hasTestTag("reader_edition_button")).performClick()
        tag("reader_edition_format_epub").performClick()
        tag("reader_edition_preview_list").performScrollToNode(hasTestTag("epub_update_entry"))
        tag("epub_update_entry").performClick()
        tag("epub_update_pick").performClick()
        root()
        ui.pickDocumentNode { it.text?.toString() == label }
        wait(hasText("确认更新原 EPUB") and hasClickAction())
        if (crashPhase == "managedcrash") {
            val observer = object : FileObserver(managed.data(doc).parentFile!!.path, FileObserver.MOVED_TO) {
                override fun onEvent(event: Int, path: String?) {
                    if (path == "previous.epub") {
                        android.util.Log.i("EpubCrashProof","Backup published during atomic replacement. Killing QA process.")
                        android.os.Process.killProcess(android.os.Process.myPid())
                    }
                }
            }
            observer.startWatching()
            try {
                tag("epub_update_confirm").performClick()
                java.util.concurrent.CountDownLatch(1).await(15, java.util.concurrent.TimeUnit.SECONDS)
                error("未观察到原子更新")
            } finally { observer.stopWatching() }
        }
        ctx.contentResolver.openInputStream(uri)!!.use { alreadyOpen ->
            tag("epub_update_confirm").performClick()
            wait(hasText("已更新原文档", substring = true))
            assertArrayEquals(before, alreadyOpen.readBytes())
        }
        val after = bytes(uri)
        assertFalse(before.contentEquals(after))
        assertEquals(doc, DocumentsContract.getDocumentId(uri))
        assertArrayEquals(before, bytes(managed.uri(ManagedEpubs.PREVIOUS + doc)))
        assertTrue(members(after).getValue("EPUB/nav.xhtml").decodeToString().contains("revisions.xhtml"))
        assertTrue(members(after).getValue("EPUB/revisions.xhtml").decodeToString().contains("旧船票"))
        assertTrue(runCatching { ctx.contentResolver.openOutputStream(uri,"wt")!!.close() }.isFailure)
        fun sha(data: ByteArray) = MessageDigest.getInstance("SHA-256").digest(data).joinToString("") { "%02x".format(it) }
        val fixture = File(ctx.cacheDir,"original-$id.bin")
        assertThrows(EpubConflict::class.java) { managed.replace(uri,sha(before),StagedEpub(fixture,sha(before))) }
        assertArrayEquals(after, bytes(uri))
        assertArrayEquals(before,bytes(managed.uri(ManagedEpubs.PREVIOUS + doc)))
        android.util.Log.i("EpubManagedProof", "URI=$uri before=${sha(before)} after=${sha(after)} backup=${sha(bytes(managed.uri(ManagedEpubs.PREVIOUS + doc)))}")
        shot("同文档更新")
        File(ctx.getExternalFilesDir(null),"托管首版.epub").writeBytes(before)
        File(ctx.getExternalFilesDir(null),"托管更新一次.epub").writeBytes(after)
        cache("a").writeText("第二次更新记录了返港日期。")
        tap("完成")
        tag("epub_update_entry").performClick()
        tag("epub_update_pick").performClick()
        root()
        ui.pickDocumentNode { it.text?.toString() == label }
        tag("epub_update_confirm")
        report("原件中的修订记录：1 条")
        tag("epub_update_confirm").performClick()
        wait(hasText("已更新原文档",substring = true))
        val second = bytes(uri)
        val twice = members(second)
        assertEquals(2,JSONObject(twice.getValue("META-INF/webnovel-edition.json").decodeToString()).getJSONArray("history").length())
        assertArrayEquals(after, bytes(managed.uri(ManagedEpubs.PREVIOUS + doc)))
        File(ctx.getExternalFilesDir(null),"托管更新两次.epub").writeBytes(second)
        val competing = managed.createCopy("并发验收.epub",StagedEpub(fixture,sha(before)))
        val rival = File(ctx.cacheDir,"rival-$id.epub")
        val competingId = DocumentsContract.getDocumentId(competing)
        try {
            rival.writeBytes(after)
            val next = StagedEpub(rival,sha(after))
            val attempts = runBlocking {
                val start = CompletableDeferred<Unit>()
                val jobs = List(2) { async(Dispatchers.IO) {
                    start.await()
                    runCatching { managed.replace(competing,sha(before),next) }
                } }
                start.complete(Unit); jobs.awaitAll()
            }
            assertEquals(1,attempts.count { it.isSuccess })
            assertEquals(1,attempts.count { it.exceptionOrNull() is EpubConflict })
            assertArrayEquals(after,bytes(competing))
            managed.delete(competingId)
            assertArrayEquals(before,bytes(managed.uri(ManagedEpubs.PREVIOUS + competingId)))
        } finally {
            rival.delete()
            runCatching { managed.delete(ManagedEpubs.PREVIOUS + competingId) }
            runCatching { managed.delete(competingId) }
        }
    }

    @Test fun legacyPrefixAppendsButRejectsModifiedOldChapter() {
        val legacy = members(original).toMutableMap()
        legacy.remove("META-INF/webnovel-edition.json")
        val old = zip(legacy)
        write(old)
        catalog("a", "b", "c", "d")
        pick()
        tag("epub_update_confirm")
        report("新增 1 · 修订 0 · 移除 0")
        tag("epub_update_confirm").performClick()
        chooseFolder()
        wait(hasText("已保存并校验",substring = true))
        val output = members(read(files().single { it != name }))
        assertTrue(output.getValue("EPUB/revisions.xhtml").decodeToString().contains("新航标"))
        assertArrayEquals(old,read(name))
        tap("完成")
        tag("epub_update_entry").performClick()
        legacy["EPUB/chapter-1.xhtml"] = legacy.getValue("EPUB/chapter-1.xhtml").decodeToString()
            .replace("</p>", "外部修改</p>").toByteArray()
        val edited = zip(legacy)
        write(edited)
        pick()
        wait(hasText("HTTP 409",substring = true))
        assertArrayEquals(edited, read(name))
    }

    @Test fun unrelatedEpubAndCorruptBytesRemainUntouched() {
        val other = zip(mapOf("mimetype" to EPUB_MIME.toByteArray(), "META-INF/container.xml" to "<container/>".toByteArray()))
        write(other); pick()
        wait(hasText("HTTP 400",substring = true))
        assertArrayEquals(other,read(name))
        val damaged = original.copyOf(91)
        write(damaged); tap("重新预览")
        wait(hasText("HTTP 400",substring = true))
        assertArrayEquals(damaged,read(name)); assertEquals(listOf(name),files())

        write(original)
        val metadata = File(dir,"_state.json")
        val state = JSONObject(metadata.readText())
        state.getJSONObject("book").put("source_uid","another-source")
        metadata.writeText(state.toString())
        tap("重新预览")
        wait(hasText("HTTP 409",substring = true))
        assertArrayEquals(original,read(name))
        Shell.run("truncate -s 134217729 $base/$name")
        tap("重新预览")
        wait(hasText("128 MiB",substring = true))
        assertEquals("134217729", Shell.run("stat -c %s $base/$name").trim())
        assertEquals(listOf(name),files())
    }
}
