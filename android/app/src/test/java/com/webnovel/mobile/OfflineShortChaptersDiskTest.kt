package com.webnovel.mobile

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException
import java.nio.file.Files
import java.nio.file.LinkOption.NOFOLLOW_LINKS
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardCopyOption.REPLACE_EXISTING
import java.nio.file.attribute.FileTime
import java.util.concurrent.TimeUnit.NANOSECONDS

class OfflineShortChaptersDiskTest {
    @get:Rule val temp = TemporaryFolder()
    private val root get() = temp.root
    private val disk = OfflineShortChaptersIndex(::fileStamp)
    private val normal = NovelReadingPace()
    private val survey = "深海测绘日志"
    private val figure = "〔插图 1〕"
    private val unavailable = "〔外部插图未收录：声呐剖面〕"

    // JVM equivalent of Android lstat. Keep inode identity when mtime and size are deliberately preserved.
    private fun fileStamp(file: File): OfflineChapterStamp? {
        val attrs = try {
            Files.readAttributes(file.toPath(), "unix:isRegularFile,dev,ino,size,lastModifiedTime,ctime", NOFOLLOW_LINKS)
        } catch (_: IOException) { return null }
        val bytes = attrs["size"] as Long
        if (attrs["isRegularFile"] != true || bytes == 0L) return null
        return OfflineChapterStamp(attrs["dev"] as Long, attrs["ino"] as Long, bytes,
            (attrs["lastModifiedTime"] as FileTime).to(NANOSECONDS), (attrs["ctime"] as FileTime).to(NANOSECONDS))
    }

    private fun dir(key: String) = File(root, "books/$key").apply { mkdirs() }
    private fun chapter(id: String, title: String) = JSONObject().put("url", "urn:survey:$id").put("name", title)
    private fun url(chapter: JSONObject) = chapter.getString("url")
    private fun cache(dir: File, chapter: JSONObject) = File(dir, OfflineStore.cacheKeyOf(url(chapter)) + ".cache")

    private fun catalog(dir: File, vararg chapters: JSONObject, title: String = survey) {
        val json = JSONObject().put("book", JSONObject().put("name", title).put("book_url", "urn:survey"))
            .put("chapters", JSONArray(chapters.asList()))
            .put("completed", JSONArray(chapters.map(::url)))
        File(dir, "_state.json").writeText(json.toString())
    }

    @Test fun mixedScriptsUseSeparateRatesAndExactMinuteBoundaries() = runBlocking {
        val dir = dir("survey")
        val mixed = chapter("watch", "夜班校准")
        val han = chapter("port", "进港复测")
        val kana = chapter("radio", "无线电记录")
        val samples = listOf(
            Triple(mixed, "海岸 surveyor’s log 2026", NovelReadingUnits(2, 3)),
            Triple(han, "𠮷野 港", NovelReadingUnits(3, 0)),
            Triple(kana, "ソナー cafe\u0301 don't", NovelReadingUnits(3, 2)),
        )
        for ((row, text, expected) in samples) {
            cache(dir, row).writeText(text)
            assertEquals(expected, NovelReadingTime.units(text, row.getString("name")))
        }
        val sizes = listOf(600, 601, 1500, 1501, 6000, 6001)
        val boundary = sizes.map { chapter("record-$it", "测深记录 $it") }
        boundary.zip(sizes).forEach { (row, n) -> cache(dir, row).writeText("潮位".repeat(n / 2) + "潮".repeat(n % 2)) }
        catalog(dir, *(samples.map { it.first } + boundary).toTypedArray())
        for (minutes in listOf(2, 5, 20)) {
            val result = disk.page(root, minutes, normal, 1, 30)
            assertEquals(sizes.filter { it <= minutes * 300 }.map { (it + 4) / 5 },
                result.items.filter { it.chapterId.contains("record-") }.map { it.seconds })
        }
        suspend fun seconds(pace: NovelReadingPace) = disk.page(root, 2, pace, 1, 30).items
            .associate { it.chapterId to it.seconds }
        val cjkSlower = seconds(NovelReadingPace(60, 120))
        val latinSlower = seconds(NovelReadingPace(120, 60))
        assertEquals(listOf(4, 3, 4), samples.map { cjkSlower[url(it.first)] })
        assertEquals(listOf(4, 2, 4), samples.map { latinSlower[url(it.first)] })
        val fastCjk = seconds(NovelReadingPace(600, 200))
        assertTrue(url(boundary[1]) in fastCjk)
    }

