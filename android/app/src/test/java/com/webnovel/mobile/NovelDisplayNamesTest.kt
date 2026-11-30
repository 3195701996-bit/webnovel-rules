package com.webnovel.mobile

import org.junit.Assert.*
import org.junit.Test

class NovelDisplayNamesTest {
    private val station = "𠮷工"
    private val nickname = " 北岸📐站长 "

    @Test fun fieldsValidateUnicodeIndependentlyAndRetainLiteralSpaces() {
        val surveyor = "𠮷".repeat(80)
        val valid = NovelAlias(surveyor, nickname)
        val saved = NovelAliases(true, listOf(valid))
        assertEquals(saved, NovelAliases.decode(saved.encode()))
        val invalid = listOf("", "\u00a0\u3000", surveyor + "站", "北\u007f岸", "北\u0085岸", "北\u2028岸",
            "北\u2029岸", "北\ud800", "\udc00岸") + (0..31).map { "测${it.toChar()}站" }
        for (field in invalid) {
            assertThrows(IllegalArgumentException::class.java) { NovelAliases(true, listOf(valid.copy(source = field))) }
            assertThrows(IllegalArgumentException::class.java) { NovelAliases(true, listOf(valid.copy(display = field))) }
        }
    }

    @Test fun disabledRulesCountTowardTheLimitAndDuplicateSourcesAreCaseSensitive() {
        val rows = (1..32).map { NovelAlias("站$it", "控制点$it", enabled = false) }
        val full = NovelAliases(true, rows)
        assertEquals(32, full.rules.size)
        assertTrue(full.active.isEmpty())
        assertThrows(IllegalArgumentException::class.java) { full.copy(rules = rows + NovelAlias("东岸", "测站")) }
        assertThrows(IllegalArgumentException::class.java) { full.copy(rules = listOf(rows.first(), rows.first().copy(display = "新站"))) }
        assertEquals(2, NovelAliases(true, listOf(NovelAlias("Lin", "林工"), NovelAlias("lin", "林队"))).active.size)
    }

    @Test fun searchSerializesOnlyActiveNamesAndRestoresOlderEntries() {
        val legacy = """{"enabled":false,"aliases":[{"source":"𠮷工","display":" 北岸📐站长 "},{"source":"岸点","display":"A-2","enabled":false}]}"""
        val disabled = NovelAliases.decode(legacy)
        assertTrue(disabled.rules.first().enabled)
        assertNull(disabled.searchBody("📐", "", NovelHanMode.Traditional))
        val enabled = NovelAliases.decode(disabled.copy(enabled = true).encode())
        val input = " 📐  "
        val body = enabled.searchBody(enabled.searchQuery(input), "page2", NovelHanMode.Traditional)!!
        assertEquals(setOf("q", "cursor", "han", "aliases"), body.keys().asSequence().toSet())
        assertEquals("s2t", body.getString("han"))
        assertEquals(input, body.getString("q"))
        assertEquals("page2", body.getString("cursor"))
        assertEquals(1, body.getJSONArray("aliases").length())
        val rule = body.getJSONArray("aliases").getJSONObject(0)
        assertEquals(setOf("source", "display"), rule.keys().asSequence().toSet())
        assertEquals(station, rule.getString("source"))
        assertEquals(nickname, rule.getString("display"))
        val off = enabled.copy(rules = enabled.rules.map { it.copy(enabled = false) })
        for (legacyGet in listOf(off, disabled, NovelAliases(enabled = true))) {
            assertNull(legacyGet.searchBody(input, "", NovelHanMode.Traditional))
            assertEquals("📐", legacyGet.searchQuery(input))
        }
        assertEquals(off, NovelAliases.decode(off.encode()))
        assertEquals(NovelAliases(), NovelAliases.decode(null))
    }

    @Test fun longestOriginalLiteralWinsAndOnlyUnmatchedSpansReachHan() {
        val field = "测A.B北岸测A.B ab a.b A?B 北岸"
        val slices = mutableListOf<String>()
        val transform = NovelDisplayTransform(listOf(
            NovelAlias("A.B", "北岸"), NovelAlias("A.B北岸", " 测量员 "),
            NovelAlias(".B北岸测", "不应选用"), NovelAlias("北岸", "N"),
        )) { original -> slices.add(original); original.replace("测", "測") }
        assertEquals("測 测量员 測北岸 ab a.b A?B N", transform.paragraph(field).text)
        assertEquals(listOf("测", "测", " ab a.b A?B "), slices)
    }

    @Test fun readerCatalogMatchesBothLabelsAndKeepsEachOriginalAnchor() {
        val heading = "${station}测线"
        val entries = listOf(
            PublicationEntry(heading, PublicationAnchor(3, "survey/line", "first", -1)),
            PublicationEntry(heading, PublicationAnchor(8, "survey/return", "second", 2)),
            PublicationEntry("仪器复核", PublicationAnchor(9, "survey/check", "third", 0)),
        )
        val transform = NovelDisplayTransform(listOf(NovelAlias(station, nickname))) { it.replace("测线", "測線") }
        val labels = entries.associate { it.label to transform.paragraph(it.label).text }
        assertEquals(nickname + "測線", labels[heading])
        for (query in listOf(station, "北岸📐", "測線", "测线")) {
            val matches = filterPublicationEntries(entries, query, labels)
            assertEquals(entries.take(2), matches)
            assertSame(entries[0], matches.first())
            assertEquals(heading, matches.last().label)
        }
    }

