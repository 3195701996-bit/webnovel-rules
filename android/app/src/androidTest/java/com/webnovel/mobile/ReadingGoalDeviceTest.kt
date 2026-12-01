package com.webnovel.mobile

import android.os.SystemClock
import android.util.Log
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.util.Calendar
import java.util.TimeZone
import java.util.UUID
import kotlin.math.abs

class ReadingGoalDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()

    private fun tag(name: String) = ui.onNodeWithTag(name)
    private fun waitFor(text: String) = ui.waitUntil(15_000) { ui.onAllNodesWithText(text).fetchSemanticsNodes().isNotEmpty() }
    private fun click(text: String) = ui.onNodeWithText(text).performScrollTo().performClick()

    /** Run only on a disposable emulator with -e statsClockFixture 1. Uses the real service clock. */
    @Test fun historicalThresholdsSurviveDayChangesFailureAndTurningOffTheGoal() {
        assumeTrue("需要隔离模拟器时钟夹具", InstrumentationRegistry.getArguments().getString("statsClockFixture") == "1")
        val app = ui.activity.applicationContext
        check(app.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val book = SelfTestBook("goal-" + UUID.randomUUID(), "潮汐读数手册")
        val original = System.currentTimeMillis()
        val elapsed = SystemClock.elapsedRealtime()
        val autoTime = Shell.run("settings get global auto_time").trim()
        val noon = Calendar.getInstance().apply {
            timeInMillis = original
            set(Calendar.HOUR_OF_DAY, 12)
            set(Calendar.MINUTE, 0)
            set(Calendar.SECOND, 0)
            set(Calendar.MILLISECOND, 0)
        }
        var failSave = false
        val gateway = object : EngineGateway(app) {
            override suspend fun httpPut(port: Int, path: String, json: String, auth: Boolean): HttpText {
                if (failSave && path == "/api/reading-stats/goal") {
                    failSave = false
                    return HttpText(503, "")
                }
                return super.httpPut(port, path, json, auth)
            }
        }
        fun move(days: Int): String {
            val cal = (noon.clone() as Calendar).apply { add(Calendar.DATE, days) }
            Shell.run("cmd alarm set-time ${cal.timeInMillis}")
            assertTrue("夹具需要可调系统时间", abs(System.currentTimeMillis() - cal.timeInMillis) < 5_000)
            return dailyPlanDay()
        }
        val ledger = File(OfflineStore.runtimeDir(app), "reading-stats.sqlite3")
        val saved = File(app.cacheDir, "qa-goals-" + UUID.randomUUID() + ".sqlite3")
        var isolated = false
        try {
            // Stop the real engine before swapping the QA ledger. Other test runs may already have goals.
            val previous = runBlocking { gateway.connect() } as EngineState.Ready
            runBlocking {
                ReadingIntervals.get(app).flush(gateway, previous.endpoint.port)
                check(gateway.stopEngine())
            }
            check(!ledger.exists() || ledger.renameTo(saved))
            isolated = true
            Shell.run("settings put global auto_time 0")
            val first = move(-3)
            book.create()
            val ready = runBlocking { gateway.connect() } as EngineState.Ready
            val port = ready.endpoint.port
            val zone = TimeZone.getDefault().id
            fun report(date: String? = null) = runBlocking { readingSummary(gateway, port, StatsPeriod.Week, zone, date) }
            fun minute(end: Long) {
                val row = JSONObject().put("id", UUID.randomUUID().toString()).put("kind", "novel")
                    .put("start_ms", end - 60_000).put("end_ms", end)
                val reply = runBlocking { gateway.httpPost(port, "/api/reading-stats/intervals",
                    JSONObject().put("intervals", JSONArray().put(row)).toString()) }
                assertTrue(reply.ok)
            }
            fun open() {
                ui.waitUntil(30_000) { ui.onAllNodesWithTag("open_reading_goal").fetchSemanticsNodes().isNotEmpty() }
                tag("open_reading_goal").performScrollTo().performClick()
                ui.waitUntil(20_000) { ui.onAllNodesWithTag("goal_minutes").fetchSemanticsNodes().isNotEmpty() }
            }
            fun edit(value: String) {
                tag("goal_minutes").performScrollTo().performTextReplacement(value)
            }
            assertEquals(0L, report().total)
            assertEquals(0, report().goal.minutes)
            // A cached novel alone has no measured reading time.
            ui.setContent { MaterialTheme { AppShell(gateway, ready, "", {}) } }
            open()
            waitFor("每日目标已关闭")
            edit("1441")
            tag("save_reading_goal").assertIsNotEnabled()
            edit("1")
            failSave = true
            tag("save_reading_goal").performScrollTo().performClick()
            waitFor("目标保存失败（HTTP 503），请重试。")
            assertEquals(0, report().goal.minutes)
            tag("save_reading_goal").performScrollTo().performClick()
            waitFor("每日目标 1 分钟")
            Shell.run("input keyevent KEYCODE_BACK")
            // First Back may dismiss the on-screen keyboard.
            if (ui.onAllNodesWithText("返回书架").fetchSemanticsNodes().isNotEmpty()) click("返回书架")
            open()
            waitFor("每日目标 1 分钟")
            click("返回书架")
            waitFor("已缓存")
            ui.onNodeWithText("已缓存").performClick()
            val shelf = tag("shelf_cached_list")
            shelf.performScrollToNode(hasText(book.title))
            ui.onNode(hasText(book.title) and hasAnyAncestor(hasTestTag("shelf_cached_list"))).performClick()
            waitFor("开始阅读")
            click("开始阅读")
            waitFor(SelfTestBook.CHAPTER1_BODY_1)
            SystemClock.sleep(61_000)
            Shell.run("input keyevent KEYCODE_BACK")
            ui.waitUntil(20_000) { ui.onAllNodesWithTag("novel_chapter_body").fetchSemanticsNodes().isEmpty() }
            Shell.run("input keyevent KEYCODE_BACK")
            waitFor("最近阅读")
            ui.onNodeWithText("最近阅读").performClick()
            open()
            waitFor("今日已达标 · 1 分钟")
            assertTrue(report().days.single { it.date == first }.achieved)
            val second = move(-2)
            waitFor("$second · $zone")
            waitFor("当前连续 1 天 · 最长连续 1 天")
            edit("2")
            tag("save_reading_goal").performScrollTo().performClick()
            waitFor("每日目标 2 分钟")
            val end = System.currentTimeMillis() - 1_000
            minute(end)
            assertFalse(report().days.single { it.date == second }.achieved)
            minute(end - 60_000)
            val achieved = report(first)
            assertEquals(1, achieved.days.single { it.date == first }.minutes)
            assertEquals(2, achieved.goal.currentStreak)
            assertEquals(2, achieved.goal.achievedDays)
            val third = move(-1)
            waitFor("$third · $zone")
            waitFor("当前连续 2 天 · 最长连续 2 天")
            click("关闭目标")
            waitFor("每日目标已关闭")
            waitFor("当前连续 0 天 · 最长连续 2 天")
            waitFor("累计达标 2 天")
            val oldDay = report(second).days.single { it.date == second }
            assertTrue(oldDay.achieved)
            assertEquals(2, oldDay.minutes)
            Log.i("ReadingStatsQA", "daily goals 1/2/off: streak 1→2→0, best=2, achieved=2; prior thresholds 1/2 retained")
        } finally {
            try {
                ui.activityRule.scenario.close()
                if (isolated) {
                    runBlocking { gateway.stopEngine() }
                    check(!ledger.exists() || ledger.delete())
                    check(!saved.exists() || saved.renameTo(ledger))
                    book.cleanupFixtureOnly()
                }
            } finally {
                gateway.close()
                Shell.run("cmd alarm set-time ${original + SystemClock.elapsedRealtime() - elapsed}")
                if (autoTime == "null") Shell.run("settings delete global auto_time")
                else Shell.run("settings put global auto_time $autoTime")
            }
        }
    }
}