    @Test fun onlyUniquelyMappedStrictUtf8ProseIsReadable() = runBlocking {
        val dir = dir("bathymetry")
        val wanted = chapter("𠮷".repeat(60), "声呐标定").put("images", JSONObject().put(figure,
            JSONObject().put("file", "a".repeat(64) + ".png"))).put("unavailable_images", JSONArray().put(unavailable))
        // The engine truncates at 60 Unicode code points, including supplementary Han.
        File(dir, "𠮷".repeat(60) + ".cache").writeText("声呐标定\r\n\r\n声呐标定\r\n$figure\r\n$unavailable\r\n轮机停转。\r\n声呐标定")
        val repeated = chapter("heading", "声速剖面")
        cache(dir, repeated).writeText("声速剖面\n\n声速剖面")
        val image = chapter("chart", "航区详图").put("images", JSONObject().put(figure, JSONObject()))
            .put("unavailable_images", JSONArray().put(unavailable))
        cache(dir, image).writeText("航区详图\n$figure\n$unavailable")
        val literal = chapter("literal", "校对备忘")
        cache(dir, literal).writeText(figure) // Same literal in a different chapter is ordinary prose.
        val absent = chapter("absent", "缺页")
        val empty = chapter("empty", "空卷")
        cache(dir, empty).writeText("")
        val blank = chapter("draft", "未定稿")
        cache(dir, blank).writeText(" \u3000\n\t")
        val bad = chapter("truncated", "未完成的译稿")
        cache(dir, bad).writeBytes(("航道记录" + " ".repeat(16_000)).toByteArray() + byteArrayOf(0xc3.toByte()))
        val folder = chapter("folder", "误存为目录")
        cache(dir, folder).mkdir()
        val link = chapter("alias", "别卷链接")
        Files.createSymbolicLink(cache(dir, link).toPath(), cache(dir, literal).toPath())
        val dupe = chapter("same-url", "测深复核")
        val clash = chapter("beam/azimuth", "波束方位")
        val clash2 = chapter("beam:azimuth", "另一组方位")
        for (row in listOf(dupe, clash)) cache(dir, row).writeText("偏航修正。")
        val omitted = listOf(repeated, image, absent, empty, blank, bad, folder, link, dupe, clash, clash2)
        catalog(dir, wanted, literal, *omitted.toTypedArray(), dupe)
        File(dir, "orphan.cache").writeText("无目录归属的校订稿。")
        File(root, "book_progress.json").writeText("""{"bathymetry":{"idx":4}}""")
        fun snapshot() = root.walkTopDown().filter(File::isFile).associate {
            it.relativeTo(root).path to (it.lastModified() to it.readBytes().contentHashCode())
        }
        val before = snapshot()
        val result = disk.page(root, 2, NovelReadingPace(60, 60), 1, 30)
        assertEquals(setOf(url(literal), url(wanted)), result.items.map { it.chapterId }.toSet())
        assertEquals(8, result.items.single { it.chapterId == url(wanted) }.seconds)
        val opened = requireNotNull(disk.read(root, dir.name, url(wanted), 2, normal))
        assertEquals(listOf(figure, "轮机停转。", "声呐标定"), opened.paragraphs)
        assertEquals(setOf(figure), opened.images.keys)
        assertEquals(url(wanted), opened.url)
        val ordinary = requireNotNull(OfflineStore.readNovelSnapshotFrom(root, dir.name, opened.index))
        assertTrue(unavailable in ordinary.chapter.paragraphs)
        assertEquals(setOf(figure, unavailable), ordinary.imageMarkers)
        for (row in omitted) assertNull(url(row), disk.read(root, dir.name, url(row), 2, normal))
        assertNull(disk.read(root, "../books/${dir.name}", url(wanted), 2, normal))
        assertEquals(before, snapshot())
    }

