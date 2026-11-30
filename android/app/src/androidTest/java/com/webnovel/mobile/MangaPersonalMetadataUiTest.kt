package com.webnovel.mobile

import android.content.ContentValues
import android.graphics.Bitmap
import android.net.Uri
import android.provider.MediaStore
import androidx.activity.compose.setContent
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.graphics.toPixelMap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.filters.SdkSuppress
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.io.File
import java.util.UUID

@SdkSuppress(minSdkVersion = 29)
class MangaPersonalMetadataUiTest {
    @get:Rule val rule = createAndroidComposeRule<MainActivity>()
    private val source = "mangadex"
    private val id = "qa-metadata-${UUID.randomUUID()}"
    private val path = mangaPath(source, id)
    private val editPath = "$path/personal-metadata"
    private val originalTitle = "港区工程档案"
    private val originalDescription = "港区工程的设计与维护记录。"
    private val sourceCover = "https://fixture.invalid/cover.jpg"
    private val ctx get() = rule.activity.applicationContext
    private val local = mutableStateOf(true)
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private lateinit var loader: coil.ImageLoader
    private val fixtureDirs = mutableListOf<File>()
    private val documents = mutableListOf<Uri>()

    private fun jpeg(color: Int): ByteArray {
        val bitmap = Bitmap.createBitmap(320, 480, Bitmap.Config.ARGB_8888)
        bitmap.eraseColor(color)
        return ByteArrayOutputStream().use {
            bitmap.compress(Bitmap.CompressFormat.JPEG, 90, it)
            bitmap.recycle()
            it.toByteArray()
        }
    }

    @Before fun openFixture() {
        check(Shell.run("getprop ro.kernel.qemu").trim() == "1") { "此用例需要测试模拟器" }
        gateway = EngineGateway(ctx)
        ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
        loader = engineImageLoader(ctx, ep)
        val root = File(ctx.filesDir, "runtime/manga")
        val downloads = File(root, "downloads/$source/$id")
        val cache = File(root, "_cache/$source/$id")
        for (dir in listOf(downloads, cache)) {
            check(dir.mkdirs())
            fixtureDirs.add(dir)
        }
        val chapters = JSONArray().put(JSONObject().put("id", "ch1").put("name", "一期").put("download_page_count", 1))
        val metadata = JSONObject().put("source", source).put("comic_id", id)
            .put("title", originalTitle).put("description", originalDescription)
            .put("cover", sourceCover).put("chapters", chapters)
        val blue = jpeg(android.graphics.Color.BLUE)
        File(downloads, "cover.jpg").writeBytes(blue)
        File(downloads, "ch1").mkdir()
        File(downloads, "ch1/0000.jpg").writeBytes(blue)
        File(downloads, "_info.json").writeText(metadata.toString())
        File(cache, "_info_full.json").writeText(JSONObject().put("data", metadata)
            .put("ts", System.currentTimeMillis() / 1000.0).toString())
        rule.activityRule.scenario.onActivity { activity -> activity.setContent {
            MaterialTheme { key(local.value) {
                MangaDetailScreen(gateway, ep, source, id, loader, {}, { _, _, _, _, _, _ -> }, {},
                    localCatalog = local.value)
            } }
        } }
        waitText(originalTitle)
    }

    @After fun cleanup() {
        val resolver = ctx.contentResolver
        rule.activityRule.scenario.close()
        documents.forEach { resolver.delete(it, null, null) }
        if (::ep.isInitialized) {
            val record = Python.getInstance().getModule("server.manga_metadata")
                .callAttr("record_path", source, id).toString()
            File(record).delete()
        }
        fixtureDirs.forEach { it.deleteRecursively() }
        MangaReadCache.invalidate(source, id)
        if (::loader.isInitialized) releaseEngineImageLoader(loader)
        if (::gateway.isInitialized) gateway.close()
    }

    private fun waitText(text: String, substring: Boolean = false) = rule.waitUntil(30_000) {
        rule.onAllNodesWithText(text, substring = substring).fetchSemanticsNodes().isNotEmpty()
    }

    private fun click(text: String) {
        val node = rule.onNodeWithText(text)
        if (text in listOf("选择封面图片", "恢复原封面", "恢复全部原始资料")) node.performScrollTo()
        node.performClick()
    }

    private fun edit() {
        rule.onNodeWithTag("manga_detail_list").performScrollToNode(hasTestTag("manga_detail_more"))
        rule.onNodeWithTag("manga_detail_more").performClick()
        rule.onNodeWithText("编辑漫画资料").performClick()
        rule.waitUntil(15_000) {
            rule.onAllNodesWithTag("manga_metadata_title").fetchSemanticsNodes().isNotEmpty()
        }
    }

    private fun metadata(): JSONObject = runBlocking {
        val response = gateway.httpText(ep.port, editPath)
        assertTrue("HTTP ${response.code} ${response.body}", response.ok)
        JSONObject(response.body)
    }

