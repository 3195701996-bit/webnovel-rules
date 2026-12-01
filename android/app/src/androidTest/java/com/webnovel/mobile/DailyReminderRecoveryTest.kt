package com.webnovel.mobile

import android.app.NotificationManager
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.util.UUID

/** Pass reminderPhase=seed/reopen and the same reminderRun UUID across an emulator reboot. */
@RunWith(AndroidJUnit4::class)
internal class DailyReminderRecoveryTest : DailyPlanReaderHarness() {
    @Test fun futureReleaseAndBookPreferenceSurviveRestart() {
        val args = InstrumentationRegistry.getArguments()
        val phase = args.getString("reminderPhase")
        require(phase == null || phase in setOf("seed", "reopen"))
        if (phase != null) manual = SurveyManual(UUID.fromString(args.getString("reminderRun")).toString())
        val file = File(ui.activity.cacheDir, "reminder-qa-${manual.id}.json")
        val seed = if (phase == "reopen") JSONObject(file.readText()) else null
        if (seed == null) {
            importManual()
        } else {
            // Reopen the persisted key. Repacking a ZIP in a different timezone can change
            // its DOS timestamps and hash even when the source text is identical.
            check(Shell.run("getprop ro.kernel.qemu").trim() == "1")
            context = ui.activity.applicationContext
            book = SelfTestBook(seed.getString("key"))
            engine = PlanGateway(context)
            endpoint = (runBlocking { engine.connect() } as EngineState.Ready).endpoint
            engine.planPath = "$base/daily-plan"
            assertEquals(manual.title, get("").getString("name"))
        }
        val bootCount = Shell.run("settings get global boot_count").trim().toInt()
        try {
            if (seed == null) {
                mutate("create", day(2), "", 1000).parsed()
                assertFalse(DailyReminders.enabled(context, book.bookKey))
                ui.runOnUiThread { DailyReminders.setEnabled(context, book.bookKey, true) }
            } else {
                assertTrue("must cross a device reboot", bootCount > seed.getInt("boot"))
                assertEquals(seed.getString("revision"), plan().getString("revision"))
            }
            assertTrue(DailyReminders.enabled(context, book.bookKey))
            assertFalse(DailyReminders.enabled(context, manual.id))
            assertEquals(0, get("/daily-plan/schedule?day=$today").getInt("due_count"))
            assertTrue(context.getSystemService(NotificationManager::class.java).activeNotifications.none { it.tag == book.bookKey })
            if (phase == "seed") {
                ui.waitUntil(30_000) {
                    Shell.run("dumpsys alarm").contains("tag=*walarm*:${DailyReminders.ALARM}")
                }
                file.writeText(JSONObject().put("boot", bootCount).put("key", book.bookKey)
                    .put("revision", plan().getString("revision")).toString())
                keepBook = true
            }
        } finally {
            if (!keepBook) {
                ui.runOnUiThread { DailyReminders.setEnabled(context, book.bookKey, false) }
                file.delete()
            }
        }
    }
}
