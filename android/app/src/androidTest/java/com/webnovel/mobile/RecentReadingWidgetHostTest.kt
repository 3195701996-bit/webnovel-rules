package com.webnovel.mobile

import android.appwidget.AppWidgetHost
import android.appwidget.AppWidgetHostView
import android.appwidget.AppWidgetManager
import android.content.Intent
import android.content.ComponentName
import android.content.Context
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Rect
import android.os.Bundle
import android.util.SizeF
import android.view.LayoutInflater
import android.util.JsonReader
import android.view.View
import android.widget.LinearLayout
import android.widget.TextView
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.InternalComposeUiApi
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.platform.WindowRecomposerFactory
import androidx.compose.ui.platform.WindowRecomposerPolicy
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.SdkSuppress
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.RuleChain
import org.junit.runner.RunWith
import org.junit.runners.model.Statement
import java.io.File
import java.io.FilterReader
import java.io.StringReader
import java.util.UUID
import kotlin.math.abs

/** System service binds the provider, delivers RemoteViews, and sends the real immutable click. */
@RunWith(AndroidJUnit4::class)
@SdkSuppress(minSdkVersion = 31)
@OptIn(ExperimentalTestApi::class)
class RecentReadingWidgetHostTest {
    private val ui = createEmptyComposeRule()

    // 真实桌面窗口和 PendingIntent 启动的阅读窗口各自使用 Android 帧时钟。
    // Compose 测试规则仍负责查询节点；文件与 HTTP 在 IO 线程运行，导航回到窗口主线程。
    @OptIn(InternalComposeUiApi::class)
    @get:Rule val windows: RuleChain = RuleChain.outerRule(ui).around { test, _ ->
        object : Statement() {
            override fun evaluate() = WindowRecomposerPolicy.withFactory(WindowRecomposerFactory.LifecycleAware) {
                test.evaluate()
            }
        }
    }
    private val inst = InstrumentationRegistry.getInstrumentation()
    private val ctx: Context get() = inst.targetContext
    private val root get() = OfflineStore.runtimeDir(ctx)
    private val run = UUID.randomUUID().toString()
    private val title = "沉降观测簿-${run.take(8)}"
    private val reading = "西堤 P12 基准点"
    private val keys = listOf("gauge-a-$run", "gauge-b-$run")
    private val preserved = mutableMapOf<File, File?>()
    private var gateway: EngineGateway? = null
    private var ep: EngineEndpoint? = null
    private lateinit var activity: ActivityScenario<ComponentActivity>
    private lateinit var host: AppWidgetHost
    private lateinit var view: AppWidgetHostView
    private lateinit var container: LinearLayout
    private var comic: File? = null
    private var loader: coil.ImageLoader? = null

