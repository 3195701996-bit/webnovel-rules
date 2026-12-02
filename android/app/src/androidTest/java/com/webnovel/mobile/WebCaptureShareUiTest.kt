package com.webnovel.mobile

import com.chaquo.python.Python
import android.content.ClipData
import androidx.activity.compose.setContent
import android.content.ComponentName
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.net.Uri
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.runner.lifecycle.ActivityLifecycleMonitorRegistry
import androidx.test.runner.lifecycle.Stage
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.*
import org.junit.Assert.*
import java.io.File
import java.util.UUID

class WebCaptureShareUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val instrumentation get() = InstrumentationRegistry.getInstrumentation()
    private val ctx get() = instrumentation.targetContext
    private val token = UUID.randomUUID().toString().take(8)
    private val url = "https://clip.example.org/serial/$token"
    private val title = "潮汐观测 $token"
    private val original = "这是选中的两行。\n第二行仍在选段内。"
    private val gateway by lazy { EngineGateway(ctx) }
    private lateinit var ep: EngineEndpoint
    private val root get() = OfflineStore.runtimeDir(ctx)
    private val books get() = File(root, "books")
    private fun copies() = books.listFiles().orEmpty().filter {
        it.name.startsWith("local_") && File(it,"original.txt").let { f -> f.isFile && title in f.readText() }
    }

    @Before fun start() {
        Assume.assumeTrue(Shell.run("getprop ro.kernel.qemu").trim() == "1" && ctx.packageName.endsWith(".inboxqa"))
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
    }
    @After fun cleanup() {
        if (!::ep.isInitialized) return
        ui.runOnUiThread {
            ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
                .filterIsInstance<WebCaptureActivity>().forEach { it.finish() }
        }
        runBlocking {
            val ready = gateway.connect() as? EngineState.Ready
            copies().forEach { dir ->
                if (ready != null) gateway.httpPost(ready.endpoint.port, "/api/shelves", JSONObject().put("op","remove")
                    .put("id","later").put("item",JSONObject().put("kind","novel").put("key",dir.name)).toString())
                dir.deleteRecursively()
            }
        }
        ui.activityRule.scenario.close()
        gateway.close()
    }

    private fun wait(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(m.description, 35_000) { ui.onAllNodes(m).fetchSemanticsNodes(atLeastOneRootRequired = false).isNotEmpty() }
        return ui.onAllNodes(m).onFirst()
    }
    private fun tag(id: String) = wait(hasTestTag(id))
    private fun tap(label: String) = wait(hasText(label) and hasClickAction()).performClick()
    private fun seek(m: SemanticsMatcher): SemanticsNodeInteraction {
        tag("capture_page").performScrollToNode(m)
        return wait(m)
    }
    private fun shareText(text: String) = Intent(Intent.ACTION_SEND).setType("text/plain")
        .putExtra(Intent.EXTRA_TEXT, text).putExtra(Intent.EXTRA_SUBJECT, title).setPackage(ctx.packageName)

    private fun open(text: String, chooser: Boolean = false) {
        val send = shareText(text)
        val targets = ctx.packageManager.queryIntentActivities(send, PackageManager.MATCH_DEFAULT_ONLY)
        assertEquals(listOf(WebCaptureActivity::class.java.name), targets.map { it.activityInfo.name })
        ui.activityRule.scenario.onActivity { it.startActivity(if (chooser) Intent.createChooser(Intent(send).setPackage(null), "收藏网页") else send) }
        if (chooser) {
            val automation = instrumentation.uiAutomation
            ui.waitUntil("系统分享面板", 15_000) {
                Shell.run("dumpsys activity activities").lineSequence().any {
                    ("mResumedActivity" in it || "topResumedActivity" in it) && "ChooserActivity" in it
                }
            }

            ui.waitUntil("选择本应用分享目标", 15_000) {
                val root = automation.rootInActiveWindow ?: return@waitUntil false
                val labels = listOf("存到书架", ctx.applicationInfo.loadLabel(ctx.packageManager).toString())
                var target = labels.flatMap { root.findAccessibilityNodeInfosByText(it) }
                    .firstOrNull { it.isVisibleToUser && it.text?.toString() in labels }
                while (target != null && !target.isClickable) target = target.parent
                if (target == null) false else {
                    shot("系统分享")
                    target.performAction(AccessibilityNodeInfo.ACTION_CLICK)
                }
            }
        }
        tag("capture_preview")
    }

    private fun preview() {
        tag("capture_preview").assertIsEnabled().performClick()
        tag("capture_save").assertIsDisplayed()
    }
    private fun save() {
        tag("capture_save").performClick()
        wait(hasText("已加入稍后读"))
    }
    private fun later() = runBlocking {
        val r = gateway.httpText(ep.port, "/api/shelves/later")
        assertEquals(200, r.code)
        val items = JSONObject(r.body).getJSONArray("entries")
        (0 until items.length()).map { items.getJSONObject(it).getString("key") }
    }
    private fun shot(label: String) {
        ui.waitForIdle()
        instrumentation.uiAutomation.waitForIdle(400, 5000)
        val image = instrumentation.uiAutomation.takeScreenshot()
        val width = ctx.resources.configuration.screenWidthDp
        try {
            File(ctx.getExternalFilesDir(null), "capture-${width}dp-$label.png").outputStream().use {
                assertTrue(image.compress(Bitmap.CompressFormat.PNG,100,it))
            }
        } finally { image.recycle() }
    }
    private fun rotateShare() = ui.runOnUiThread {
        ActivityLifecycleMonitorRegistry.getInstance().getActivitiesInStage(Stage.RESUMED)
            .filterIsInstance<WebCaptureActivity>().single().recreate()
    }

    @Test fun chooserSelectionCancelExplicitSaveAndEngineDownShelfReopen() {
        open("$original\n\n$url#page", chooser = true)
        seek(hasTestTag("capture_scope_selection")).assertIsSelected()
        seek(hasTestTag("capture_text")).assertTextContains(original)
        preview()
        seek(hasText(original, substring = true)).assertIsDisplayed()
        assertTrue(copies().isEmpty())
        rotateShare()
        tag("capture_save")
        tap("返回修改"); tap("取消")
        assertTrue(copies().isEmpty())
        open("$original\n\n$url#page")
        preview(); shot("选段确认"); save()
        val dir = copies().single()
        val stored = File(dir, "original.txt").readText()
        assertEquals("网页收藏 · 网页选段\n来源：$url\n标题：$title\n\n$original\n", stored)
        assertEquals(1, later().count { it == dir.name })
        tap("完成")
        val component = ComponentName(ctx, LocalServerService::class.java)
        val old = ctx.packageManager.getComponentEnabledSetting(component)
        try {
            runBlocking { assertTrue(gateway.stopEngine()) }
            ctx.packageManager.setComponentEnabledSetting(component, PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
                PackageManager.DONT_KILL_APP)
            assertFalse(runBlocking { gateway.httpText(ep.port, "/api/books").ok })
            ui.activityRule.scenario.onActivity { host ->
                host.setContent { AppShell(gateway, EngineState.Failed("引擎已停止", ""), "", onRetry = {}) }
            }
            tag("offline_shelf").performScrollToNode(hasText(title))
            wait(hasText(title) and hasClickAction()).performClick()
            tag("disk_resume").performClick()
            val body = tag("offline_novel_body")
            body.performScrollToNode(hasText("来源：$url", substring = true))
            wait(hasText("来源：$url", substring = true)).assertIsDisplayed()
            body.performScrollToNode(hasText("第二行仍在选段内。", substring = true))
            wait(hasText("第二行仍在选段内。", substring = true)).assertIsDisplayed()
            shot("离线重开")
        } finally {
            ctx.packageManager.setComponentEnabledSetting(component,old,PackageManager.DONT_KILL_APP)
        }
    }

    @Test fun linkSelectionAndChangedTextKeepIndependentVersions() {
        open(url + "#:~:text=browser-selection")
        seek(hasTestTag("capture_scope_link")).assertIsSelected()
        preview(); wait(hasText("此版本只保存网址", substring = true)); save(); tap("完成")
        val link = copies().single()
        assertEquals("网页收藏 · 仅链接\n来源：$url\n标题：$title\n\n\n", File(link,"original.txt").readText())
        open(url); preview(); wait(hasText("书架已有相同版本", substring = true)); save(); tap("完成")
        assertEquals(1, copies().size)
        open("$original\n$url")
        preview(); wait(hasText("此来源已有 1 个版本", substring = true)); save(); tap("完成")
        val old = copies().associate { it.name to File(it,"original.txt").readText() }
        open("另选的文字\n$url"); preview(); save()
        val dirs = copies()
        assertEquals(3, dirs.size)
        assertTrue(later().containsAll(dirs.map { it.name }))
        old.forEach { (id, text) -> assertEquals(text,File(books,"$id/original.txt").readText()) }
    }

    @Test fun articlePreviewOfflineSaveAndInputErrors() {
        Assume.assumeTrue(InstrumentationRegistry.getArguments().getString("captureLive") == "true")
        val html = "First sample paragraph.\n\nLast sample paragraph."
        val payload = android.util.Base64.encodeToString(html.toByteArray(),android.util.Base64.NO_WRAP)
        // This public fixture reflects only synthetic text. No shared user content leaves the app.
        val address = "https://httpbingo.org/base64/" + Uri.encode(payload)
        open(address)
        seek(hasTestTag("capture_scope_article")).performClick()
        preview()
        seek(hasText("Last sample paragraph.", substring = true)).assertIsDisplayed()
        val oldAirplane = Shell.run("cmd connectivity airplane-mode").trim()
        try {
            Shell.run("cmd connectivity airplane-mode enable")
            save()
            assertTrue(File(copies().single(),"original.txt").readText().contains("Last sample paragraph."))
            tag("capture_read").performClick()
            tag("novel_chapter_body").performScrollToNode(hasText("Last sample paragraph.", substring = true))
            wait(hasText("Last sample paragraph.", substring = true)).assertIsDisplayed()
        } finally { if (oldAirplane != "enabled") Shell.run("cmd connectivity airplane-mode disable") }
    }

    @Test fun chapterRangeStopsOnLoopThenReadsMergedPagesAndLastChapterOffline() {
        val python = Python.getInstance()
        val fixture = python.getModule("types").callAttr("ModuleType", "range_share_test")
        val scope = fixture.get("__dict__")
        val builtins = python.getModule("builtins")
        fixture.put("base", "$url/")
        builtins.callAttr("exec", """
            from engine import web_capture
            previous = web_capture.read_page
            calls = []
            loop = True
            offline = False
            def read(url, **kw):
                if not url.startswith(base):
                    return previous(url, **kw)
                assert not offline
                calls.append(url)
                chapters = {
                    'b': ('乙', '河口水位。', '下一章', 'c'),
                    'c': ('丙', '沿岸起雾。', '下一页', 'c2'),
                    'c2': ('续页', '雾后见桥。', '下一章', 'b' if loop else 'd'),
                    'd': ('丁', '抵达北港。', '', '')}
                name, body, label, target = chapters[url.removeprefix(base)]
                kw['validate_url'](url)
                link = f'<nav><a href="{target}">{label}</a></nav>' if target else ''
                return url, 'text/html', f'<article><h1>{name}</h1><p>{body}</p></article>' + link
            web_capture.read_page = read
        """.trimIndent(), scope)
        try {
            open("$url/b")
            seek(hasTestTag("capture_scope_range")).performClick()
            seek(hasTestTag("capture_end_url")).performTextReplacement("$url/d")
            tag("capture_preview").performClick()
            wait(hasText("尚未抵达末章", substring = true))
            ui.onNodeWithTag("capture_save").assertDoesNotExist()
            tap("返回修改")
            fixture.put("loop", false)
            preview()
            seek(hasText("丙 · 2 页")).performClick()
            seek(hasText("雾后见桥。", substring = true)).assertIsDisplayed()
            fixture.put("offline", true)
            tag("capture_save").performClick()
            wait(hasText("已存入本地书库"))
            tag("capture_read").performClick()
            fun read(text: String) {
                tag("novel_chapter_body").performScrollToNode(hasText(text, substring = true))
                wait(hasText(text, substring = true)).assertIsDisplayed()
            }
            read("河口水位。")
            tap("下一章")
            read("雾后见桥。")
            tap("下一章")
            read("抵达北港。")
            assertEquals(7, fixture.get("calls")!!.asList().size)
        } finally {
            builtins.callAttr("exec", "web_capture.read_page = previous", scope)
            books.listFiles().orEmpty().filter {
                File(it, "original.epub").isFile && File(it, "_state.json").let { f -> f.isFile && title in f.readText() }
            }.forEach { it.deleteRecursively() }
        }
    }

    @Test fun textOnlyShareRequiresSourceAndKeepsDraftOnError() {
        open(original)
        tag("capture_preview").assertIsNotEnabled()
        seek(hasTestTag("capture_url")).performTextReplacement("invalid")
        tag("capture_preview").performClick()
        wait(hasText("HTTP 400", substring = true))
        seek(hasTestTag("capture_text")).assertTextContains(original)
        assertTrue(copies().isEmpty())
    }

    @Test fun retryAfterShelfWriteFailureReusesSavedEdition() {
        open("$original\n$url")
        preview()
        val file = File(root, "personal_shelves.json")
        val previous = file.takeIf { it.exists() }?.readBytes()
        try {
            file.writeText("{")
            tag("capture_save").performClick()
            wait(hasText("HTTP 503", substring = true)).assertIsDisplayed()
            assertEquals(1, copies().size)
        } finally {
            if (previous == null) file.delete() else file.writeBytes(previous)
        }
        tap("重试加入稍后读")
        wait(hasText("已加入稍后读"))
        assertEquals(1, later().count { it == copies().single().name })
    }

    @Test fun parseBrowserRepresentationsWithoutOpeningAttachments() {
        val clip = Intent(Intent.ACTION_SEND).setType("text/plain").apply {
            clipData = ClipData.newRawUri("网页", Uri.parse(url))
            putExtra(Intent.EXTRA_TEXT, original)
        }
        assertEquals(SharedPage(url,"",original), SharedPage.read(clip))
        assertEquals("",SharedPage.read(shareText("$title\n$url"))!!.text)
        assertNull(SharedPage.read(Intent(Intent.ACTION_SEND).setType("image/png")))
    }
}
