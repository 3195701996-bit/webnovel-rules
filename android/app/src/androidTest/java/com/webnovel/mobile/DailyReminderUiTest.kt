package com.webnovel.mobile

import android.app.NotificationManager
import android.content.Context
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.test.*
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.SdkSuppress
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
@SdkSuppress(minSdkVersion = 33)
internal class DailyReminderUiTest : DailyPlanReaderHarness() {
    private val toggle = hasTestTag("daily_reminder_switch")
    private val nm get() = context.getSystemService(NotificationManager::class.java)
    private fun notice() = nm.activeNotifications.singleOrNull { it.tag == book.bookKey }
    private fun schedule() = get("/daily-plan/schedule?day=$today")
    private fun target() = schedule().let {
        ReminderTarget(book.bookKey, it.getInt("first_unread"), it.getString("revision"), today)
    }

    private fun clickSystemNode(packageSuffix: String, match: (AccessibilityNodeInfo) -> Boolean) {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        fun find(node: AccessibilityNodeInfo): AccessibilityNodeInfo? {
            if (match(node)) return node
            for (index in 0 until node.childCount) {
                node.getChild(index)?.let { child -> find(child)?.let { return it } }
            }
            return null
        }
        ui.waitUntil(15_000) {
            val root = automation.rootInActiveWindow ?: return@waitUntil false
            if (!root.packageName.toString().endsWith(packageSuffix)) return@waitUntil false
            var node = find(root)
            while (node != null && !node.isClickable) node = node.parent
            node?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true
        }
    }

    @Test fun bookSwitchPermissionShadeTapAndDismissal() {
        importManual()
        val plan = mutate("create", day(-4), "", 1000).parsed().getJSONObject("plan")
        val path = "/daily-plan/schedule"
        engine.submit(endpoint.port, base + path, JSONObject().put("day", today).put("action", "mark_read")
            .put("number", 1).put("revision", plan.getString("revision"))).parsed()
        val target = target()
        assertEquals(2, target.number)
        val anchor = get("$path?day=$today&number=2&revision=${target.revision}").getJSONObject("portion").getJSONObject("start")
        try {
            enterReader()
            openPlan()
            press("schedule")
            find(hasTestTag("daily_schedule_list")).performScrollToIndex(0)
            find(toggle).assertIsOff().performClick()
            if (!DailyReminders.allowed(context)) {
                clickSystemNode("permissioncontroller") { it.viewIdResourceName?.endsWith("/permission_deny_button") == true }
                find(hasText(context.getString(R.string.reminder_blocked)))
                find(toggle).assertIsOff().performClick()
                clickSystemNode("permissioncontroller") { it.viewIdResourceName?.endsWith("/permission_allow_button") == true }
            }
            find(toggle and isOn())
            ui.waitUntil(30_000) { notice() != null }
            val first = notice()!!
            assertEquals(manual.title, first.notification.extras.getString("android.title"))
            assertTrue(first.notification.extras.getString("android.text").orEmpty().contains("第 2 段"))
            val api = DailyScheduleApi(engine, endpoint.port, base, today)
            val data = runBlocking { api.list() }
            ui.runOnUiThread {
                runBlocking { DailyReminders.deliver(context, book.bookKey, data, today) { error("duplicate delivery") } }
            }
            assertEquals(first.postTime, notice()!!.postTime)
            Shell.run("cmd statusbar expand-notifications")
            clickSystemNode("systemui") { it.text?.toString() == manual.title }
            assertLanding(anchor)
            assertEquals(target, target())
            ui.waitUntil(10_000) { notice() == null }
            ui.runOnUiThread {
                runBlocking { DailyReminders.deliver(context, book.bookKey, data, today) { error("duplicate delivery") } }
            }
            assertNull(notice())
            // The normal reader remains usable after a notification launch.
            click("目录")
            find(tag("entry")).performClick()
            press("schedule")
            find(toggle and isOn()).performClick()
            find(toggle).assertIsOff()
            assertFalse(DailyReminders.enabled(context, book.bookKey))
        } finally {
            ui.runOnUiThread { DailyReminders.setEnabled(context, book.bookKey, false) }
        }
    }

