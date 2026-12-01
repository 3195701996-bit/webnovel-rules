package com.webnovel.mobile

import java.time.Instant
import java.util.TimeZone
import org.junit.Assert.*
import org.junit.Test

class DailyReminderTest {
    private fun next(now: String, zone: String, due: String?): Instant {
        val millis = Instant.parse(now).toEpochMilli()
        val tz = TimeZone.getTimeZone(zone)
        return Instant.ofEpochMilli(nextReminderTime(dailyPlanDay(millis, tz), due, millis, tz))
    }

    @Test fun midnightUsesCurrentZoneAndDaylightSaving() {
        val before = "2026-03-08T05:10:00Z"
        assertEquals(Instant.parse("2026-03-09T04:00:00Z"), next(before, "America/New_York", null))
        assertEquals(Instant.parse("2026-03-08T16:00:00Z"), next(before, "Asia/Shanghai", "2026-03-07"))
        assertEquals(Instant.parse("2026-11-02T05:00:00Z"), next("2026-11-01T04:10:00Z", "America/New_York", "2026-11-01"))
        assertEquals(Instant.parse("2026-03-11T04:00:00Z"), next(before, "America/New_York", "2026-03-11"))
    }

    @Test fun onlyExactFirstOutstandingInstallmentMayOpen() {
        val target = ReminderTarget("epub", 21, "r", "2026-12-01")
        val row = DailyScheduleItem(21, 200, target.day, read = false, available = true)
        val s = DailySchedule("r", DailyPlanStatus.Active, 25, 20, 21, 1, target.day, 2, 2, listOf(row), null)
        assertTrue(s.matchesReminder(target))
        for (other in listOf(s.copy(revision = "changed"), s.copy(firstUnread = 22), s.copy(dueCount = 0),
            s.copy(status = DailyPlanStatus.Paused), s.copy(status = DailyPlanStatus.Done),
            s.copy(items = listOf(row.copy(read = true))), s.copy(items = listOf(row.copy(available = false))))) {
            assertFalse(other.matchesReminder(target))
        }
    }
}