    @Test fun sortingAndPageNumbersFollowSecondsBookTitleKeyAndCatalogOrder() = runBlocking {
        val z = chapter("transit", "渡口复测")
        val a = chapter("current", "潮汐模型")
        val quick = chapter("brief", "航线简报")
        for ((key, title) in listOf("z" to "Ａ组", "b" to "𠮷野", "a" to "Ａ组")) {
            val dir = dir(key)
            catalog(dir, z, a, quick, title = title)
            cache(dir, z).writeText("潮差")
            cache(dir, a).writeText("声速")
            if (key == "b") cache(dir, quick).writeText("港")
        }
        suspend fun page(n: Int) = disk.page(root, 2, NovelReadingPace(60, 60), n, 2)
        val pages = (1..4).map { page(it) }
        assertEquals(listOf(1, 2, 3, 4), pages.map { it.page })
        assertTrue(pages.all { it.total == 7 && it.limit == 2 })
        assertEquals(listOf("b3", "a1", "a2", "z1", "z2", "b1", "b2"),
            pages.flatMap { it.items }.map { it.bookKey + it.chapterIndex })
        assertEquals(pages[1], page(2))
        assertEquals(pages.last(), page(Int.MAX_VALUE))
    }

    @Test fun fullUrlIsResolvedAgainAfterReorderOrRemoval() = runBlocking {
        val dir = dir("station")
        val left = chapter("line/1", "海底测线")
        val right = chapter("line:2", "海底测线")
        catalog(dir, left, right)
        cache(dir, left).writeText("探针停在西端。")
        cache(dir, right).writeText("东端正在下潜。")
        val selected = disk.page(root, 2, normal, 1, 30).items.single { it.chapterId == url(right) }
        catalog(dir, right, left)
        val moved = requireNotNull(disk.read(root, selected.bookKey, selected.chapterId, 2, normal))
        assertEquals(1, moved.index)
        assertEquals("东端正在下潜。", moved.content)
        val substitute = chapter("line/2", "海底测线") // same cache filename as right
        catalog(dir, substitute, left)
        assertNull(disk.read(root, selected.bookKey, selected.chapterId, 2, normal))
        catalog(dir, right, substitute, left)
        assertNull(disk.read(root, selected.bookKey, selected.chapterId, 2, normal))
        catalog(dir, left, right)
        cache(dir, right).delete()
        assertNull(disk.read(root, selected.bookKey, selected.chapterId, 2, normal))
        assertEquals(listOf(url(left)), disk.page(root, 2, normal, 1, 30).items.map { it.chapterId })
    }

    @Test fun unchangedBodiesAreDecodedOnceIncludingInvalidFilesAndOnlyChangedUnitsAreRecomputed() = runBlocking {
        val dir = dir("traverse")
        val steady = chapter("clock", "潮汐时钟")
        val edited = chapter("drift", "时钟漂移")
        val bad = chapter("salvage", "待修数据")
        catalog(dir, steady, edited, bad)
        cache(dir, steady).writeText("轮机转速保持稳定。")
        val file = cache(dir, edited)
        file.writeText("测".repeat(600))
        cache(dir, bad).writeBytes(byteArrayOf(0xff.toByte()))
        val decoded = mutableListOf<String>()
        val index = OfflineShortChaptersIndex(::fileStamp) { decoded.add(it.name); OfflineStore.openNovelUtf8(it) }
        suspend fun query(minutes: Int, pace: NovelReadingPace = normal, page: Int = 1) =
            index.page(root, minutes, pace, page, 1)
        // Opening the normal shelf does not initialize the short-chapter index.
        OfflineStore.novelsFrom(root)
        assertTrue(decoded.isEmpty())
        listOf(2, 5, 20).map { async(Dispatchers.Default) { query(it) } }.awaitAll()
        assertEquals(3, decoded.size)
        assertEquals(2, query(2, NovelReadingPace(600, 60), 2).total)
        assertEquals(3, decoded.size)
        val next = File(dir, "replacement.tmp")
        next.writeText("go ".repeat(600)) // same byte length as the Chinese body
        Files.setLastModifiedTime(next.toPath(), Files.getLastModifiedTime(file.toPath()))
        Files.move(next.toPath(), file.toPath(), ATOMIC_MOVE, REPLACE_EXISTING)
        assertEquals(1, query(2).total)
        assertEquals(listOf(file.name), decoded.drop(3))
        catalog(dir, steady.put("images", JSONObject().put("轮机转速保持稳定。", JSONObject())), edited, bad)
        assertEquals(0, query(2).total)
        assertEquals(cache(dir, steady).name, decoded.last())
        cache(dir, bad).writeText("遥测结果重新入库。")
        val repaired = query(2)
        assertEquals(url(bad), repaired.items.single().chapterId)
        assertEquals(6, decoded.size)
        assertEquals(1, repaired.page)
    }