    @Test fun figureTokensRemainAddressableWhileAltAndUnavailableNotesAreDisplayed() {
        val marker = "〔插图 1〕"
        val heading = "${station}测线"
        val figure = NovelIllustration("survey-plate.png", "${station}测绘的北岸控制网", 240, 160, false)
        val note = "〔外部插图未收录：${station}的补测草图〕"
        val chapter = ChapterContent(1, heading, true, "$marker\n$note", null, null, 1,
            url = "survey/plate", revision = "local", images = mapOf(marker to figure), imageMarkers = setOf(marker, note))
        val transform = NovelDisplayTransform(listOf(NovelAlias(station, nickname), NovelAlias("插图", "图版"))) {
            it.replace("测", "測")
        }
        val body = chapter.paragraphs.map { transform.paragraph(it, chapter.images.keys).text }
        assertSame(figure, chapter.images[body.first()])
        assertEquals("〔外部图版未收录：${nickname}的补測草图〕", body.last())
        assertEquals("${nickname}測绘的北岸控制网", transform.paragraph(figure.alt).text)
        val title = transform.paragraph(chapter.name)
        val raw = title.sourceOffset(title.text.indexOf("📐"))
        val position = PublicationPosition(PublicationAnchor(1, chapter.url, chapter.revision, -1), raw)
        assertTrue(position.matchesText(chapter))
        assertEquals(0, raw)
        assertEquals(0, title.displayOffset(raw))
        assertEquals(heading, chapter.jumpPoint(position).title)
        assertEquals(note, chapter.paragraphs.last())
    }

    @Test fun expandingAndContractingAdjacentNamesMapEveryInteriorEdgeToTheOriginalName() {
        val short = "高程复核员"
        val raw = "🧭㓆𠗣" + station + short + "测线𠮷。"
        val transform = NovelDisplayTransform(listOf(NovelAlias(station, nickname), NovelAlias(short, "甲"))) {
            it.replace("㓆𠗣", "𠗣㓆").replace("测线", "測線")
        }
        val line = transform.paragraph(raw)
        assertEquals("🧭𠗣㓆" + nickname + "甲測線𠮷。", line.text)
        val rawName = raw.indexOf(station)
        val shownName = line.text.indexOf(nickname)
        val shownEnd = shownName + nickname.length
        val rawEnd = rawName + station.length
        for (inside in shownName + 1 until shownEnd) {
            assertEquals(rawName, line.sourceOffset(inside))
            assertEquals(rawEnd, line.sourceOffset(inside, end = true))
        }
        assertEquals(shownName, line.displayOffset(rawEnd - 1))
        assertEquals(shownEnd, line.displayOffset(rawEnd - 1, end = true))
        assertEquals(rawEnd, line.sourceOffset(shownEnd))
        assertEquals(shownEnd, line.displayOffset(rawEnd, end = true))
        assertEquals(shownEnd, line.displayOffset(rawEnd + 2))
        assertEquals(shownEnd + 1, line.displayOffset(rawEnd + 2, end = true))
        for (rawEdge in listOf(0, 2, 3, rawName, rawEnd, rawEnd + short.length, raw.indexOf("𠮷。"), raw.length)) {
            assertEquals(rawEdge, line.sourceOffset(line.displayOffset(rawEdge)))
        }
        assertEquals(4, line.displayOffset(3)) // Two adjacent Han characters traded UTF-16 widths.
        assertEquals(2, line.sourceOffset(3))
        assertEquals(3, line.sourceOffset(3, end = true))
        assertEquals(line.text.length, line.displayOffset(Int.MAX_VALUE))
        assertEquals(0, line.sourceOffset(-1))
    }

    @Test fun aPartialDisplayHitAndLongPressProduceVerifiedSourceExcerpts() {
        val raw = "🧭测区由${station}复核标高。"
        val chapter = ChapterContent(1, "成人测绘班水准复核", true, raw, null, null, 1,
            url = "survey-local/level-1", revision = "revision-1")
        val line = NovelDisplayTransform(listOf(NovelAlias(station, nickname)), null).paragraph(chapter.paragraphs.single())
        val inside = line.text.indexOf("📐")
        val start = line.sourceOffset(inside)
        val end = line.sourceOffset(inside + "📐".length, end = true)
        val source = chapter.referenceSource(0, start)!!
        assertEquals(raw.codePointCount(0, raw.indexOf(station)), source.anchor().getInt("start"))
        assertEquals(station + "复核标高。", source.preview)
        val quote = raw.substring(start, end)
        assertEquals(station, quote)
        val target = chapter.verifiedExcerpt(0, source.start, quote)!!
        assertEquals(nickname, line.text.substring(line.displayOffset(target.character),
            line.displayOffset(target.character + target.quote.length, end = true)))
        val plain = NovelDisplayTransform(emptyList(), null).paragraph(chapter.paragraphs.single())
        assertEquals(station, plain.text.substring(plain.displayOffset(start), plain.displayOffset(end, end = true)))
        assertEquals(raw, chapter.content)
    }
}
