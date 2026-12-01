package com.webnovel.mobile

import org.junit.Assert.assertEquals
import org.junit.Test

class ReadingIntervalClockTest {
    private val rows = mutableListOf<Pair<Long, Long>>()
    private val clock = ReadingIntervalClock { begin, end -> rows += begin to end }

    @Test fun checkpointAndFinalTailExcludeInactiveTime() {
        clock.observe(false, 0, 1000)
        clock.observe(true, 20_000, 21_000)
        clock.observe(true, 25_000, 26_000)
        clock.observe(false, 25_800, 26_800)
        clock.observe(false, 30_000, 31_000)
        clock.observe(true, 60_000, 61_000)
        clock.observe(false, 61_000, 62_000)
        assertEquals(listOf(21_000L to 26_000L, 26_000L to 26_800L, 61_000L to 62_000L), rows)
    }

    @Test fun overdueTicksAndClockChangesDoNotBackfill() {
        clock.observe(true, 100, 1_000)
        clock.observe(true, 12_101, 13_001)
        clock.observe(true, 17_101, 48_001)
        clock.observe(true, 22_101, 5_001)
        clock.observe(true, 27_101, 10_001)
        clock.observe(false, 27_101, 10_001)
        assertEquals(listOf(5_001L to 10_001L), rows)
    }
}