    @Before fun isolateAndBind() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        // Isolate just the QA reading cursors so a real host can start empty.
        for (name in listOf("book_progress.json", "manga/_history.json", "recent_widget_position.json",
                "recent_widget_position.json.bak")) {
            val file = File(root, name)
            file.parentFile!!.mkdirs()
            val backup = if (file.exists()) File(ctx.cacheDir, "widget-$run-${preserved.size}").also {
                check(file.renameTo(it))
            } else null
            preserved[file] = backup
        }
        val manager = AppWidgetManager.getInstance(ctx)
        val provider = ComponentName(ctx, RecentReadingWidget::class.java)
        val info = manager.installedProviders.single { it.provider == provider }
        assertEquals(3, info.targetCellWidth)
        assertEquals(1, info.targetCellHeight)
        assertEquals(MainActivity::class.java.name, ctx.packageManager.getLaunchIntentForPackage(ctx.packageName)?.component?.className)
        assertTrue(info.widgetCategory and android.appwidget.AppWidgetProviderInfo.WIDGET_CATEGORY_HOME_SCREEN != 0)
        activity = ActivityScenario.launch(ComponentActivity::class.java)
        activity.onActivity { host = AppWidgetHost(it, 105) }
        val id = bind(manager, provider)
        activity.onActivity { screen ->
            host.startListening()
            view = host.createView(screen, id, info)
            container = LinearLayout(screen).apply { orientation = LinearLayout.VERTICAL }
            container.addView(view, -1, (140 * screen.resources.displayMetrics.density).toInt())
            screen.setContentView(container)
        }
        shown("还没有阅读记录", "打开书架")
    }

    private fun bind(manager: AppWidgetManager, provider: ComponentName): Int {
        var id = AppWidgetManager.INVALID_APPWIDGET_ID
        var bound = false
        activity.onActivity { screen ->
            id = host.allocateAppWidgetId()
            inst.uiAutomation.adoptShellPermissionIdentity(android.Manifest.permission.BIND_APPWIDGET)
            try {
                bound = manager.bindAppWidgetIdIfAllowed(id, provider)
            } finally { inst.uiAutomation.dropShellPermissionIdentity() }
            if (!bound) screen.startActivity(Intent(AppWidgetManager.ACTION_APPWIDGET_BIND)
                .putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, id)
                .putExtra(AppWidgetManager.EXTRA_APPWIDGET_PROVIDER, provider))
        }
        if (!bound) {
            ui.waitUntil("系统确认添加最近阅读小组件", 30_000) {
                if (manager.getAppWidgetInfo(id)?.provider == provider) return@waitUntil true
                val window = inst.uiAutomation.rootInActiveWindow ?: return@waitUntil false
                window.findAccessibilityNodeInfosByViewId("android:id/button1").firstOrNull { it.isEnabled }
                    ?.performAction(android.view.accessibility.AccessibilityNodeInfo.ACTION_CLICK)
                false
            }
        }
        return id
    }

    private fun shown(name: String, position: String, widget: AppWidgetHostView = view) {
        var actualTitle: CharSequence? = null
        var actualPosition: CharSequence? = null
        var clickable = false
        var attached = false
        try {
            ui.waitUntil("桌面显示 $name / $position", 30_000) {
                inst.runOnMainSync {
                    actualTitle = widget.findViewById<TextView>(R.id.recent_widget_title)?.text
                    actualPosition = widget.findViewById<TextView>(R.id.recent_widget_position)?.text
                    clickable = widget.findViewById<View>(R.id.recent_widget_card)?.hasOnClickListeners() == true
                    attached = widget.isAttachedToWindow
                }
                actualTitle == name && actualPosition == position && clickable && attached
            }
        } catch (error: ComposeTimeoutException) {
            val disk = runCatching { WidgetDiskReading.latest(root) }.getOrNull()
            val engine = runCatching { latestReadingCursor(root) }.getOrNull()
            throw AssertionError("id=${widget.appWidgetId} 实显[$actualTitle / $actualPosition], " +
                "attached=$attached clickable=$clickable, 离线=$disk, 引擎=$engine", error)
        }
    }

    private fun resizeCard(heightDp: Int, tall: Boolean) {
        activity.onActivity { screen ->
            val density = screen.resources.displayMetrics.density
            view.layoutParams = LinearLayout.LayoutParams((232 * density).toInt(), (heightDp * density).toInt())
            view.updateAppWidgetSize(Bundle(), listOf(SizeF(232f, heightDp.toFloat())))
        }
        ui.waitUntil("宿主尺寸变化后应用${if (tall) "高" else "单行"}布局", 30_000) {
            var ready = false
            inst.runOnMainSync {
                val heading = view.findViewById<View>(R.id.recent_widget_heading)
                val name = view.findViewById<TextView>(R.id.recent_widget_title)
                val position = view.findViewById<TextView>(R.id.recent_widget_position)
                ready = heading?.visibility == (if (tall) View.VISIBLE else View.GONE) &&
                    name?.maxLines == (if (tall) 2 else 1) && position?.getGlobalVisibleRect(Rect()) == true &&
                    view.findViewById<View>(R.id.recent_widget_card)?.hasOnClickListeners() == true
            }
            ready
        }
    }

    private fun tapCard() = activity.onActivity {
        assertTrue(view.findViewById<View>(R.id.recent_widget_card).performClick())
    }

    private fun connect() {
        val engine = EngineGateway(ctx)
        gateway = engine
        ep = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
    }

    private fun url(key: String, section: String) = "local://port/$key/$section"
    private fun marker(key: String, section: String) = "测站 $section · ${key.take(7)} · 闭合差复核完成"
    private fun book(key: String, vararg sections: String) {
        val dir = File(root, "books/$key").apply { mkdirs() }
        val rows = JSONArray()
        for (section in sections) {
            val link = url(key, section)
            rows.put(JSONObject().put("name", reading).put("url", link))
            File(dir, OfflineStore.cacheKeyOf(link) + ".cache").writeText("$reading\n\n${marker(key, section)}\n")
        }
        File(dir, "_state.json").writeText(JSONObject().put("book", JSONObject().put("name", title))
            .put("chapters", rows).toString())
    }

    private fun save(key: String, section: String, pct: Int) {
        val result = runBlocking { gateway!!.httpPost(ep!!.port, bookPath(key, "/progress"),
            JSONObject().put("idx", 1).put("name", reading).put("chapter_url", url(key, section))
                .put("pct", pct).toString()) }
        assertTrue(result.body, result.ok)
    }

    @Test fun realNovelSaveAndShelfDeleteRefreshTheBoundCard() {
        connect()
        book(keys[0], "inlet")
        save(keys[0], "inlet", 37)
        shown(title, "37% · $reading")
        val deleted = runBlocking { gateway!!.httpDelete(ep!!.port, bookPath(keys[0])) }
        assertTrue(deleted.body, deleted.ok)
        shown("上次阅读的作品暂不可用", "打开书架")
        tapCard()
        ui.waitUntil("进入真实书架", 60_000) { ui.onAllNodesWithTag("nav_download").fetchSemanticsNodes().isNotEmpty() }
    }

    @Test fun responsiveAndDefaultHostsBothReceiveTheSameProgressWrite() {
        resizeCard(200, tall = true)
        val manager = AppWidgetManager.getInstance(ctx)
        val provider = ComponentName(ctx, RecentReadingWidget::class.java)
        val otherId = bind(manager, provider)
        lateinit var other: AppWidgetHostView
        activity.onActivity { screen ->
            other = host.createView(screen, otherId, manager.getAppWidgetInfo(otherId))
            container.addView(other, -1, (60 * screen.resources.displayMetrics.density).toInt())
        }
        shown("还没有阅读记录", "打开书架", other)
        connect()
        book(keys[0], "harbor")
        save(keys[0], "harbor", 42)
        shown(title, "42% · $reading", view)
        shown(title, "42% · $reading", other)
    }

    @Test fun displayedNovelWinsAfterSameTitleEditionAndSameBookProgressChange() {
        connect()
        book(keys[0], "target", "outfall")
        book(keys[1], "target")
        save(keys[0], "target", 0)
        shown(title, "0% · $reading")
        activity.onActivity { host.stopListening() }
        book(keys[0], "new-preface", "target", "outfall")
        save(keys[0], "outfall", 73)
        save(keys[1], "target", 55)
        tapCard()
        val target = hasText(marker(keys[0], "target")) and hasAnyAncestor(hasTestTag("novel_chapter_body"))
        ui.waitUntil("冷启动打开桌面显示的版本和原章", 60_000) { ui.onAllNodes(target).fetchSemanticsNodes().isNotEmpty() }
        ui.onNode(target).assertIsDisplayed()
    }

    @Test fun removedDisplayedEditionCannotFallThroughToNamesake() {
        connect()
        book(keys[0], "target")
        book(keys[1], "target")
        save(keys[0], "target", 0)
        shown(title, "0% · $reading")
        activity.onActivity { host.stopListening() }
        assertTrue(runBlocking { gateway!!.httpDelete(ep!!.port, bookPath(keys[0])) }.ok)
        save(keys[1], "target", 0)
        tapCard()
        ui.waitUntil("失效作品不串到同名版本", 60_000) {
            ui.onAllNodesWithText("本机无法确认上次阅读的章节或页图，可返回离线书架选择。")
                .fetchSemanticsNodes().isNotEmpty()
        }
        ui.onNodeWithTag("novel_chapter_body").assertDoesNotExist()
        ui.onNodeWithText("返回书架").performClick()
    }

    private fun addReader(content: @androidx.compose.runtime.Composable () -> Unit): ComposeView {
        lateinit var reader: ComposeView
        activity.onActivity { screen ->
            reader = ComposeView(screen)
            container.addView(reader, -1, -1)
            reader.setContent { MaterialTheme { content() } }
        }
        return reader
    }

    private fun closeReader(reader: ComposeView) = activity.onActivity {
        container.removeView(reader)
        reader.disposeComposition()
    }

    @Test fun offlineNovelScrollPublishesChapterPercentAndResumesAfterClosingDiskReader() {
        val key = keys[0]
        book(key, "survey")
        val paragraphs = (1..100).joinToString("\n") { "堤基沉降测回 $it · 已复核闭合差" }
        File(root, "books/$key/" + OfflineStore.cacheKeyOf(url(key, "survey")) + ".cache")
            .writeText("$reading\n\n$paragraphs")
        val reader = addReader { OfflineNovelReaderScreen(key, 1, {}) }
        val body = hasTestTag("offline_novel_body")
        ui.waitUntil("磁盘小说打开自制章节", 30_000) { ui.onAllNodes(body).fetchSemanticsNodes().isNotEmpty() }
        ui.onNode(body).performScrollToIndex(50)
        shown(title, "50% · $reading")
        closeReader(reader)
        assertFalse(File(root, "book_progress.json").exists())
        tapCard()
        val expected = hasText("堤基沉降测回 51 · 已复核闭合差") and hasAnyAncestor(body)
        ui.waitUntil("从真实卡片恢复到第 51 段", 60_000) { ui.onAllNodes(expected).fetchSemanticsNodes().isNotEmpty() }
        ui.onNode(expected).assertIsDisplayed()
    }

    @Test fun offlineReaderPublishesThirdPlateAndColdWidgetTapOpensItsPixels() {
        val source = "wukong_friends"
        val book = File(root, "manga/downloads/$source/$run")
        check(book.mkdirs())
        comic = book
        val rows = JSONArray()
        val wanted = Color.rgb(26, 127, 106)
        for (id in listOf("west", "east")) {
            rows.put(JSONObject().put("id", id).put("name", reading).put("download_page_count", 5))
            val dir = File(book, id).apply { mkdir() }
            for (i in 0 until 5) drawShortcutSurveyPlate(File(dir, "000$i.jpg"),
                if (id == "east" && i == 2) wanted else Color.DKGRAY, "Tide gauge / $id / ${i + 1}")
        }
        val atlas = "$title · 入海口多年度沉降与潮位基准联测成果图集"
        File(book, "_info.json").writeText(JSONObject().put("title", atlas).put("chapters", rows).toString())
        val images = engineImageLoader(ctx, null)
        loader = images
        val reader = addReader { OfflineMangaReaderScreen(source, run, images, "east", 1) {} }
        val pages = hasTestTag("offline_manga_pages")
        ui.waitUntil("离线测绘图页", 30_000) { ui.onAllNodes(pages).fetchSemanticsNodes().isNotEmpty() }
        ui.onNode(pages).performScrollToIndex(2)
        shown(atlas, "第 3 页 · $reading")
        closeReader(reader)
        resizeCard(200, tall = true)
        resizeCard(108, tall = false)
        resizeCard(60, tall = false)
        shown(atlas, "第 3 页 · $reading")
        assertFalse("离线位置只归小组件所有", File(root, "manga/_history.json").exists())
        tapCard()
        val page = hasContentDescription("0002.jpg") and hasAnyAncestor(pages)
        ui.waitUntil("桌面点击后重新进入第三张图", 60_000) { ui.onAllNodes(page).fetchSemanticsNodes().isNotEmpty() }
        ui.waitUntil("第三页中心像素属于东岸图幅", 20_000) {
            val pixels = ui.onNode(page).captureToImage().toPixelMap()
            val rgb = pixels[pixels.width / 2, pixels.height / 2].toArgb()
            listOf(0, 8, 16).all { abs((rgb ushr it and 255) - (wanted ushr it and 255)) <= 5 }
        }
    }

    @Test fun compactCardReservesTheVisiblePageNumberWithLargeFontsAndLongNames() {
        inst.runOnMainSync {
            val scale = Configuration(ctx.resources.configuration).apply { fontScale = 2f }
            val large = ctx.createConfigurationContext(scale)
            val card = LayoutInflater.from(large).inflate(R.layout.recent_reading_widget, null)
            val titleView = card.findViewById<TextView>(R.id.recent_widget_title)
            val position = card.findViewById<TextView>(R.id.recent_widget_position)
            titleView.text = "海底地形测绘年度测量成果总览".repeat(8)
            val number = "第 123 页"
            position.text = "$number · " + "沿岸沉积观测断面".repeat(12)
            val density = large.resources.displayMetrics.density
            fun exact(dp: Int) = View.MeasureSpec.makeMeasureSpec((dp * density).toInt(), View.MeasureSpec.EXACTLY)
            card.measure(exact(180), exact(52))
            card.layout(0, 0, card.measuredWidth, card.measuredHeight)
            assertEquals(View.GONE, card.findViewById<View>(R.id.recent_widget_heading).visibility)
            val line = position.layout
            assertEquals(1, line.lineCount)
            assertTrue("省略号必须落在完整页码之后", line.getEllipsisStart(0) >= number.length)
            val rect = Rect()
            position.getDrawingRect(rect)
            (card as android.view.ViewGroup).offsetDescendantRectToMyCoords(position, rect)
            assertTrue("页码被上下边沿裁切 $rect", rect.top >= 0 && rect.bottom <= card.height &&
                rect.height() >= line.getLineBottom(0))
        }
    }

    @Test fun longManifestReadsOnlyTheTitleAndNoticesAtomicReplacement() {
        val contents = JSONObject().put("book", JSONObject().put("name", "东堤"))
            .put("chapters", JSONArray((1..1200).map { JSONObject().put("name", "测回-$it").put("url", "local://$it") }))
            .toString()
        var consumed = 0
        val input = object : FilterReader(StringReader(contents)) {
            override fun read(buffer: CharArray, offset: Int, length: Int): Int =
                super.read(buffer, offset, length).also { if (it > 0) consumed += it }
        }
        assertEquals("东堤", JsonReader(input).use { WidgetBookTitle.readTitle(it, false) })
        assertTrue("书名读取了 $consumed / ${contents.length} 字符", consumed < contents.length / 10)
        val path = File.createTempFile("widget-title-", ".json", ctx.cacheDir)
        val next = File(path.path + ".tmp")
        try {
            path.writeText(contents)
            assertEquals("东堤", WidgetBookTitle.read(path, false))
            next.writeText(contents.replace("东堤", "西堤"))
            check(next.setLastModified(path.lastModified()))
            check(next.renameTo(path))
            assertEquals("西堤", WidgetBookTitle.read(path, false))
        } finally { next.delete(); path.delete() }
    }

    @After fun cleanUp() {
        if (preserved.isEmpty()) return
        inst.runOnMainSync {
            val monitor = ActivityLifecycleMonitorRegistry.getInstance()
            Stage.values().filter { it != Stage.DESTROYED }.flatMap { monitor.getActivitiesInStage(it).toList() }
                .filterIsInstance<MainActivity>().forEach { it.finish() }
        }
        if (::host.isInitialized) inst.runOnMainSync { host.stopListening(); host.deleteHost() }
        if (::activity.isInitialized) activity.close()
        inst.waitForIdleSync()
        loader?.let(::releaseEngineImageLoader)
        gateway?.close()
        if (preserved.isNotEmpty()) {
            keys.forEach { SelfTestBook(it).cleanupFixtureOnly() }
            comic?.deleteRecursively()
            for ((file, backup) in preserved) {
                file.delete()
                if (backup != null) check(backup.renameTo(file))
            }
            RecentReadingWidget.refresh(ctx)
        }
    }
}
