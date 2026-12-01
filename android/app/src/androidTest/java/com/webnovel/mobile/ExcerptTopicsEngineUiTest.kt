package com.webnovel.mobile

import android.content.ComponentName
import android.content.pm.PackageManager
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import android.graphics.Bitmap
import android.net.Uri
import com.chaquo.python.Python
import java.util.zip.ZipFile
import org.json.JSONObject
import java.io.File
import java.util.UUID

class ExcerptTopicsEngineUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private val args get() = InstrumentationRegistry.getArguments()
    private val coldStage = args.getString("topicColdStage")
    private val run = args.getString("topicFixtureId")?.also { require(it.matches(Regex("[a-z0-9]{8}"))) }
        ?: UUID.randomUUID().toString().take(8)
    private var keepForNextProcess = false
    private val topic = "沿岸-$run"
    private val name = "同名海图-$run"
    private val a = SelfTestBook("qa061-${run}-A", name)
    private val b = SelfTestBook("qa061-${run}-B", name)
    private lateinit var gateway: EngineGateway
    private lateinit var api: AnnotationApi
    private lateinit var mark: BookAnnotation
    private var previousFilter: String? = null
    private var seeded = false
    private val prefs get() = ctx.getSharedPreferences("annotation_topics", 0)
    private fun line(book: SelfTestBook, n: Int) = "${book.bookKey.last()}版第${n}段。海港逐日的灯号、潮位和风向由值班员记入原始记录。"

    @Before fun seed() {
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        previousFilter = prefs.getString("tag", null)
        if (coldStage != "verify") prefs.edit().remove("tag").commit()
        seeded = true
        gateway = EngineGateway(ctx)
        runBlocking {
            val port = (gateway.connect() as EngineState.Ready).endpoint.port
            if (coldStage == "verify") {
                api = AnnotationApi(gateway, port, b.bookKey)
                mark = api.list().single()
                return@runBlocking
            }
            for (book in listOf(a, b)) {
                book.create()
                val dir = File(OfflineStore.runtimeDir(ctx), "books/${book.bookKey}")
                dir.listFiles()!!.single { it.extension == "cache" }.writeText((0..64).joinToString("\n") { line(book, it) })
                val client = AnnotationApi(gateway, port, book.bookKey)
                val chapter = EngineData.chapter(gateway.httpText(port, book.chapter1Url).body)!!
                for (n in (if (book === a) 0..30 else 45..45)) {
                    val quote = line(book, n)
                    client.create(chapter, NoteRange(NoteEdge(n, 0), NoteEdge(n, quote.length), quote),
                        AnnotationColor.Blue, "私记-$n")
                }
                client.list().forEachIndexed { i, item ->
                    val labels = if (book === a) listOf(topic, "图幅-$run-$i") else listOf(topic)
                    client.setTopics(item.id, item.revision, labels)
                }
                if (book === b) { api = client; mark = client.list().single() }
            }
        }
        ui.activityRule.scenario.recreate()
    }

    @After fun clean() {
        if (!seeded) return
        ui.activityRule.scenario.close()
        gateway.close()
        if (keepForNextProcess) return
        a.cleanupFixtureOnly(); b.cleanupFixtureOnly()
        if (coldStage == "verify") previousFilter = null
        prefs.edit().putString("tag", previousFilter).commit()
    }
    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 30_000) {
            ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty()
        }
        return ui.onAllNodes(m).onFirst()
    }
    private fun click(s: String) = wait(hasText(s) and hasClickAction() and isEnabled()).performClick()
    private fun clickEditorAction(label: String) {
        val target = hasText(label) and hasClickAction() and isEnabled()
        wait(hasTestTag("tag_editor_list")).performScrollToNode(target)
        wait(target).assertIsDisplayed().performClick()
    }
    private fun back() = ui.activityRule.scenario.onActivity { it.onBackPressedDispatcher.onBackPressed() }
    private fun shelfTopics() {
        ui.openCachedShelf()
        click("收藏")
        click("摘录主题")
    }
    private fun filter(from: String, value: String, count: Int) {
        click("筛选主题 · $from")
        val facet = hasText("$value · $count")
        wait(hasTestTag("topic_facets")).performScrollToNode(facet)
        wait(facet).performClick()
        wait(hasText("共 $count 条摘录"))
    }
    private fun verifyEditorActions() {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val available = android.graphics.Rect()
        ui.activityRule.scenario.onActivity { activity ->
            activity.window.decorView.getWindowVisibleDisplayFrame(available)
            if (android.os.Build.VERSION.SDK_INT >= 30) {
                val metrics = activity.windowManager.currentWindowMetrics
                val bars = metrics.windowInsets.getInsetsIgnoringVisibility(android.view.WindowInsets.Type.systemBars())
                available.intersect(metrics.bounds.left + bars.left, metrics.bounds.top + bars.top,
                    metrics.bounds.right - bars.right, metrics.bounds.bottom - bars.bottom)
            }
        }
        for (label in listOf("取消", "保存标签")) {
            fun find(node: android.view.accessibility.AccessibilityNodeInfo?): android.graphics.Rect? {
                if (node == null) return null
                if (node.text?.toString() == label || node.contentDescription?.toString() == label) {
                    val button = generateSequence(node) { it.parent }.firstOrNull { it.isClickable } ?: node
                    return android.graphics.Rect().also(button::getBoundsInScreen)
                }
                for (i in 0 until node.childCount) find(node.getChild(i))?.let { return it }
                return null
            }
            try {
                ui.waitUntil("系统栏以内完整显示$label", 5_000) {
                    find(automation.rootInActiveWindow)?.let { !it.isEmpty && available.contains(it) } == true
                }
            } catch (failure: androidx.compose.ui.test.ComposeTimeoutException) {
                evidence("按钮边界")
                throw AssertionError("$label 可用区域=$available 实际区域=${find(automation.rootInActiveWindow)}", failure)
            }
        }
    }

    private fun evidence(name: String) {
        if (InstrumentationRegistry.getArguments().getString("docsGallery") != "1") return
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        automation.waitForIdle(200, 4_000)
        val bitmap = automation.takeScreenshot()
        try {
            File(checkNotNull(ctx.getExternalFilesDir(null)), "topic-$name.png").outputStream().use {
                assertTrue(bitmap.compress(Bitmap.CompressFormat.PNG, 100, it))
            }
        } finally { bitmap.recycle() }
    }

    private fun readB() {
        val open = hasTestTag("topic_open_${b.bookKey}_${mark.id}")
        wait(hasTestTag("topic_results")).performScrollToNode(open)
        wait(open).performClick()
        wait(hasText(line(b, 45))).assertIsDisplayed()
        wait(hasText(line(b, 46))).assertIsDisplayed()
        ui.onNodeWithText(line(a, 45)).assertDoesNotExist()
    }

    @Test fun libraryReopensWithSavedTopicAndOriginalEdition() {
        shelfTopics()
        if (coldStage != "verify") {
            filter("全部", topic, 32)
            if (coldStage == "seed") {
                keepForNextProcess = true
                return
            }
            back()
            click("摘录主题")
        }
        wait(hasText("筛选主题 · $topic"))
        wait(hasText("共 32 条摘录"))
        click("下一页")
        readB()
        android.util.Log.i("ExcerptTopics061", "重开定位通过 pid=${android.os.Process.myPid()} edition=${b.bookKey}")
    }

    @Test fun crossEditionPaginationEditConflictAndReopen() {
        shelfTopics()
        filter("全部", topic, 32)
        click("下一页")
        wait(hasText("2 / 2"))
        evidence("第二页")
        readB()
        evidence("原版原段")
        click("书签/查找"); click("本书笔记")
        wait(hasTestTag("edit_tags_${mark.id}")).performClick()
        val input = hasTestTag("topic_input")
        val draft = "灯号-$run"
        wait(input).performTextInput(draft)
        wait(input).performImeAction()
        runBlocking { api.setTopics(mark.id, mark.revision, listOf(topic, "对端校订")) }
        click("保存标签")
        wait(hasText("摘录已被修改，请核对最新标签。"))
        ui.onNodeWithText("保存标签").assertIsNotEnabled()
        clickEditorAction("读取最新标签")
        wait(hasText("最新标签 · $topic、对端校订"))
        ui.onNodeWithText("保存标签").assertIsDisplayed().assertIsNotEnabled()
        verifyEditorActions()
        evidence("冲突核对")
        clickEditorAction("核对后保留草稿")
        click("保存标签")
        wait(hasText("$topic、$draft"))
        wait(hasTestTag("edit_tags_${mark.id}")).performClick()
        wait(hasTestTag("remove_tag_0")).performClick()
        click(draft)
        wait(input).performTextReplacement("北岸-$run")
        clickEditorAction("应用改名")
        click("保存标签")
        wait(hasText("北岸-$run") and hasAnyAncestor(hasTestTag("annotation_rows"))).assertIsDisplayed()
        click("跨书摘录主题")
        filter(topic, "北岸-$run", 1)
        ui.activityRule.scenario.recreate()
        wait(hasText("筛选主题 · 北岸-$run"))
        readB()
        assertEquals(listOf("北岸-$run"), runBlocking { api.topicMark(mark.id) }.topicLabels)
        assertEquals("私记-45", runBlocking { api.topicMark(mark.id) }.note)
        click("书签/查找"); click("本书笔记")
        wait(hasTestTag("edit_tags_${mark.id}")).performClick()
        wait(hasTestTag("remove_tag_0")).performClick()
        click("保存标签")
        wait(hasText("阅读笔记"))
        assertEquals(emptyList<String>(), runBlocking { api.topicMark(mark.id) }.topicLabels)
        click("关闭")
        runBlocking {
            val cleared = api.topicMark(mark.id)
            api.setTopics(mark.id, cleared.revision, listOf("北岸-$run"))
        }
        back()
        wait(hasText("共 1 条摘录"))
        runBlocking { api.setTopics(mark.id, api.topicMark(mark.id).revision, emptyList()) }
        wait(hasTestTag("topic_open_${b.bookKey}_${mark.id}")).performClick()
        wait(hasText("摘录已变化，请返回刷新。"))
        click("← 返回摘录"); click("刷新摘录"); wait(hasText("共 0 条摘录"))
    }

    @Test fun stoppedEngineRestoresTopicAndReadsOnlyTheMatchingDiskEdition() {
        shelfTopics(); filter("全部", topic, 32)
        assertTrue(runBlocking { gateway.stopEngine() })
        gateway.close()
        val component = ComponentName(ctx, LocalServerService::class.java)
        val pm = ctx.packageManager
        val before = pm.getComponentEnabledSetting(component)
        val store = File(OfflineStore.runtimeDir(ctx), "books/${b.bookKey}/_annotations.sqlite3")
        val bytes = store.readBytes()
        val backup = File.createTempFile("topics", ".zip", ctx.cacheDir)
        var pending: File? = null
        try {
            pm.setComponentEnabledSetting(component, PackageManager.COMPONENT_ENABLED_STATE_DISABLED, PackageManager.DONT_KILL_APP)
            click("刷新摘录")
            wait(hasText("本机引擎未运行 · 离线只读"))
            wait(hasText("筛选主题 · $topic"))
            wait(hasText("共 32 条摘录"))
            click("下一页")
            readB()
            wait(hasTestTag("topic_disk_original")).assertIsDisplayed()
            evidence("离线原段")
            // Read the selected edition from a real Android backup, using the same
            // per-edition restore validator as Backup.restore. Keep other editions intact.
            runBlocking { Backup.create(ctx, Uri.fromFile(backup), appVersion = "topics-test") }
            val (filename, raw) = ZipFile(backup).use { zip ->
                zip.entries().asSequence().filter { it.name.startsWith("novel_annotations/") && it.name.endsWith(".json") }
                    .map { it.name.substringAfterLast('/') to zip.getInputStream(it).bufferedReader().use { reader -> reader.readText() } }
                    .single { JSONObject(it.second).getString("key") == b.bookKey }
            }
            assertArrayEquals(bytes, store.readBytes())
            assertTrue(store.delete())
            val runtime = OfflineStore.runtimeDir(ctx)
            val restored = Python.getInstance().getModule("engine.annotation_archive")
                .callAttr("restore_json", runtime.absolutePath, filename.removeSuffix(".json"), raw).toString()
            pending = File(runtime, "novel_annotations/$filename").also { it.parentFile!!.mkdirs(); it.writeText(restored) }
            ui.activityRule.scenario.recreate()
            wait(hasText(line(b, 45))).assertIsDisplayed()
            wait(hasTestTag("topic_disk_original")).assertIsDisplayed()
            back()
            wait(hasText("共 32 条摘录"))
            assertFalse("离线读取不能写入或迁移版本数据库", store.exists())
            assertEquals(restored, pending.readText())
        } finally {
            pending?.delete()
            backup.delete()
            pm.setComponentEnabledSetting(component, before, PackageManager.DONT_KILL_APP)
        }
    }
}
