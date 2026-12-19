package com.webnovel.mobile

import android.content.Intent
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test

/** Keep Python shutdown blocked to verify that Android can still release the foreground service. */
class ForegroundServiceRecoveryTest {
    companion object {
        @BeforeClass @JvmStatic fun emulatorOnly() {
            assumeTrue(Shell.run("getprop ro.kernel.qemu").trim() == "1")
        }
    }

    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext

    private fun foreground(): Boolean =
        "isForeground=true" in Shell.run("dumpsys activity services ${ctx.packageName}/.LocalServerService")

    // Poll off the main thread so a regression cannot prevent the finally block from releasing the lock.
    private fun awaitSignal(timeoutMs: Long, ready: () -> Boolean) {
        val end = SystemClock.elapsedRealtime() + timeoutMs
        while (!ready()) {
            assertTrue("Service signal timed out", SystemClock.elapsedRealtime() < end)
            SystemClock.sleep(100)
        }
    }

    private fun exercise(timeout: Boolean) {
        val client = EngineGateway(ctx)
        try {
            if (!timeout) ui.waitUntil(30_000) {
                ui.onAllNodesWithText("书架").fetchSemanticsNodes().isNotEmpty()
            }
            ui.waitUntil(20_000) { foreground() }
            val before = (runBlocking { client.connect() } as EngineState.Ready).endpoint
            val runtime = Python.getInstance().getModule("server.mobile_entry").callAttr("get_runtime")
            val gate = runtime["_stop_lock"]!!
            assertTrue(gate.callAttr("acquire", false).toBoolean())
            try {
                if (timeout) Shell.run("input keyevent KEYCODE_HOME")
                else ctx.startService(Intent(ctx, LocalServerService::class.java)
                    .setAction(LocalServerService.ACTION_STOP))
                awaitSignal(if (timeout) 45_000 else 5_000) { client.interruptions()?.value != null }
                assertEquals(if (timeout) "fgs_timeout" else "user_notification",
                    client.interruptions()?.value)
                awaitSignal(2_000) { !foreground() }
                // Main looper must still dispatch work while the Python stop lock is held.
                val idle = CountDownLatch(1)
                Handler(Looper.getMainLooper()).post { idle.countDown() }
                assertTrue(idle.await(2, TimeUnit.SECONDS))
            } finally {
                gate.callAttr("release")
            }
            ui.waitUntil(20_000) { runtime["state"].toString() == "stopped" }
            if (timeout) {
                Shell.run("am start -W -a android.intent.action.MAIN -c android.intent.category.LAUNCHER " +
                    "-f 0x10200000 -n ${ctx.packageName}/.MainActivity")
            } else {
                ui.waitUntil(10_000) {
                    ui.onAllNodesWithTag("engine_banner_retry").fetchSemanticsNodes().isNotEmpty()
                }
                ui.onNodeWithTag("engine_banner_retry").performClick()
            }
            ui.waitUntil(30_000) { runtime["state"].toString() == "ready" && foreground() }
            val after = (runBlocking { client.connect() } as EngineState.Ready).endpoint
            assertNotEquals(before.instanceId, after.instanceId)
            assertTrue(runBlocking { client.httpText(after.port, "/api/books") }.ok)
        } finally {
            client.close()
        }
    }

    @Test fun notificationStopWaitsForExplicitRestart() = exercise(false)

    /** Host temporarily sets data_sync_fgs_timeout_duration to 15000 on a disposable API 35+ AVD. */
    @Test fun systemTimeoutRecoversOnReturn() {
        assumeTrue(Build.VERSION.SDK_INT >= 35 &&
            Shell.run("device_config get activity_manager data_sync_fgs_timeout_duration").trim() == "15000")
        exercise(true)
    }
}