    @Test fun openingRechecksEditedTextAndCurrentPaceAtTheExactBudget() = runBlocking {
        val dir = dir("shuttle")
        val row = chapter("shift", "校准班次")
        catalog(dir, row)
        val file = cache(dir, row)
        file.writeText("潮".repeat(600))
        val pick = disk.page(root, 2, normal, 1, 30).items.single()
        fun open(pace: NovelReadingPace) = disk.read(root, pick.bookKey, pick.chapterId, 2, pace)
        assertNotNull(open(normal))
        assertNull(open(NovelReadingPace(299, 200)))
        file.appendText("汐")
        assertNull(open(normal))
        assertNotNull(open(NovelReadingPace(301, 200)))
        file.writeBytes("已读前缀".toByteArray() + byteArrayOf(0x80.toByte()))
        assertNull(open(normal))
        file.writeText("sonar ".repeat(400))
        assertNotNull(open(normal))
        assertNull(open(NovelReadingPace(1500, 199)))
    }

    @Test fun coarseAndroidTimestampsWaitForTheWriteSecondToPassBeforeReusingCounts() = runBlocking {
        val dir = dir("echo")
        val row = chapter("track", "航迹校正")
        catalog(dir, row)
        val file = cache(dir, row)
        file.writeText("测".repeat(600))
        var second = System.currentTimeMillis() / 1000 + 10
        var reads = 0
        val index = OfflineShortChaptersIndex(stamp = {
            val stamp = fileStamp(it)
            if (it != file) stamp else stamp?.copy(modifiedNs = 0, changedNs = second * 1_000_000_000,
                wholeSecondChangeTime = true)
        }, reader = { reads++; OfflineStore.openNovelUtf8(it) })
        suspend fun results() = index.page(root, 2, normal, 1, 30).total
        assertEquals(1, results())
        file.writeText("go ".repeat(600))
        assertEquals(0, results())
        second = System.currentTimeMillis() / 1000 - 10
        assertEquals(0, results())
        assertEquals(0, results())
        assertEquals(3, reads)
    }

    @Test fun cacheOrCatalogReplacementDuringOpenRefusesUnverifiedSnapshot() {
        val dir = dir("telemetry")
        val row = chapter("probe", "探针回收")
        catalog(dir, row)
        val file = cache(dir, row)
        file.writeText("探针深度已复核。")
        val moving = OfflineShortChaptersIndex(::fileStamp) { source ->
            OfflineStore.openNovelUtf8(source).also { catalog(dir, chapter("replacement", "替换的航次")) }
        }
        assertNull(moving.read(root, dir.name, url(row), 2, normal))
        catalog(dir, row)
        val deleted = OfflineShortChaptersIndex(::fileStamp) { source ->
            OfflineStore.openNovelUtf8(source).also { source.delete() }
        }
        assertNull(deleted.read(root, dir.name, url(row), 2, normal))
    }
}
