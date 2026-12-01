package com.webnovel.mobile

import android.app.NotificationManager
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File

/** Seed a signed production reminder for the external, three-process lock test. */
internal class ReaderLockReminderTest : DailyPlanReaderHarness() {
    @Test fun seedDedicatedLibraryAndReminder() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".lock104qa") &&
            Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderLock104")
        importManual()
        mutate("create", day(-2), "", 1000).parsed()
        val schedule = runBlocking { DailyScheduleApi(engine, endpoint.port, base, today).list() }
        ui.runOnUiThread {
            DailyReminders.channel(context)
            DailyReminders.setEnabled(context, book.bookKey, true)
            runBlocking { DailyReminders.deliver(context, book.bookKey, schedule, today) { manual.title } }
        }
        assertTrue(context.getSystemService(NotificationManager::class.java).activeNotifications.any { it.tag == book.bookKey })
        File(context.cacheDir, "lock-reminder-title").writeText(manual.title)
        File(context.cacheDir, "lock-reminder-chapter").writeText(manual.names.first())
        keepBook = true
    }
}
