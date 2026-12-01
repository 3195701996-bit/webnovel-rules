package com.webnovel.mobile

import android.Manifest
import android.app.Notification
import android.app.NotificationManager
import android.content.Intent
import android.content.Context
import android.content.pm.PackageManager
import android.provider.Settings
import android.graphics.Bitmap
import android.util.Base64
import android.util.Log
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.filters.SdkSuppress
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.UUID

@SdkSuppress(minSdkVersion = 33)
class ChapterNoticeDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val closedEntry = InstrumentationRegistry.getArguments().getString("noticeEntry") == "closed"
    private val ins = InstrumentationRegistry.getInstrumentation()
    private val ctx: Context get() = ins.targetContext
    private val book = "harbor020-" + UUID.randomUUID()
    private val fixture by lazy { SelfTestComic(source="baozi",comicId=book) }
    private val manager get() = ctx.getSystemService(NotificationManager::class.java)
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var upstream: PyObject
    private val checkPath = "/api/manga/favorites/check-updates/status"

    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description,35_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired=false).isNotEmpty() }
        return ui.onNode(m)
    }
    private fun tag(s: String) = wait(hasTestTag(s))
    private fun tap(s: String) = wait(hasText(s) and hasClickAction() and isEnabled()).performClick()
    private fun get(path: String) = runBlocking {
        gateway.httpText(ep.port,path).let { assertTrue("HTTP ${it.code} $path",it.ok); JSONObject(it.body) }
    }
    private fun notices() = manager.activeNotifications.filter { it.notification.channelId == ChapterNotices.CHANNEL }
    private fun asset(name: String) = ins.context.assets.open("favorite_auto_download/$name").use { it.readBytes() }
    private fun setup() {
        Assume.assumeTrue(Shell.run("getprop ro.kernel.qemu").trim() == "1" && ctx.packageName.endsWith(".inboxqa"))
        assertEquals("以未授予通知权限的隔离包启动",PackageManager.PERMISSION_DENIED,
            ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS))
        gateway = EngineGateway(ctx)
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        fixture.create()
        File(OfflineStore.runtimeDir(ctx),"manga/downloads/baozi/$book/cover.jpg").writeBytes(SelfTestComic.makeJpeg(2,224,280))
        val py = Python.getInstance()
        val module = py.getModule("types").callAttr("ModuleType","harbor_notice_fixture")
        py.getModule("builtins").callAttr("exec",asset("estuary_fixture.py").toString(Charsets.UTF_8),module.get("__dict__"))
        val pages = JSONObject()
        listOf("soundings","benchmark","handover","nightwatch").forEach {
            pages.put(it,Base64.encodeToString(asset("$it.png"),Base64.NO_WRAP))
        }
        upstream = module.callAttr("EstuarySource",book,pages.toString())
        ui.activityRule.scenario.recreate()
    }
    @After fun clean() {
        if (!::gateway.isInitialized) return
        try {
            ChapterNotices.disable(ctx)
            ui.activityRule.scenario.close()
            if (closedEntry) ins.runOnMainSync {
                ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
                    .filterIsInstance<MainActivity>().forEach { it.finish() }
            }
            if (::upstream.isInitialized) {
                runBlocking { gateway.httpDelete(ep.port,"/api/manga/favorites/baozi/$book") }
                upstream.callAttr("remove_test_files")
                upstream.callAttr("close")
            }
            fixture.cleanupFixtureOnly()
        } finally { gateway.close() }
    }
    private fun settings() {
        tag("nav_settings").performClick()
        tag("chapter_notice_switch").performScrollTo()
    }
    private fun inbox() {
        tag("nav_shelf").performClick()
        tap("收藏")
        tag("open_manga_inbox").performClick()
        tag("manga_inbox")
    }
    private fun check(failed: Boolean = false) {
        val before = get(checkPath).getDouble("finished_at")
        tag("manga_inbox").performScrollToNode(hasText("检查收藏"))
        tap("检查收藏")
        ui.waitUntil("真实收藏检查完成",45_000) {
            val status = get(checkPath)
            status.getDouble("finished_at") > before && !status.getBoolean("running") &&
                status.getInt(if (failed) "failed" else "succeeded") == 1
        }
        wait(hasText(if (failed) "检查完成 · 0 部成功，1 部失败" else "检查完成 · 1 部成功，0 部失败"))
    }
    private fun systemClick(description: String, beforeClick: (() -> Unit)? = null, matches: (AccessibilityNodeInfo) -> Boolean) {
        fun find(n: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
            if (n == null) return null
            if (n.isVisibleToUser && matches(n)) return n
            return (0 until n.childCount).firstNotNullOfOrNull { find(n.getChild(it)) }
        }
        ui.waitUntil(description,12_000) {
            var n = find(ins.uiAutomation.rootInActiveWindow)
            while (n != null && !n.isClickable) n = n.parent
            if (n == null) false else { beforeClick?.invoke(); n.performAction(AccessibilityNodeInfo.ACTION_CLICK) }
        }
    }
    private fun shot(name: String) {
        ins.uiAutomation.waitForIdle(350,5_000)
        val image = ins.uiAutomation.takeScreenshot()
        try { File(ctx.getExternalFilesDir(null),"新章-$name.png").outputStream().use { image.compress(Bitmap.CompressFormat.PNG,100,it) } }
        finally { image.recycle() }
    }

    @Test fun permissionFavoriteChecksAndRealShadeOpenTheOriginalChapter() {
        setup()
        ui.openCachedShelf()
        tag("manga_cached:baozi:$book").performClick()
        val catalog = tag("manga_detail_list")
        val favorite = hasText("收藏") and hasClickAction() and isEnabled()
        if (ui.onAllNodesWithTag("detail_summary").fetchSemanticsNodes().isNotEmpty()) {
            wait(favorite and hasAnyAncestor(hasTestTag("detail_summary"))).performScrollTo().performClick()
        } else {
            catalog.performScrollToNode(favorite)
            wait(favorite).performClick()
        }
        wait(hasText("取消收藏"))
        pressDetailBack()
        settings()
        tag("chapter_notice_switch").assertIsOff().performClick()
        systemClick("系统拒绝通知") { it.viewIdResourceName?.endsWith("/permission_deny_button") == true }
        wait(hasText("系统通知设置"))
        tag("chapter_notice_switch").assertIsOff()
        inbox()
        check()
        assertTrue(notices().isEmpty())
        pressDetailBack()
        settings()
        tag("chapter_notice_switch").performClick()
        systemClick("系统允许通知") { it.viewIdResourceName?.endsWith("/permission_allow_button") == true }
        wait(hasTestTag("chapter_notice_switch") and isOn())
        assertTrue(ChapterNotices.allowed(ctx))
        assertEquals(NotificationManager.IMPORTANCE_DEFAULT,manager.getNotificationChannel(ChapterNotices.CHANNEL).importance)
        val initial = ChapterNotices.position(ctx)!!
        shot("已授权")
        inbox()
        check()
        assertTrue(notices().isEmpty())
        upstream.callAttr("publish",1)
        check()
        ui.waitUntil("系统渠道已发出新章",40_000) { notices().size == 1 }
        val notice = notices().single()
        assertEquals("新章 · 第3话 复核吃水",notice.notification.extras.getCharSequence(Notification.EXTRA_TEXT).toString())
        assertNotNull("本地封面",notice.notification.getLargeIcon())
        val entries = get("${ChapterNotices.FEED}?after=${initial.cursor}").getJSONArray("items")
        val event = entries.getJSONObject(0)
        assertEquals("30",event.getString("chapter_id"))
        assertEquals("baozi",event.getString("source"))
        assertEquals(book,event.getString("comic_id"))
        assertEquals("favorite-chapter:" + event.getString("event_id"),notice.tag)
        val checkpoint = event.getString("cursor")
        ui.waitUntil(10_000) { ChapterNotices.position(ctx)?.cursor == checkpoint }
        check()
        assertEquals("重复检查保留原通知的发布时间",notice.postTime,notices().single().postTime)
        if (closedEntry) {
            ui.activityRule.scenario.close()
            assertTrue(ui.onAllNodesWithTag("manga_inbox").fetchSemanticsNodes(atLeastOneRootRequired=false).isEmpty())
        } else Shell.run("input keyevent KEYCODE_HOME")
        Shell.run("cmd statusbar expand-notifications")
        systemClick("从系统通知进入新章",beforeClick = { shot("系统通知") }) {
            it.text?.toString() == "新章 · 第3话 复核吃水"
        }
        val page = wait(hasTestTag("manga_pages") or hasTestTag("manga_pager"))
        page.assertIsDisplayed()
        ui.tapReaderCenterAndShowControls()
        wait(hasText("第3话 复核吃水",substring=true)).assertIsDisplayed()
        wait(hasTestTag("reader_progress_label") and hasText("1/2页",substring=true))
        ui.waitUntil("在原版本写入第三话阅读记录",12_000) {
            val history = get("/api/manga/history?source=baozi&comic_id=$book").getJSONArray("history")
            (0 until history.length()).any { i ->
                val row = history.getJSONObject(i)
                row.optString("comic_id") == book && row.optString("chapter_id") == "30"
            }
        }
        shot("直达第三话")
        ui.waitUntil(5_000) { notices().isEmpty() }
        if (ui.onAllNodesWithContentDescription("返回").fetchSemanticsNodes().isEmpty()) ui.tapReaderCenterAndShowControls()
        wait(hasContentDescription("返回") and hasClickAction()).performClick()
        inbox()
        check()
        assertTrue(notices().isEmpty())
        upstream.callAttr("disconnect")
        check(failed=true)
        assertEquals(0,get("${ChapterNotices.FEED}?after=$checkpoint").getJSONArray("items").length())
        assertTrue(notices().isEmpty())
        pressDetailBack()
        settings()
        tag("chapter_notice_switch").assertIsOn().performClick()
        tag("chapter_notice_switch").assertIsOff()
        upstream.put("offline",false)
        upstream.callAttr("publish",2)
        inbox()
        check()
        assertFalse(ChapterNotices.enabled(ctx))
        assertTrue(notices().isEmpty())
        pressDetailBack()
        settings()
        tag("chapter_notice_switch").assertIsOff().performClick()
        wait(hasTestTag("chapter_notice_switch") and isOn())
        val resumed = ChapterNotices.position(ctx)!!
        assertNotEquals(initial.subscription,resumed.subscription)
        assertNotEquals(checkpoint,resumed.cursor)
        assertEquals(0,get("${ChapterNotices.FEED}?after=${resumed.cursor}").getJSONArray("items").length())
        ins.runOnMainSync {
            ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
                .filterIsInstance<MainActivity>().single().recreate()
        }
        assertEquals(resumed,ChapterNotices.position(ctx))
        assertTrue(notices().isEmpty())
        // Restore a cursor from a different journal; obtain a new head without replaying old chapters.
        val expired = "0".repeat(32) + ".0"
        assertEquals(409,runBlocking { gateway.httpText(ep.port,"${ChapterNotices.FEED}?after=$expired").code })
        ChapterNotices.advance(ctx,resumed,expired)
        ChapterNotices.refresh()
        ui.waitUntil("更换记录后重新建立起点",10_000) { ChapterNotices.position(ctx) == resumed }
        assertTrue(notices().isEmpty())

        ctx.startActivity(Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS)
            .putExtra(Settings.EXTRA_APP_PACKAGE,ctx.packageName)
            .putExtra(Settings.EXTRA_CHANNEL_ID,ChapterNotices.CHANNEL).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        systemClick("系统设置关闭该渠道") { n ->
            n.packageName?.toString() == "com.android.settings" && n.isCheckable && n.isChecked &&
                (n.viewIdResourceName?.endsWith("/switch_widget") == true || n.className?.toString() == "android.widget.Switch")
        }
        ui.waitUntil("系统作品渠道已停用",8_000) {
            manager.getNotificationChannel(ChapterNotices.CHANNEL).importance == NotificationManager.IMPORTANCE_NONE
        }
        Shell.run("input keyevent KEYCODE_BACK")
        settings()
        wait(hasText("系统通知设置"))
        wait(hasTestTag("chapter_notice_switch") and isOff())
        assertTrue(manager.areNotificationsEnabled())
        assertTrue(manager.activeNotifications.any { it.notification.channelId != ChapterNotices.CHANNEL })
        shot("渠道单独关闭")
        Log.i("ChapterNotice020","Channel independently blocked in Settings; foreground-service notification intact; expired cursor rebaselined without replay")
        Log.i("ChapterNotice020","Original Activity closed before tap=$closedEntry; runtime denial and grant; default channel; baseline silent; local cover; unchanged check; tapped SystemUI; original chapter 30, first of two pages; failure silent; opt-out silent")
    }
}
