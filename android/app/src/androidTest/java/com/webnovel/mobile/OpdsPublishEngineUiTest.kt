package com.webnovel.mobile

import android.app.Activity
import android.app.Application
import android.content.ClipboardManager
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.os.Bundle
import android.os.Parcel
import android.os.ParcelFileDescriptor
import android.os.Build
import android.util.Base64
import android.util.Log
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.w3c.dom.Element
import java.io.File
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URI
import java.util.UUID
import java.util.concurrent.atomic.AtomicReference
import javax.xml.parsers.DocumentBuilderFactory

/** Isolated emulator only. Exercise the real Settings route, mobile middleware and generated book. */
class OpdsPublishEngineUiTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val path = "/api/opds/publish"
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private val folders = mutableListOf<File>()
    private var ownsPublication = false
    private val list get() = ui.onNodeWithTag("opds_publish_list")
    private val prefix = "QA085-"
    private val body = "轮渡日志，潮位与灯号。"

    @Before fun connect() {
        assumeTrue(InstrumentationRegistry.getArguments().getString("publishFixture") == "true" &&
            Shell.run("getprop ro.kernel.qemu").trim() == "1")
        gateway = EngineGateway(ui.activity.applicationContext)
        val ready = runBlocking { gateway.connect() }
        check(ready is EngineState.Ready) { "Embedded engine unavailable" }
        ep = ready.endpoint
        val initial = config()
        check(!initial.getBoolean("enabled") && initial.getJSONArray("selected").length() == 0) {
            "This regression requires an unused publication on an isolated emulator"
        }
        ownsPublication = true
    }

    @After fun cleanup() {
        try {
            if (ownsPublication) {
                val latest = config()
                if (latest.getBoolean("enabled") || latest.getJSONArray("selected").length() > 0)
                    change(latest, emptyList())
            }
        } finally {
            folders.forEach { it.deleteRecursively() }
            if (::gateway.isInitialized) gateway.close()
        }
    }

    private fun seed(count: Int, unavailable: Int? = null) {
        val root = File(ui.activity.filesDir, "runtime/books")
        val run = UUID.randomUUID()
        for (n in 1..count) {
            val key = "qa085-$run-$n"
            val dir = File(root, key)
            check(dir.mkdirs())
            folders.add(dir)
            val title = prefix + n.toString().padStart(2, '0')
            val url = "https://example.invalid/$key/1"
            val book = JSONObject().put("name", title).put("author", "航行记录组")
            val chapter = JSONObject().put("name", "第一章 夜航").put("url", url)
            File(dir, "_state.json").writeText(JSONObject().put("book", book)
                .put("chapters", JSONArray().put(chapter)).put("completed", JSONArray().put(url)).toString())
            if (n != unavailable) File(dir, SelfTestBook.cacheKeyOf(url) + ".cache").writeText("第一章 夜航\n\n$body $title\n")
        }
    }

    private fun config(query: String = ""): JSONObject {
        val response = runBlocking { gateway.httpText(ep.port, "$path?page=1&q=$query") }
        assertEquals("GET management", 200, response.code)
        return JSONObject(response.body).also {
            assertTrue(it.getBoolean("ok"))
            assertFalse("Management GET disclosed password", it.has("password"))
        }
    }

    /** Simulate another management client saving a draft with publication still disabled. */
    private fun change(base: JSONObject, ids: List<String>) {
        val data = JSONObject().put("revision", base.get("revision")).put("enabled", false)
            .put("selected", JSONArray(ids))
        val response = runBlocking { gateway.httpPost(ep.port, path, data.toString()) }
        assertEquals(200, response.code)
        assertFalse(JSONObject(response.body).has("password"))
    }

    private fun selected(config: JSONObject): Set<String> = config.getJSONArray("selected").let { ids ->
        (0 until ids.length()).map { ids.getString(it) }.toSet()
    }

    private fun id(title: String, available: Boolean = true): String =
        config(title).getJSONArray("items").getJSONObject(0).also {
            assertEquals(title, it.getString("title"))
            assertEquals(available, it.getBoolean("available"))
        }.getString("id")

    private fun find(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(40_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(m)
    }

    private fun open() {
        find(hasTestTag("nav_settings")).performClick()
        find(hasTestTag("opds_publish_entry")).performScrollTo().performClick()
        find(hasText("发布已停用"))
    }

    private fun row(m: SemanticsMatcher): SemanticsNodeInteraction {
        list.performScrollToNode(m)
        return ui.onNode(m)
    }

    private fun click(label: String) = row(hasText(label) and hasClickAction()).assertIsEnabled().performClick()
    private fun act(label: String, confirm: String) {
        click(label)
        find(hasText(confirm) and hasAnyAncestor(isDialog())).performClick()
    }
    private fun filter(q: String) {
        row(hasTestTag("opds_publish_query")).performTextReplacement(q)
        click("搜索")
    }
    private fun edition(id: String) = hasTestTag("opds_edition_$id")

    @Test fun filteredPagesKeepDraftAndConflictingEnableReloadsAuthoritativeScope() {
        seed(42, unavailable = 42)
        val first = id("QA085-01")
        val last = id("QA085-42", available = false)
        val other = id("QA085-02")
        open()
        filter(prefix)
        row(edition(first)).performClick()
        click("下一页")
        find(edition(last)).assert(hasText("本地副本可读后出现在书目中", substring = true)).performClick()
        val query = row(hasTestTag("opds_publish_query")).assert(hasImeAction(ImeAction.Search))
        query.performTextReplacement("QA085-42")
        query.performImeAction()
        find(hasText("共 1 个结果 · 第 1/1 页"))
        row(edition(last)).assertIsOn()
        ui.onNodeWithText("保存").assertIsDisplayed().performClick()
        val dialog = hasAnyAncestor(isDialog())
        find(hasText("QA085-01", substring = true) and dialog)
        find(hasText("QA085-42", substring = true) and dialog)
        find(hasText("确认保存") and dialog).performClick()
        find(hasText("已提交发布配置。"))
        val before = config()
        assertFalse(before.getBoolean("enabled"))
        assertEquals(setOf(first, last), selected(before))
        click("启用发布")
        val confirm = find(hasText("确认启用") and dialog)
        change(before, listOf(other))
        confirm.performClick()
        find(hasText("发布配置已被更改。请核对最新范围后再提交。"))
        find(hasText("共享范围 · 已选 1 个版本"))
        row(edition(last)).assertIsOff()
        assertEquals(setOf(other), selected(config()))
        assertFalse(config().getBoolean("enabled"))
        ui.onNodeWithTag("opds_one_time_password").assertDoesNotExist()
    }

    private val bar get() = ui.onNodeWithTag("opds_range_bar")

    private fun rotate(landscape: Boolean) {
        val before = ui.activity
        val orientation = if (landscape) Configuration.ORIENTATION_LANDSCAPE else Configuration.ORIENTATION_PORTRAIT
        ui.activityRule.scenario.onActivity {
            it.requestedOrientation = if (landscape) ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE
                else ActivityInfo.SCREEN_ORIENTATION_PORTRAIT
        }
        ui.waitUntil(20_000) { ui.activity !== before && ui.activity.resources.configuration.orientation == orientation }
        find(hasTestTag("opds_publish_list"))
    }

    @Test fun lateEditionShowsReachableSaveAndBothBackPathsProtectChanges() {
        seed(40)
        val chosen = id("QA085-38")
        val initialRevision = config().get("revision")
        open()
        val window = ui.activity.resources.configuration
        if (InstrumentationRegistry.getArguments().getString("narrowLarge") == "true") {
            assertTrue("Expected a narrow phone", window.screenWidthDp in 300..330)
            assertTrue("Expected large type", window.fontScale >= 1.6f)
        }
        for (systemFirst in listOf(true, false)) {
            bar.assertDoesNotExist()
            row(edition(chosen)).assertIsOff().performClick()
            // No list scroll between the late checkbox and the user's physical tap on Save.
            ui.onNodeWithText("返回").assertIsNotDisplayed()
            val count = ui.onNodeWithText("已选 1 项").assertIsDisplayed().getUnclippedBoundsInRoot()
            val save = ui.onNodeWithText("保存").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
            val bounds = bar.getUnclippedBoundsInRoot()
            val button = save.getUnclippedBoundsInRoot()
            val viewport = list.getUnclippedBoundsInRoot()
            val height = bounds.bottom - bounds.top
            if (systemFirst) Log.i("OPDS085Layout", "width=${window.screenWidthDp}dp font=${window.fontScale}" +
                " bar=$height list=${viewport.bottom - viewport.top}")
            assertTrue("Bar must leave room for the list", height <= 72.dp && viewport.bottom - viewport.top > height * 3)
            assertTrue("Bar must sit below the list", viewport.bottom <= bounds.top + 1.dp)
            assertTrue("Count and save must fit side by side", count.right <= button.left &&
                button.right <= bounds.right && button.top >= bounds.top && button.bottom <= bounds.bottom)
            save.performTouchInput { click(center) }
            find(hasText("QA085-38", substring = true) and hasAnyAncestor(isDialog()))
            ui.onNodeWithText("取消").performClick()

            fun goBack(system: Boolean) {
                if (system) {
                    // The closing confirmation has its own Android window and can still consume Back.
                    ui.waitUntil(10_000) { ui.runOnIdle { ui.activity.hasWindowFocus() } }
                    Shell.run("input keyevent KEYCODE_BACK")
                } else click("返回")
                find(hasText("放弃未保存的共享范围？") and hasAnyAncestor(isDialog()))
            }
            goBack(systemFirst)
            ui.onNodeWithText("继续编辑").performClick()
            ui.onNodeWithText("已选 1 项").assertIsDisplayed()
            row(edition(chosen)).assertIsOn()
            goBack(!systemFirst)
            ui.onNodeWithText("放弃更改").performClick()
            find(hasTestTag("opds_publish_entry")).performScrollTo().performClick()
            find(hasTestTag("opds_publish_list"))
            assertEquals(initialRevision, config().get("revision"))
            assertTrue(selected(config()).isEmpty())
        }
        row(edition(chosen)).assertIsOff().performClick()
        ui.onNodeWithText("保存").performTouchInput { click(center) }
        find(hasText("确认保存") and hasAnyAncestor(isDialog())).performClick()
        ui.waitUntil(10_000) { ui.onAllNodesWithTag("opds_range_bar").fetchSemanticsNodes().isEmpty() }
        assertEquals(setOf(chosen), selected(config()))
        Shell.run("input keyevent KEYCODE_BACK")
        find(hasTestTag("opds_publish_entry"))
        ui.onNode(isDialog()).assertDoesNotExist()
        Log.i("OPDS085Layout", "40 editions; width=${window.screenWidthDp}dp font=${window.fontScale}; both back paths and save passed")
    }

    @Test fun rotationRestoresCrossPageEditsOnlyForTheirOriginalRevision() {
        seed(44)
        val old = id("QA085-01")
        val next = id("QA085-44")
        change(config(), listOf(old))
        open()
        filter(prefix)
        row(edition(old)).assertIsOn().performClick()
        click("下一页")
        find(edition(next)).performClick()
        rotate(true)
        find(hasText("已选 1 项")).assertIsDisplayed()
        row(edition(next)).assertIsOn()
        click("上一页")
        row(edition(old)).assertIsOff()
        assertEquals(setOf(old), selected(config()))
        val external = id("QA085-02")
        change(config(), listOf(external))
        rotate(false)
        row(hasText("发布配置已变更，已载入最新范围。请重新核对。"))
        bar.assertDoesNotExist()
        row(edition(external)).assertIsOn()
        row(edition(old)).assertIsOff()
        click("下一页")
        row(edition(next)).assertIsOff()
    }

    /** Inspect the Activity state that Android actually captures during rotation, entirely in memory. */
    private fun watchSavedPassword(secret: String): AtomicReference<Boolean?> {
        val found = AtomicReference<Boolean?>(null)
        ui.activityRule.scenario.onActivity { owner ->
            owner.registerActivityLifecycleCallbacks(object : Application.ActivityLifecycleCallbacks {
                override fun onActivityPostSaveInstanceState(activity: Activity, outState: Bundle) {
                    val parcel = Parcel.obtain()
                    try {
                        parcel.writeBundle(outState)
                        val bytes = parcel.marshall()
                        found.set(bytes.toString(Charsets.UTF_16LE).contains(secret) ||
                            bytes.toString(Charsets.ISO_8859_1).contains(secret))
                    } finally { parcel.recycle() }
                }

                override fun onActivityCreated(a: Activity, state: Bundle?) {}
                override fun onActivityStarted(a: Activity) {}
                override fun onActivityResumed(a: Activity) {}
                override fun onActivityPaused(a: Activity) {}
                override fun onActivityStopped(a: Activity) {}
                override fun onActivitySaveInstanceState(a: Activity, state: Bundle) {}
                override fun onActivityDestroyed(a: Activity) {}
            })
        }
        return found
    }

    @Test fun rotationWithOneTimePasswordOpenKeepsPublicationAndDropsDialog() {
        seed(1)
        val chosen = id("QA085-01")
        open()
        row(edition(chosen)).performClick()
        act("启用发布", "确认启用")
        val secret = visibleText("opds_one_time_password")
        val revision = config().get("revision")
        val savedPassword = watchSavedPassword(secret)
        try {
            rotate(true)
            assertEquals("Expected a captured Activity state without the password", false, savedPassword.get())
            ui.onNodeWithTag("opds_one_time_password").assertDoesNotExist()
            val address = URI(row(hasTestTag("opds_feed_url")).fetchSemanticsNode().config[SemanticsProperties.Text].single().text)
            assertEquals(200, reader(address, secret).code)
            row(edition(chosen)).assertIsOn()
            rotate(false)
            ui.onNodeWithTag("opds_one_time_password").assertDoesNotExist()
            assertEquals(revision, config().get("revision"))
        } finally {
            ui.activityRule.scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED }
        }
    }

    private data class Reply(val code: Int, val type: String, val challenge: String, val bytes: ByteArray)

    /** External-reader protocol only. No EngineGateway, session cookie, redirects or token. */
    private fun reader(url: URI, password: String? = null, method: String = "GET"): Reply {
        check(url.scheme == "http" && url.host == "127.0.0.1" && url.port == ep.port && url.userInfo == null)
        val http = url.toURL().openConnection(Proxy.NO_PROXY) as HttpURLConnection
        try {
            http.requestMethod = method
            http.instanceFollowRedirects = false
            http.useCaches = false
            http.connectTimeout = 5_000
            http.readTimeout = 10_000
            if (password != null) {
                val value = Base64.encodeToString("reader:$password".toByteArray(), Base64.NO_WRAP)
                http.setRequestProperty("Authorization", "Basic $value")
            }
            val code = http.responseCode
            return Reply(code, http.contentType.orEmpty(), http.getHeaderField("WWW-Authenticate").orEmpty(),
                if (code == 200) http.inputStream.use { it.readBytes() } else byteArrayOf())
        } finally { http.disconnect() }
    }

    /** A second Android UID fetches the same link. Pass the Basic header through stdin only. */
    private fun fromShellUid(book: URI, password: String): Pair<Int, String> {
        val pipes = InstrumentationRegistry.getInstrumentation().uiAutomation
            .executeShellCommandRw("toybox nc -w 5 -W 8 127.0.0.1 ${ep.port}")
        val basic = Base64.encodeToString("reader:$password".toByteArray(), Base64.NO_WRAP)
        val request = "GET ${book.rawPath} HTTP/1.0\r\nHost: ${book.rawAuthority}\r\n" +
            "Authorization: Basic $basic\r\nConnection: close\r\n\r\n"
        val response = ParcelFileDescriptor.AutoCloseInputStream(pipes[0]).use { input ->
            ParcelFileDescriptor.AutoCloseOutputStream(pipes[1]).use { it.write(request.toByteArray()) }
            input.readBytes().toString(Charsets.UTF_8)
        }
        val code = response.substringBefore("\r\n").split(' ').getOrNull(1)?.toIntOrNull()
        return (code ?: error("No HTTP response from external UID")) to response.substringAfter("\r\n\r\n")
    }

    private fun visibleText(tag: String): String = find(hasTestTag(tag)).fetchSemanticsNode()
        .config[SemanticsProperties.Text].single().text

    private fun collectPassword(copy: Boolean = false): String {
        val password = visibleText("opds_one_time_password")
        assertTrue(password.isNotBlank())
        if (copy) {
            ui.onNodeWithText("复制密码").performClick()
            ui.runOnIdle {
                val clip = ui.activity.getSystemService(ClipboardManager::class.java).primaryClip
                assertTrue(clip?.getItemAt(0)?.text.toString() == password)
                assertTrue(clip?.description?.extras?.getBoolean("android.content.extra.IS_SENSITIVE") == true)
            }
        }
        ui.onNodeWithText("已保存密码").performClick()
        ui.onNodeWithTag("opds_one_time_password").assertDoesNotExist()
        return password
    }

    @Test fun standardBasicReaderFetchesSelectedBookAndCredentialsExpire() {
        seed(2)
        val title = "QA085-01"
        val chosen = id(title)
        open()
        row(edition(chosen)).performClick()
        act("启用发布", "确认启用")
        val original = collectPassword(copy = true)
        val feed = URI(visibleText("opds_feed_url"))
        assertEquals(ep.origin + "/opds/library", feed.toString())
        click("复制书目地址")
        ui.runOnIdle {
            val clip = ui.activity.getSystemService(ClipboardManager::class.java).primaryClip
            assertTrue(clip?.getItemAt(0)?.text.toString() == feed.toString())
        }
        assertEquals(setOf(chosen), selected(config()))
        val challenge = reader(feed)
        assertEquals(401, challenge.code)
        assertTrue(challenge.challenge.startsWith("Basic"))
        assertEquals(401, reader(feed.resolve(path), original).code)
        assertEquals(401, runBlocking { gateway.httpText(ep.port, feed.path) }.code)
        val xml = reader(feed, original)
        assertEquals(200, xml.code)
        assertTrue(xml.type.startsWith("application/atom+xml"))
        val atom = "http://www.w3.org/2005/Atom"
        val parser = DocumentBuilderFactory.newInstance().apply { isNamespaceAware = true }
        val entries = parser.newDocumentBuilder().parse(xml.bytes.inputStream()).getElementsByTagNameNS(atom, "entry")
        assertEquals(1, entries.length)
        val entry = entries.item(0) as Element
        assertEquals(title, entry.getElementsByTagNameNS(atom, "title").item(0).textContent)
        val links = entry.getElementsByTagNameNS(atom, "link")
        val link = (0 until links.length).map { links.item(it) as Element }
            .single { it.getAttribute("rel") == "http://opds-spec.org/acquisition" }
        val book = feed.resolve(link.getAttribute("href"))
        assertEquals("text/plain", link.getAttribute("type"))
        assertEquals(200, reader(book, original, "HEAD").code)
        val download = reader(book, original)
        assertEquals(200, download.code)
        assertTrue(download.type.startsWith("text/plain"))
        assertEquals("第1章 夜航\r\n\r\n$body $title\r\n\r\n", download.bytes.toString(Charsets.UTF_8))

        val external = fromShellUid(book, original)
        assertEquals(200, external.first)
        assertEquals(download.bytes.toString(Charsets.UTF_8), external.second)

        act("重置密码", "确认重置")
        val rotated = collectPassword()
        assertTrue(original != rotated)
        assertEquals(401, reader(feed, original).code)
        assertEquals(401, reader(book, original).code)
        assertEquals(200, reader(book, rotated).code)
        act("停用发布", "确认停用")
        find(hasText("发布已停用"))
        assertEquals(404, reader(feed, rotated).code)
        assertEquals(404, reader(book, rotated).code)
        assertFalse(config().getBoolean("enabled"))
        act("启用发布", "确认启用")
        val reenabled = collectPassword()
        assertTrue(reenabled != rotated && reenabled != original)
        assertEquals(401, reader(book, rotated).code)
        assertEquals(200, reader(feed, reenabled).code)
        act("停用发布", "确认停用")
        find(hasText("发布已停用"))
        assertEquals(404, reader(book, reenabled).code)
        assertEquals(404, fromShellUid(book, reenabled).first)
        Log.i("OPDS085", "API ${Build.VERSION.SDK_INT} $feed selected=1 TXT=${download.bytes.size} bytes; rotated=401 disabled=404")
    }
}
