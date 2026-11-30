package com.webnovel.mobile

import org.junit.Assert.*
import org.junit.Test

class NovelReadingTimeTest {
    @Test fun multilingualSurveyLogUsesCodePointsAndWholeWords() {
        val vectors = mapOf(
            "海岸 surveyor’s log 2026" to NovelReadingUnits(2, 3),
            "𠮷野 港" to NovelReadingUnits(3, 0),
            "レーザー 수심 〆〇" to NovelReadingUnits(8, 0),
            "l'écho Cafe\u0301 Ⅲ ²" to NovelReadingUnits(0, 4),
            "⛰️ … ， · ' ’ \u0301" to NovelReadingUnits(0, 0),
            "datum''grid A’'B 3D\u0301axis" to NovelReadingUnits(0, 5),
            "측점Δ42\uD884\uDF50" to NovelReadingUnits(3, 1),
        )
        for ((text, units) in vectors) assertEquals(text, units, NovelReadingTime.units(listOf(text)))
    }

    @Test fun cacheHeadingAndOnlyDeclaredStandaloneImageRowsAreExcluded() {
        val title = "港区测量"
        val image = "〔插图 2〕"
        val raw = "港区测量\r\n\r\n1. 港区测量\r\n$image\r\n海岸 surveyor’s log 2026\n港区测量\n〔插图 1〕"
        val paragraphs = NovelReadingTime.bodyParagraphs(raw, title)
        assertEquals(listOf(image, "海岸 surveyor’s log 2026", title, "〔插图 1〕"), paragraphs)
        assertEquals(NovelReadingUnits(8, 4), NovelReadingTime.units(raw, title, setOf(image)))
        assertEquals(NovelReadingUnits(0, 0), NovelReadingTime.units("$title\n$image", title, setOf(image)))
        assertEquals(NovelReadingUnits(6, 1), NovelReadingTime.units(listOf("参照${image}复核"), setOf(image)))
    }

    @Test fun utf16LinePositionCountsConsumedUnitsAcrossParagraphsAndAtEnd() {
        val index = NovelReadingIndex(listOf("𠮷野 港", "水深图", "海岸 surveyor’s log 2026"), setOf("水深图"))
        assertEquals(NovelReadingUnits(5, 3), index.total)
        assertEquals(NovelReadingUnits(0, 0), index.read(-1, 500))
        assertEquals(NovelReadingUnits(1, 0), index.read(0, 2))
        assertEquals(NovelReadingUnits(3, 0), index.read(1, 20))
        assertEquals(NovelReadingUnits(5, 0), index.read(2, 8))
        assertEquals(NovelReadingUnits(5, 1), index.read(2, 13))
        assertEquals(index.total, index.read(3, 0))
    }

    @Test fun secondsAndMinutesRoundUpOnlyAfterCombiningBothScripts() {
        val pace = NovelReadingPace()
        assertEquals(300, pace.cjkCpm)
        assertEquals(200, pace.wpm)
        for (minutes in listOf(2, 5, 20)) {
            val units = NovelReadingUnits(150 * minutes, 100 * minutes)
            assertEquals(minutes * 60L, units.estimatedSeconds(pace))
            val over = (units + NovelReadingUnits(1, 0)).estimatedSeconds(pace)
            assertEquals(minutes * 60L + 1, over)
            assertEquals(minutes + 1L, (over + 59) / 60)
        }
        assertEquals(1L, NovelReadingUnits(1, 1).estimatedSeconds(pace))
        assertEquals(0L, NovelReadingUnits(0, 0).estimatedSeconds(pace))
        assertEquals(3L, NovelReadingUnits(2, 1).estimatedSeconds(NovelReadingPace(50, 1500)))
        assertTrue(NovelReadingUnits(Int.MAX_VALUE, Int.MAX_VALUE).estimatedSeconds(NovelReadingPace(50, 50)) > Int.MAX_VALUE)
    }

    @Test fun calibrationExcludesPausedTimeAndProgressAndDoesNotCountRereading() {
        val session = NovelReadingSample()
        fun rest(count: Int) = NovelReadingUnits(count, 0)
        session.resume(1000, rest(300))
        session.observe(rest(250))
        session.observe(rest(290))
        session.pause(16_000, rest(260))
        assertNull(session.suggestion(NovelReadingPace()))
        session.observe(rest(195)) // position changed behind a panel
        session.resume(616_000, rest(195))
        session.pause(631_000, rest(145))
        assertEquals(30_000, session.elapsedMs)
        assertEquals(rest(100), session.read)
        assertEquals(NovelReadingPace(200, 200), session.suggestion(NovelReadingPace()))
    }

    @Test fun calibrationStartsOnFocusAndResumeAndSurvivesMissingLayoutAtPause() {
        val all = NovelReadingUnits(600, 200)
        val tail = NovelReadingUnits(0, 200)
        val session = NovelReadingSample()
        session.update(0, false, all) // RESUMED, still waiting for window focus
        assertFalse(session.running)
        session.update(1_000, true, all)
        session.update(16_000, false, null) // layout may be unavailable as the window stops
        session.update(616_000, false, all) // resumed without focus
        assertFalse(session.running)
        session.update(617_000, true, all)
        session.update(662_000, true, tail)
        session.update(662_000, false, tail) // settings opened
        session.update(962_000, false, tail)
        assertEquals(60_000, session.elapsedMs)
        assertEquals(NovelReadingUnits(600, 0), session.read)
        assertEquals(NovelReadingPace(600, 200), session.suggestion(NovelReadingPace()))
    }

    @Test fun sparseAndMixedSamplesReflectOnlyEvidenceAvailable() {
        val session = NovelReadingSample()
        session.resume(0, NovelReadingUnits(20, 10))
        session.pause(60_000, NovelReadingUnits(5, 10))
        assertNull(session.suggestion(NovelReadingPace()))
        session.resume(600_000, NovelReadingUnits(5, 10))
        session.pause(600_001, NovelReadingUnits(0, 0))
        assertEquals(NovelReadingPace(50, 50), session.suggestion(NovelReadingPace()))
        val wordOnly = NovelReadingSample()
        wordOnly.resume(0, NovelReadingUnits(5, 100))
        wordOnly.pause(60_000, NovelReadingUnits(5, 0))
        assertEquals(NovelReadingPace(300, 100), wordOnly.suggestion(NovelReadingPace()))
    }
}