    private fun selectCover() {
        val name = "${id.takeLast(8)}.jpg"
        val resolver = ctx.contentResolver
        val uri = requireNotNull(resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, name)
            put(MediaStore.MediaColumns.MIME_TYPE, "image/jpeg")
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        }))
        documents.add(uri)
        requireNotNull(resolver.openOutputStream(uri)).use { it.write(jpeg(android.graphics.Color.RED)) }
        resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
        click("选择封面图片")
        rule.pickDocumentNode {
            it.className == "android.widget.ImageButton" && it.isClickable &&
                it.contentDescription?.toString() in setOf("Show roots", "显示根目录", "显示根文件夹")
        }
        rule.pickDocumentNode { it.text?.toString() in setOf("Downloads", "下载", "下载内容") }
        // DocumentsUI's image grid may expose only thumbnails. Switch to the named list when needed.
        var switched = false
        rule.pickDocumentNode {
            switched = it.viewIdResourceName?.endsWith(":id/sub_menu_list") == true ||
                it.contentDescription?.toString()?.contains("list view", ignoreCase = true) == true
            switched || it.text?.toString() == name
        }
        if (switched) rule.pickDocumentNode { it.text?.toString() == name }
        waitText("已选择新封面，保存后生效")
    }

    private fun checkPage(title: String, description: String, red: Boolean) {
        rule.waitUntil(30_000) {
            rule.onAllNodesWithTag("manga_metadata_title").fetchSemanticsNodes().isEmpty() &&
                rule.onAllNodesWithTag("manga_detail_list").fetchSemanticsNodes().isNotEmpty()
        }
        rule.onNodeWithTag("manga_detail_list").performScrollToIndex(0)
        waitText(title)
        waitText(description)
        rule.waitUntil(20_000) { rule.onAllNodesWithTag("open_full_cover").fetchSemanticsNodes().isNotEmpty() }
        rule.onNodeWithTag("open_full_cover").performClick()
        val cover = rule.onNodeWithTag("full_cover")
        rule.waitUntil(15_000) {
            val pixels = cover.captureToImage().toPixelMap()
            val color = pixels[pixels.width / 2, pixels.height / 2]
            if (red) color.red > 0.9 && color.blue < 0.1 else color.blue > 0.9 && color.red < 0.1
        }
        rule.onNodeWithText("关闭完整封面").performClick()
    }

    @Test fun selectSystemImageEditBothCatalogsAndRestore() {
        edit()
        rule.onNodeWithText(originalDescription).assertExists()
        rule.onNodeWithTag("manga_metadata_title").performTextReplacement("自设显示名")
        rule.onNodeWithTag("manga_metadata_description").performTextReplacement("自设简介")
        selectCover()
        click("保存")
        checkPage("自设显示名", "自设简介", red = true)
        val override = metadata().getString("cover")
        assertTrue(isLocalMangaCover(override))
        val row = JSONObject().put("source", source).put("comic_id", id).put("title", "自设显示名")
            .put("cover", sourceCover).put("cover_url", override)
        val rows = JSONArray().put(row)
        assertEquals(override, EngineData.manga(JSONObject().put("comics", rows).toString()).single().coverPath)
        val favorite = EngineData.mangaFavorites(JSONObject().put("favorites", rows).toString()).single()
        assertEquals(ep.imageOrigin + override, remoteCoverUrl(ep, favorite.source, favorite.cover))
        assertEquals(override, EngineData.mangaHistory(JSONObject().put("history", rows).toString()).single().coverPath)
        val online = runBlocking { EngineData.mangaDetail(gateway.httpText(ep.port, path).body)!! }
        assertEquals(sourceCover, online.cover)
        assertEquals(override, online.coverDisplayPath)
        val localOriginal = JSONObject().put("chapters", JSONArray())
            .put("cover", "$path/cover?catalog=local").put("cover_url", override)
        val localOnly = requireNotNull(EngineData.mangaDetail(localOriginal.toString()))
        assertEquals("", localOnly.cover)
        assertEquals(override, localOnly.coverDisplayPath)
        rule.runOnIdle { local.value = false }
        checkPage("自设显示名", "自设简介", red = true)

        edit()
        waitText("当前使用自设封面")
        click("恢复原封面")
        click("保存")
        checkPage("自设显示名", "自设简介", red = false)
        assertEquals("", metadata().getString("cover"))

        edit()
        click("恢复全部原始资料")
        click("取消")
        assertEquals("自设显示名", metadata().getString("title"))
        edit()
        click("恢复全部原始资料")
        click("保存")
        checkPage(originalTitle, originalDescription, red = false)
        val restored = metadata()
        for (field in listOf("title", "description", "cover")) assertEquals("", restored.getString(field))
        rule.runOnIdle { local.value = true }
        checkPage(originalTitle, originalDescription, red = false)
    }

    @Test fun invalidAndStaleSavesAreVisibleAndAtomic() {
        edit()
        rule.onNodeWithTag("manga_metadata_title").performTextReplacement("名".repeat(257))
        rule.onNodeWithTag("manga_metadata_description").performTextReplacement("暂存草稿")
        click("保存")
        waitText("HTTP 400", substring = true)
        assertEquals(0L, metadata().getLong("revision"))
        assertEquals("", metadata().getString("description"))
        val concurrent = runBlocking {
            saveMangaMetadata(ctx.contentResolver, ep, editPath, 0, "另一份修改", "", null, false)
        }
        assertTrue(concurrent.body, concurrent.ok)
        rule.onNodeWithTag("manga_metadata_title").performTextReplacement("本次草稿")
        click("保存")
        waitText("HTTP 409", substring = true)
        rule.onNodeWithText("保存").assertIsNotEnabled()
        assertEquals("另一份修改", metadata().getString("title"))
        click("放弃草稿并读取最新版")
        waitText("另一份修改")
        rule.onNodeWithTag("manga_metadata_description").performTextReplacement("核对后再保存")
        click("保存")
        checkPage("另一份修改", "核对后再保存", red = false)
        assertEquals(2L, metadata().getLong("revision"))
    }
}
