package com.webnovel.mobile

import android.content.ComponentName
import android.content.BroadcastReceiver
import android.content.Intent
import android.content.IntentFilter
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.net.ConnectivityManager
import android.os.Bundle
import android.os.Build
import android.os.ParcelFileDescriptor
import android.util.Log
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.text.TextLayoutResult
import androidx.test.core.app.ActivityScenario
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.io.File
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.zip.GZIPOutputStream

class ReaderDictionaryDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ins = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = ins.targetContext
    private val id = UUID.randomUUID().toString().take(8)
    private val folder = "Word053-$id"
    private val base = "/sdcard/Documents/$folder"
    private val book by lazy { SelfTestBook("word053-$id", "港口手记-$id") }
    private val name = "航港词汇-$id"
    private val line = "Between ＨＡＲＢＯＲ and quay 港口。"
    private lateinit var gateway: EngineGateway
    private val store by lazy { ReaderDictionaries(ctx) }
    private lateinit var ep: EngineEndpoint
    private var oldAirplane = false
    private var offlineActivity: ActivityScenario<MainActivity>? = null
    private var oldComponent = 0
    private val component by lazy { ComponentName(ctx,LocalServerService::class.java) }

    @Before fun setup() {
        Assume.assumeTrue(Shell.run("getprop ro.kernel.qemu").trim() == "1" && ctx.packageName.endsWith(".inboxqa"))
        oldAirplane = Shell.run("settings get global airplane_mode_on").trim() == "1"
        oldComponent = ctx.packageManager.getComponentEnabledSetting(component)
        gateway = EngineGateway(ctx)
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        book.create()
        val dir = File(OfflineStore.runtimeDir(ctx),"books/${book.bookKey}")
        val paragraphs = (0 until 60).map { if (it == 12) line else "第 $it 行测绘记录。" }
        dir.listFiles()!!.single { it.extension == "cache" }
            .writeText((listOf(SelfTestBook.CHAPTER1_NAME) + paragraphs).joinToString("\n"))
        Shell.run("mkdir -p $base")
        ui.activityRule.scenario.recreate()
    }

    @After fun cleanup() {
        if (!::ep.isInitialized) return
        offlineActivity?.close()
        ui.activityRule.scenario.close()
        ctx.packageManager.setComponentEnabledSetting(component,oldComponent,PackageManager.DONT_KILL_APP)
        if (!oldAirplane) Shell.run("cmd connectivity airplane-mode disable")
        try {
            val ready = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
            runBlocking { store.list().filter { it.name == name }.forEach { store.remove(ready,it.id) } }
        } finally {
            book.cleanupFixtureOnly()
            Shell.run("rm -r $base")
            gateway.close()
        }
    }

    private fun publish(label: String, version: String, broken: Boolean = false) {
        val path = "$base/$label"
        Shell.run("mkdir -p $path")
        fun write(ext: String, bytes: ByteArray) {
            val pipe = ins.uiAutomation.executeShellCommandRw("dd of=$path/harbor.$ext")
            ParcelFileDescriptor.AutoCloseOutputStream(pipe[1]).use { it.write(bytes) }
            ParcelFileDescriptor.AutoCloseInputStream(pipe[0]).use { it.readBytes() }
        }
        val data = ByteArrayOutputStream()
        val index = ByteArrayOutputStream()
        DataOutputStream(index).use { out ->
            for (i in 1..21) {
                val meaning = "$version 港义 $i\n<b>照录</b>".toByteArray()
                out.write("Harbor".toByteArray())
                out.writeByte(0)
                out.writeInt(data.size())
                out.writeInt(meaning.size)
                data.write(meaning)
            }
        }
        val gz = ByteArrayOutputStream()
        GZIPOutputStream(gz).use { it.write(index.toByteArray()) }
        write("idx.gz",gz.toByteArray())
        write("dict",if (broken) byteArrayOf(0) else data.toByteArray())
        write("ifo",("StarDict's dict ifo file\nversion=2.4.2\nbookname=$name\nwordcount=21\n" +
            "idxfilesize=${index.size()}\nsynwordcount=2\nsametypesequence=m\n").toByteArray())
        val syn = ByteArrayOutputStream()
        DataOutputStream(syn).use { out ->
            for (alias in listOf("quay","港口")) {
                out.write(alias.toByteArray())
                out.writeByte(0)
                out.writeInt(6)
            }
        }
        write("syn",syn.toByteArray())
    }

    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description,35_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty() }
        return ui.onNode(m)
    }
    private fun tag(t: String) = wait(hasTestTag(t))
    private fun tap(t: String) = wait(hasText(t) and hasClickAction()).performClick()
    private fun selectPack(label: String) {
        tag("dictionary_install").performClick()
        fun under(n: AccessibilityNodeInfo,id: String) = generateSequence(n) { it.parent }
            .any { it.viewIdResourceName?.endsWith("/$id") == true }
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots","显示根目录","显示根文件夹") }
        ui.pickDocumentNode { it.text?.toString() in setOf(Build.MODEL,"Internal storage","内部存储空间") && under(it,"roots_list") }
        ui.pickDocumentNode { it.text?.toString() == "Documents" && under(it,"dir_list") }
        ui.pickDocumentNode { it.text?.toString() == folder }
        ui.pickDocumentNode { it.text?.toString() == label }
        ui.pickDocumentNode { it.contentDescription?.toString() in setOf("More options","更多选项") }
        ui.pickDocumentNode { it.text?.toString()?.lowercase() in setOf("select all","全选") }
        ui.pickDocumentNode { it.viewIdResourceName?.substringAfterLast('/') in setOf("action_menu_select","button_open") ||
            it.text?.toString()?.lowercase() in setOf("select","open","选择","打开") }
        wait(hasTestTag("dictionary_status"))
    }
    private fun shot(s: String) {
        ui.waitForIdle()
        ins.uiAutomation.waitForIdle(450,5_000)
        val bitmap = ins.uiAutomation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null),"词典-$s.png").outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG,100,it) } }
        finally { bitmap.recycle() }
    }
    private fun openOnline() {
        ui.openCachedNovel(book.title)
        tag("book_detail_list").performScrollToNode(hasText("查看完整目录"))
        tap("查看完整目录")
        ui.novelInfoNode(hasTestTag("novel_detail_read")).performClick()
        tag("novel_chapter_body")
    }
    private fun lookup(pane: String, word: String): Float {
        val body = tag(pane)
        body.performScrollToNode(hasText(line))
        val text = wait(hasText(line) and hasAnyAncestor(hasTestTag(pane)))
        // Position a full paragraph away from the bottom system inset.
        body.performScrollToIndex(10)
        val before = text.getUnclippedBoundsInRoot().top.value
        val layouts = mutableListOf<TextLayoutResult>()
        text.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val glyph = layouts.single().getBoundingBox(line.indexOf(word)+1).center
        text.performTouchInput { longClick(glyph,durationMillis=viewConfiguration.longPressTimeoutMillis+200) }
        if (pane == "novel_chapter_body") tag("word_lookup").performClick()
        tag("dictionary_word").assertTextEquals(word)
        return before
    }
    private fun adjustTo(word: String) {
        tap("调整选词")
        val automation = ins.uiAutomation
        val start = line.indexOf(word)
        val bounds = Bundle().apply {
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT,start)
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT,start + word.length)
        }
        fun find(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
            if (node == null) return null
            if (node.contentDescription == "选择查词原文" && node.text?.toString() == line) return node
            return (0 until node.childCount).firstNotNullOfOrNull { find(node.getChild(it)) }
        }
        ui.waitUntil("系统选区",10_000) { find(automation.rootInActiveWindow)
            ?.performAction(AccessibilityNodeInfo.ACTION_SET_SELECTION,bounds) == true }
        tag("dictionary_range").assertTextEquals(word)
        tap("查所选文字")
        tag("dictionary_word").assertTextEquals(word)
    }
    private fun unchanged(pane: String,top: Float,systemBack: Boolean = false) {
        if (systemBack) Shell.run("input keyevent KEYCODE_BACK") else tap("返回阅读")
        ui.waitUntil(5_000) { ui.onAllNodesWithTag("dictionary_word").fetchSemanticsNodes().isEmpty() }
        assertEquals(top,wait(hasText(line) and hasAnyAncestor(hasTestTag(pane))).getUnclippedBoundsInRoot().top.value,0.01f)
    }
    private fun airplane() {
        Shell.run("cmd connectivity airplane-mode enable")
        val cm = ctx.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        ui.waitUntil("飞行模式且无活动网络",15_000) { cm.activeNetwork == null }
        assertEquals("1",Shell.run("settings get global airplane_mode_on").trim())
    }

    @Test fun selectInReaderInstallWithSafThenReadAtSamePositionWithEngineStopped() {
        publish("Atlas","初版")
        airplane()
        openOnline()
        val online = "novel_chapter_body"
        val full = "ＨＡＲＢＯＲ"
        val top = lookup(online,full)
        tag("dictionary_manage").performClick()
        tag("dictionary_install").performClick()
        ui.waitUntil(10_000) { ins.uiAutomation.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        Shell.run("input keyevent KEYCODE_BACK")
        wait(hasText("已取消选择。"))
        selectPack("Atlas")
        tag("dictionary_status").assertTextEquals("已安装《$name》。")
        tap("返回查词")
        wait(hasText("初版 港义 1\n<b>照录</b>")).assertIsDisplayed()
        tag("dictionary_body").performScrollToNode(hasText("下一页"))
        tap("下一页")
        wait(hasText("初版 港义 21\n<b>照录</b>")).assertIsDisplayed()
        shot("飞行模式第二页")
        unchanged(online,top)
        Log.i("Dictionary053","SAF four files; airplane mode; loopback install; normalized fullwidth query; page 2; returned y=$top")

        openWithEngineStopped()
        val disk = "offline_novel_body"
        val old = lookup(disk,"quay")
        wait(hasText("初版 港义 7\n<b>照录</b>")).assertIsDisplayed()
        shot("停机读别名")
        tag("dictionary_manage").performClick()
        tag("dictionary_install").assertIsNotEnabled()
        wait(hasText("本机引擎已离线",substring=true)).assertIsDisplayed()
        tap("返回查词")
        unchanged(disk,old,systemBack = true)
        assertFalse(runBlocking { gateway.httpText(ep.port,"/api/books").ok })
        Log.i("Dictionary053","Component disabled; loopback unavailable before and after reading; .syn -> Harbor ordinal 6; returned y=$old")
    }

    private fun openWithEngineStopped() {
        ui.activityRule.scenario.close()
        runBlocking { assertTrue(gateway.stopEngine()) }
        val changed = CountDownLatch(1)
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(context: Context,intent: Intent) {
                if (intent.data?.schemeSpecificPart == ctx.packageName &&
                    component.className in intent.getStringArrayExtra(Intent.EXTRA_CHANGED_COMPONENT_NAME_LIST).orEmpty()) changed.countDown()
            }
        }
        val filter = IntentFilter(Intent.ACTION_PACKAGE_CHANGED).apply { addDataScheme("package") }
        ctx.registerReceiver(receiver,filter)
        try {
            ctx.packageManager.setComponentEnabledSetting(component,PackageManager.COMPONENT_ENABLED_STATE_DISABLED,PackageManager.DONT_KILL_APP)
            assertTrue("系统应广播服务组件已停用",changed.await(15,TimeUnit.SECONDS))
        } finally { ctx.unregisterReceiver(receiver) }
        gateway.close()
        gateway = EngineGateway(ctx)
        val serviceName = "${ctx.packageName}/${LocalServerService::class.java.name}"
        ui.waitUntil("停机后释放所有服务绑定",12_000) {
            "ServiceRecord{" !in Shell.run("dumpsys activity services $serviceName")
        }
        assertFalse(runBlocking { gateway.httpText(ep.port,"/api/books").ok })
        offlineActivity = ActivityScenario.launch(MainActivity::class.java)
        tag("offline_shelf").performScrollToNode(hasText(book.title))
        tap(book.title)
        tag("disk_resume").performClick()
    }

    @Test fun offlineVocabularyKeepsOriginalSentenceAndSchedulesBothAnswers() {
        airplane()
        openWithEngineStopped()
        val before = lookup("offline_novel_body", "quay")
        tap("收藏选词和原句")
        wait(hasText("已收藏这个词和原句。"))
        tap("打开生词本")
        wait(hasText("待复习 1 条，共 1 条。"))
        tap("回看原句")
        wait(hasText("第 13 段 · " + line))
        val request = org.json.JSONObject().put("book", book.bookKey).put("due", false).put("page", 1)
        fun onlyCard() = runBlocking {
            vocabularyRequest(ctx, "list", request).getJSONArray("items").getJSONObject(0)
        }
        val now = System.currentTimeMillis() / 1000
        tap("忘了")
        wait(hasText("待复习 0 条，共 1 条。"))
        val forgot = onlyCard()
        assertEquals("quay", forgot.getString("word"))
        assertEquals(line, forgot.getString("sentence"))
        assertTrue(forgot.getLong("due_at") in now + 600..System.currentTimeMillis() / 1000 + 600)
        tap("待复习")
        tap("记得")
        ui.waitUntil(10_000) { onlyCard().getInt("version") == 3 }
        assertTrue(onlyCard().getLong("due_at") in now + 86400..System.currentTimeMillis() / 1000 + 86400)
        tap("移出生词本")
        tap("确认移除")
        wait(hasText("待复习 0 条，共 0 条。"))
        tap("返回查词")
        unchanged("offline_novel_body", before)
        assertFalse(runBlocking { gateway.httpText(ep.port, "/api/books").ok })
    }

    @Test fun duplicateBrokenAndSameNameEditionsPreserveInstalledDefinitions() {
        publish("First","初版")
        publish("Second","新版")
        publish("Broken","损坏",broken=true)
        openOnline()
        val top = lookup("novel_chapter_body","Between")
        tag("dictionary_manage").performClick()
        selectPack("First")
        tag("dictionary_status").assertTextEquals("已安装《$name》。")
        val original = runBlocking { store.list().single { it.name == name }.id }
        selectPack("First")
        tag("dictionary_status").assertTextContains("无需重复导入",substring=true)
        selectPack("Broken")
        assertTrue(runBlocking { store.list().filter { it.name == name }.map { it.id } } == listOf(original))
        assertFalse(tag("dictionary_status").fetchSemanticsNode().config[androidx.compose.ui.semantics.SemanticsProperties.Text].single().text.contains("已安装"))
        selectPack("Second")
        tag("dictionary_status").assertTextEquals("已安装《$name》。")
        val newer = runBlocking { store.list().single { it.name == name && it.id != original }.id }
        fun rowAction(id: String,label: String) {
            val m = hasText(label) and hasAnyAncestor(hasTestTag("dictionary_id_$id"))
            tag("dictionary_body").performScrollToNode(m)
            wait(m).performClick()
        }
        rowAction(newer,"只查这本")
        wait(hasText("没有找到这个词。"))
        adjustTo("港口")
        wait(hasText("新版 港义 7\n<b>照录</b>")).assertIsDisplayed()
        unchanged("novel_chapter_body",top)
        lookup("novel_chapter_body","quay")
        wait(hasText("新版 港义 7\n<b>照录</b>")).assertIsDisplayed()
        tag("dictionary_manage").performClick()
        rowAction(newer,"移除")
        tap("取消")
        rowAction(newer,"移除")
        tap("确认移除")
        wait(hasText("已移除《$name》。"))
        tap("返回查词")
        wait(hasText("初版 港义 7\n<b>照录</b>")).assertIsDisplayed()
        Log.i("Dictionary053","SAF duplicate idempotent; damaged pack rolled back; two same-title editions; persisted filter; delete confirmed one ID")
    }
}
