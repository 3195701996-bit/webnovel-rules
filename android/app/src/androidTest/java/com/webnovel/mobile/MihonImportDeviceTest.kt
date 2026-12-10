package com.webnovel.mobile

import android.content.ContentValues
import android.net.Uri
import android.provider.MediaStore
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import java.io.File
import org.junit.After
import org.junit.Rule
import org.junit.Test
import java.util.UUID

class MihonImportDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private val documents = mutableListOf<Uri>()
    private val suffix = UUID.randomUUID().toString().take(8)

    private fun node(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(matcher.description, 40_000) { ui.onAllNodes(matcher).fetchSemanticsNodes().isNotEmpty() }
        return ui.onAllNodes(matcher).onFirst()
    }

    private fun click(label: String) = node(hasText(label) and hasClickAction() and isEnabled()).performClick()

    private fun open() {
        check(inst.targetContext.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        click("设置")
        node(hasText("备份与恢复") and hasClickAction()).performScrollTo().performClick()
        node(hasText("从其他阅读器导入") and hasClickAction()).performScrollTo().performClick()
    }

    private fun create(name: String, mime: String, bytes: ByteArray): String {
        val resolver = inst.targetContext.contentResolver
        val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, mime)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }))
        documents.add(uri)
        requireNotNull(resolver.openOutputStream(uri)).use { it.write(bytes) }
        resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
        return requireNotNull(resolver.query(uri, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME), null, null, null)).use {
            check(it.moveToFirst())
            it.getString(0)
        }
    }

    private fun pick(name: String?) {
        inList(hasText("选择阅读器备份") and hasClickAction() and isEnabled()).performClick()
        val system = inst.uiAutomation
        ui.waitUntil(15_000) { system.rootInActiveWindow?.packageName?.toString()?.endsWith("documentsui") == true }
        system.waitForIdle(200, 5000)
        if (name == null) {
            Shell.run("input keyevent KEYCODE_BACK")
        } else {
            if (system.rootInActiveWindow?.findAccessibilityNodeInfosByText(name).orEmpty().none { it.text?.toString() == name }) {
                ui.pickDocumentNode { it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹") }
                ui.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
            }
            ui.pickDocumentNode { it.text?.toString() == name }
        }
        ui.waitUntil(15_000) { system.rootInActiveWindow?.packageName == inst.targetContext.packageName }
    }

    private fun inList(matcher: SemanticsMatcher): SemanticsNodeInteraction {
        val list = ui.onNodeWithTag("mihon_list")
        ui.waitUntil(matcher.description, 25_000) { runCatching { list.performScrollToNode(matcher) }.isSuccess }
        return ui.onNode(matcher and hasAnyAncestor(hasTestTag("mihon_list")))
    }

    @Test fun selectiveMergeAndRetryAfterConcurrentEdit() {
        open()
        val gateway = EngineGateway(inst.targetContext)
        val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val root = OfflineStore.runtimeDir(inst.targetContext)
        val first = UUID.randomUUID().toString()
        val second = UUID.randomUUID().toString()
        val intro = UUID.randomUUID().toString()
        val gap = UUID.randomUUID().toString()
        val last = UUID.randomUUID().toString()
        val unknown = UUID.randomUUID().toString()
        val titles = mapOf(first to "河岸手记", second to "潮汐手记")
        val group = "海图-$suffix"
        val conflictName = "航行-$suffix"
        fun shelf(body: JSONObject) = runBlocking { gateway.httpPost(ep.port, "/api/shelves", body.toString()).parsed() }
        fun cache(key: String) = File(root, "manga/_cache/mangadex/$key")
        fun progress(key: String) {
            val body = JSONObject().put("source", "mangadex").put("comic_id", key).put("title", titles.getValue(key))
                .put("chapter_id", last).put("chapter_label", "第三话").put("idx", 2).put("pos", "第三话 P2")
            runBlocking { gateway.httpPost(ep.port, "/api/manga/history", body.toString()).parsed() }
        }
        fun record(file: String, key: String): JSONObject? {
            val f = File(root, "manga/$file")
            return if (f.isFile) JSONObject(f.readText()).optJSONObject("mangadex:$key") else null
        }
        fun checkHistory(key: String) {
            val row = requireNotNull(record("_history.json", key))
            assertEquals(last, row.getString("chapter_id"))
            val ids = row.getJSONArray("read_chapter_ids")
            assertEquals(setOf(last, intro), (0 until ids.length()).map { ids.getString(it) }.toSet())
        }
        fun belongs(key: String): Boolean {
            val rows = runBlocking {
                gateway.httpText(ep.port, "/api/shelves?manual_only=1&kind=manga&source=mangadex&key=$key").parsed()
            }.getJSONArray("groups")
            return (0 until rows.length()).map { rows.getJSONObject(it) }.any { it.getString("name") == group && it.getBoolean("contains") }
        }
        try {
            val fixture = MihonBackupFixture().apply {
                source(41, "MangaDex")
                source(42, "Drawing board")
                group(1, group)
                group(2, conflictName)
                for ((key, title) in titles) {
                    val entries = JSONArray()
                    for ((id, label) in listOf(intro to "第一话", gap to "第二话 海风", last to "第三话")) {
                        entries.put(JSONObject().put("id", id).put("name", label))
                    }
                    check(cache(key).mkdirs())
                    File(cache(key), "_info_full.json").writeText(JSONObject().put("ts", System.currentTimeMillis() / 1000.0)
                        .put("data", JSONObject().put("id", key).put("title", title).put("chapters", entries)).toString())
                    work(41, "/manga/$key", title) {
                        number(17, 1)
                        if (key == second) number(17, 2)
                        message(16) { text(1, "/chapter/$intro"); text(2, "第一话"); number(4, 1); number(6, 2) }
                        message(16) { text(1, "/chapter/$unknown"); text(2, "第二话 山路"); number(4, 1) }
                        message(104) { text(1, "/chapter/$intro"); number(2, 1_680_000_000_000L) }
                    }
                }
                work(42, "/external/$suffix", "失配画集")
            }
            progress(first)
            val filename = create("harbour-$suffix.tachibk", "application/octet-stream", fixture.compressed())
            pick(filename)
            node(hasText("确认导入（0）")).assertIsNotEnabled()
            inList(hasText("失配画集") and isToggleable()).assertIsNotEnabled()
            inList(hasText("收藏") and isToggleable()).performClick()
            inList(hasText("全选可导入作品") and hasClickAction()).performClick()
            assertFalse(belongs(first))
            assertNull(record("_favorites.json", first))
            progress(second)
            val smart = shelf(JSONObject().put("op", "create").put("name", conflictName)
                .put("rule", JSONObject().put("kind", "manga").put("q", "海图")))
            click("确认导入（2）")
            inList(hasText("已导入 1 部 · 无需变更 0 部 · 待重试 1 部"))
            checkHistory(first)
            assertTrue(belongs(first))
            assertFalse(belongs(second))
            assertNull(record("_favorites.json", first))
            shelf(JSONObject().put("op", "delete").put("id", smart.getString("id")).put("revision", smart.getInt("revision")))
            click("重新预览失败项")
            inList(hasText(titles.getValue(second)) and isToggleable()).assertIsOn()
            inList(hasText("可选择 1 部，共 1 部"))
            click("确认导入（1）")
            inList(hasText("已导入 2 部 · 无需变更 0 部 · 待重试 0 部"))
            checkHistory(second)
            assertTrue(belongs(second))
            assertNull(record("_favorites.json", second))

            // A new file selection starts a separate review. Enable just favorites this time.
            pick(filename)
            for (label in listOf("分组", "已读章节", "续读位置"))
                inList(hasText(label) and isToggleable()).performClick()
            inList(hasText("全选可导入作品")).performClick()
            click("确认导入（2）")
            inList(hasText("已导入 2 部 · 无需变更 0 部 · 待重试 0 部"))
            for (key in titles.keys) {
                assertNotNull(record("_favorites.json", key))
                checkHistory(key)
            }
            pick(filename)
            inList(hasText("全选可导入作品")).performClick()
            click("确认导入（2）")
            inList(hasText("已导入 0 部 · 无需变更 2 部 · 待重试 0 部"))
        } finally {
            val all = runBlocking { gateway.httpText(ep.port, "/api/shelves?include_hidden=1").parsed() }.getJSONArray("groups")
            for (i in 0 until all.length()) {
                val g = all.getJSONObject(i)
                if (g.getString("name") in setOf(group, conflictName)) shelf(JSONObject().put("op", "delete")
                    .put("id", g.getString("id")).put("revision", g.getInt("revision")))
            }
            gateway.close()
            for (name in listOf("_history.json", "_favorites.json")) {
                val file = File(root, "manga/$name")
                if (file.isFile) {
                    val map = JSONObject(file.readText())
                    for (key in titles.keys) map.remove("mangadex:$key")
                    file.writeText(map.toString())
                }
            }
            for (key in titles.keys) cache(key).deleteRecursively()
        }
    }

    @Test fun changedFileRequiresFreshPreviewAndOversizeCannotBeApplied() {
        open()
        val resolver = inst.targetContext.contentResolver
        val root = OfflineStore.runtimeDir(inst.targetContext)
        val key = UUID.randomUUID().toString()
        fun backup(title: String) = MihonBackupFixture().apply {
            source(11, "MangaDex")
            work(11, "/manga/$key", title)
        }.compressed()
        val name = create("revised-$suffix.proto.gz", "application/gzip", backup("旧画集"))
        val uri = documents.last()
        pick(name)
        inList(hasText("旧画集") and isToggleable()).performClick()
        requireNotNull(resolver.openOutputStream(uri, "wt")).use { it.write(backup("新版画集")) }
        click("确认导入（1）")
        inList(hasText("备份文件或来源对应已变化，请重新预览", substring = true))
        val fav = File(root, "manga/_favorites.json")
        assertFalse(fav.isFile && JSONObject(fav.readText()).has("mangadex:$key"))
        click("重新预览失败项")
        inList(hasText("新版画集") and isToggleable()).assertIsOn()
        val large = create("large-$suffix.tachibk","application/octet-stream",byteArrayOf(0))
        requireNotNull(resolver.openFileDescriptor(documents.last(), "rw")).use {
            android.system.Os.ftruncate(it.fileDescriptor, (32L shl 20) + 1)
        }
        pick(large)
        inList(hasText("备份超过 32 MiB", substring = true))
        node(hasText("确认导入（0）")).assertIsNotEnabled()
        assertFalse(fav.isFile && JSONObject(fav.readText()).has("mangadex:$key"))
    }

    @Test fun importSharedTidesFixtureViaSaf() {
        val stem = "11111111-2222-4333-8444-000000000"
        verifyExternalLibrary("mihon-library.tachibk", "潮汐图录", "海洋", stem + "100",
            listOf(stem + "001", stem + "002", stem + "003"), listOf("海湾", "灯塔", "礁石"), 7, 1,
            unsupported = "同名的其他版本")
    }

    @Test fun importOfficialMihonExportViaSaf() {
        verifyExternalLibrary("mihon-0.21.3-harbour.tachibk", "Harbour Ledger 078", "Harbour Charts",
            "f5c944dc-722a-56a8-a27f-c8cd33e2f9b0",
            listOf("80afe3fa-d86a-5710-accb-db9f73b38bf3", "0e242dd1-7ee4-5210-853e-c029d962ee95",
                "9398caef-0315-5831-ab24-a95417888e28"), listOf("Tide 1", "Tide 2", "Tide 3"), 2, 0)
    }

    @Test fun importOfficialSuwayomiExportWithExplicitSourceViaSaf() {
        verifyExternalLibrary("suwayomi-2.4.2373-harbour.tachibk", "Harbour Suwayomi 078", "Suwayomi Harbour",
            "76baaf07-5678-4e79-b345-000000000078",
            (1..3).map { "76baaf07-5678-4e79-b345-" + it.toString().padStart(12, '0') },
            listOf("Tide 1", "Tide 2", "Tide 3"), 2, 0, confirmSource = true)
    }

    private fun verifyExternalLibrary(asset: String, title: String, group: String, key: String,
                                      ids: List<String>, labels: List<String>, page: Int, unmatched: Int,
                                      unsupported: String? = null, confirmSource: Boolean = false) {
        open()
        val root = OfflineStore.runtimeDir(inst.targetContext)
        val cache = File(root, "manga/_cache/mangadex/$key")
        val identity = "mangadex:$key"
        val gateway = EngineGateway(inst.targetContext)
        val ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        fun get(path: String) = runBlocking { gateway.httpText(ep.port, path).parsed() }
        fun store(name: String) = File(root, "manga/$name").let { if (it.isFile) JSONObject(it.readText()) else JSONObject() }
        fun groups(): List<JSONObject> {
            val all = get("/api/shelves?manual_only=1&kind=manga&source=mangadex&key=$key").getJSONArray("groups")
            return (0 until all.length()).map { all.getJSONObject(it) }.filter { it.getString("name") == group }
        }
        val names = listOf("_history.json", "_favorites.json")
        val before = names.associateWith { store(it).keys().asSequence().toSet() }
        check(before.values.none { identity in it } && groups().isEmpty() && !cache.exists())
        try {
            val bytes = inst.context.assets.open(asset).use { it.readBytes() }
            pick(create("$suffix-$asset", "application/octet-stream", bytes))
            if (confirmSource) {
                fun bind(current: String, next: String) {
                    inList(hasText(current) and hasClickAction() and hasAnyAncestor(hasTestTag("mihon_source_2499283573021220255"))).performClick()
                    click(next)
                    inList(hasText("选择阅读器备份") and hasClickAction() and isEnabled())
                }
                inList(hasText(title) and isToggleable()).assertIsNotEnabled()
                bind("暂不指定", "拷贝漫画")
                inList(hasText(title) and isToggleable()).assertIsNotEnabled()
                bind("拷贝漫画", "MangaDex")
                inList(hasText(title) and isToggleable()).assertIsEnabled().performClick()
                bind("MangaDex", "暂不指定")
                inList(hasText(title) and isToggleable()).assertIsNotEnabled().assertIsOff()
                bind("暂不指定", "MangaDex")
            }
            inList(hasText(title) and isToggleable()).assertIsOff()
            inList(hasText("已读可匹配 2 话 · 未匹配 ${unmatched} 话") and hasText(title))
            if (unsupported != null) inList(hasText(unsupported) and isToggleable()).assertIsNotEnabled()
            inList(hasText(title) and isToggleable()).performClick()
            assertTrue(names.all { store(it).keys().asSequence().toSet() == before[it] })
            assertTrue(groups().isEmpty())
            click("确认导入（1）")
            inList(hasText("已导入 1 部 · 无需变更 0 部 · 待重试 0 部"))
            for (name in names) assertEquals(before.getValue(name) + identity, store(name).keys().asSequence().toSet())
            assertEquals(title, store("_favorites.json").getJSONObject(identity).getString("title"))
            assertTrue(groups().single().getBoolean("contains"))
            val history = store("_history.json").getJSONObject(identity)
            val read = history.getJSONArray("read_chapter_ids")
            assertEquals(setOf(ids.first(), ids.last()), (0 until read.length()).map { read.getString(it) }.toSet())
            assertEquals(ids.last(), history.getString("chapter_id"))
            assertEquals(labels.last() + " P$page", history.getString("pos"))
            assertFalse(cache.exists())
            check(cache.mkdirs())
            val catalog = JSONArray()
            // Deliberately change the order before the first detail visit.
            for (i in listOf(2, 0, 1)) catalog.put(JSONObject().put("id", ids[i]).put("name", labels[i]))
            File(cache, "_info_full.json").writeText(JSONObject().put("ts", System.currentTimeMillis() / 1000.0)
                .put("data", JSONObject().put("id", key).put("title", title).put("chapters", catalog)).toString())
            val resume = get("/api/manga/mangadex/$key").getJSONObject("resume")
            assertTrue(resume.getBoolean("exact"))
            assertEquals(ids.last(), resume.getString("matched_id"))
            assertEquals(page, resume.getInt("page"))
            android.util.Log.i("Mihon078", "$asset | $title | $group | ${read} | ${history.getString("pos")} | exact=${resume.getBoolean("exact")}")
        } finally {
            for (g in groups()) runBlocking {
                gateway.httpPost(ep.port, "/api/shelves", JSONObject().put("op","delete").put("id",g.getString("id"))
                    .put("revision",g.getInt("revision")).toString()).parsed()
            }
            gateway.close()
            for (name in names) {
                val file = File(root, "manga/$name")
                val map = store(name)
                if (map.remove(identity) != null) file.writeText(map.toString())
            }
            cache.deleteRecursively()
        }
    }

    @After fun clean() { for (uri in documents) inst.targetContext.contentResolver.delete(uri, null, null) }

    @Test fun chooseBothExtensionsCancelAndCorrectWrongFile() {
        open()
        val bad = create("seasons-$suffix.txt", "text/plain", "wrong type".toByteArray())
        val backup = MihonBackupFixture().apply {
            source(73, "Drawing board")
            work(73, "/drawing/1", "绘画本")
        }.compressed()
        val current = create("seasons-$suffix.tachibk", "application/octet-stream", backup)
        val legacy = create("seasons-$suffix.proto.gz", "application/gzip", backup)
        pick(bad)
        node(hasText("请选择 .tachibk 或 .proto.gz 格式的阅读器备份。"))
        pick(current)
        node(hasText(current))
        pick(null)
        node(hasText(current))
        pick(legacy)
        node(hasText(legacy))
        ui.activityRule.scenario.recreate()
        node(hasText(legacy))
        ui.onAllNodesWithText(current).assertCountEquals(0)
    }
}