    @Test fun completedPortionReplacesVisibleNoticeAndExpiresItsOldClick() {
        importManual()
        mutate("create", day(-4), "", 1000).parsed()
        // Notification permission is tested interactively by the switch test. Give this
        // independent scenario its own precondition, including when run by itself.
        Shell.run("pm grant ${context.packageName} android.permission.POST_NOTIFICATIONS")
        enterReader()
        openPlan()
        press("schedule")
        try {
            find(toggle).assertIsOff().performClick()
            ui.waitUntil(30_000) { notice() != null }
            val oldClick = notice()!!.notification.contentIntent
            val row = hasTestTag("daily_schedule_row_1")
            find(hasTestTag("daily_schedule_list")).performScrollToNode(row)
            find(row).performClick()
            find(hasTestTag("daily_schedule_mark_read")).performScrollTo().performClick()
            ui.waitUntil(30_000) {
                notice()?.notification?.extras?.getString("android.text")?.contains("第 2 段") == true
            }
            assertNotEquals(oldClick, notice()!!.notification.contentIntent)
            val before = get("/progress").toString()
            ui.runOnUiThread {
                ui.activity.startIntentSender(oldClick.intentSender, null, 0, 0, 0)
            }
            find(hasTestTag("daily_reminder_problem") and hasText(context.getString(R.string.reminder_expired)))
            ui.onNode(body).assertDoesNotExist()
            assertEquals(before, get("/progress").toString())
            click(context.getString(R.string.reminder_close))
            find(toggle and isOn()).performClick()
            ui.waitUntil(10_000) { notice() == null }
        } finally {
            ui.runOnUiThread { DailyReminders.setEnabled(context, book.bookKey, false) }
        }
    }

    private fun failedLanding(changePlan: Boolean) {
        importManual()
        mutate("create", day(-2), "", 1000).parsed()
        val target = target()
        engine.submit(endpoint.port, "$base/progress", JSONObject().put("idx", 2).put("pct", 73)
            .put("chapter_url", get("/chapter/2").getString("url"))).parsed()
        val before = get("/progress").toString()
        val measured = CompletableDeferred<Unit>()
        val release = CompletableDeferred<Unit>()
        var selectedReads = 0
        var progressWrites = 0
        val delayed = object : EngineGateway(context) {
            override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
                if (path.contains("&number=") && ++selectedReads >= 3) {
                    measured.complete(Unit)
                    release.await()
                    if (!changePlan) return HttpText(503, "{}")
                }
                return engine.httpText(port, path, auth)
            }
            override suspend fun httpPost(port: Int, path: String, json: String?, auth: Boolean): HttpText {
                if (path == "$base/progress") progressWrites++
                return engine.httpPost(port, path, json, auth)
            }
        }
        try {
            ui.runOnUiThread { DailyReminders.setEnabled(context, book.bookKey, true) }
            ui.setContent {
                CompositionLocalProvider(LocalReminderTarget provides target) {
                    MaterialTheme { NovelReaderScreen(delayed, endpoint, book.bookKey, 1, 0, onBack = {}) }
                }
            }
            ui.waitUntil(30_000) { measured.isCompleted }
            assertEquals(before, get("/progress").toString())
            if (changePlan) mutate("pause", today, target.revision).parsed()
            release.complete(Unit)
            val expected = if (changePlan) R.string.reminder_expired else R.string.reminder_unavailable
            find(hasTestTag("daily_reminder_problem") and hasText(context.getString(expected)))
            ui.onNode(body).assertDoesNotExist()
            assertEquals(before, get("/progress").toString())
            assertEquals(0, progressWrites)
        } finally {
            release.complete(Unit)
            ui.runOnUiThread { DailyReminders.setEnabled(context, book.bookKey, false) }
            delayed.close()
        }
    }

    @Test fun pauseAfterLayoutPreservesOriginalProgress() = failedLanding(changePlan = true)
    @Test fun failedFinalCheckPreservesOriginalProgress() = failedLanding(changePlan = false)
}
