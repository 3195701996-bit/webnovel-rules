package com.webnovel.mobile

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.BeforeClass
import org.junit.Rule
import org.junit.Test
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/** Two phases separated by Android process death. See android/tools/verify_favorite_schedule.py. */
class FavoriteCheckScheduleDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint

    companion object {
        @BeforeClass @JvmStatic fun requireFixture() {
            val target = InstrumentationRegistry.getInstrumentation().targetContext
            assumeTrue(target.packageName.endsWith(".schedule025qa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderSchedule025")
        }
    }

    @Before fun connect() {
        gateway = EngineGateway(ctx)
        ep = (runBlocking { gateway.connect() } as EngineState.Ready).endpoint
    }

    @After fun release() { if (::gateway.isInitialized) gateway.close() }

    private fun post(path: String, data: JSONObject): JSONObject {
        val r = runBlocking { gateway.httpPost(ep.port, path, data.toString()) }
        assertTrue(r.body, r.ok)
        return JSONObject(r.body)
    }
    private fun plan(): JSONObject {
        val r = runBlocking { gateway.httpText(ep.port, FAVORITE_PLAN) }
        assertTrue(r.body, r.ok)
        return JSONObject(r.body)
    }
    private fun node(m: SemanticsMatcher): SemanticsNodeInteraction {
        ui.waitUntil(30_000) { ui.onAllNodes(m).fetchSemanticsNodes().isNotEmpty() }
        return ui.onNode(m)
    }
    private fun click(label: String) = node(hasText(label) and hasClickAction() and isEnabled()).performScrollTo().performClick()
    private fun editor() {
        ui.openCachedShelf()
        node(hasText("收藏") and hasClickAction()).performClick()
        node(hasTestTag("open_manga_inbox")).performClick()
        node(hasTestTag("favorite_schedule_open")).performClick()
        node(hasTestTag("favorite_schedule_time") and isEnabled())
    }

    @Test fun editArmAndLeave() {
        // Wait for the initial empty-library startup check before adding editions.
        node(hasText("书架还是空的"))
        assertEquals(0, plan().getInt("revision"))
        val fixture = post("/api/home-libraries/connections", JSONObject()
            .put("base_url", "http://127.0.0.1:38825").put("api_key", "synthetic-025").put("name", "合成画册"))
        val connection = fixture.getJSONObject("item").getString("id")
        val group = post("/api/shelves", JSONObject().put("op","create").put("name","沿岸连载")).getString("id")
        for (series in listOf("first", "backlog", "outside")) {
            val id = "$connection~$series"
            val title = mapOf("first" to "潮汐图志", "backlog" to "港口手记", "outside" to "群山画册").getValue(series)
            post("/api/manga/favorites", JSONObject().put("source", "komga").put("comic_id", id).put("title", title))
            if (series != "outside") post("/api/shelves", JSONObject().put("op","add").put("id",group)
                .put("item",JSONObject().put("kind","manga").put("source","komga").put("key",id).put("title",title)))
        }
        val favorites = File(ctx.filesDir, "runtime/manga/_favorites.json")
        val saved = JSONObject(favorites.readText())
        saved.getJSONObject("komga:$connection~backlog").put("unread_count", 2)
        favorites.writeText(saved.toString())
        node(hasTestTag("open_manga_inbox")).performClick()
        node(hasTestTag("favorite_schedule_open")).performClick()
        click("选择时间")
        Shell.run("input keyevent KEYCODE_BACK")
        click("每日检查漫画收藏")
        click("仅检查指定收藏夹")
        click("沿岸连载")
        click("跳过已有未读积压的作品")
        val time = hasTestTag("favorite_schedule_time") and isEnabled()
        node(time).performTextReplacement("25:00")
        ui.onNodeWithTag("favorite_schedule_save").assertIsNotEnabled()
        click("← 返回收件箱")
        node(hasText("放弃未保存的计划？"))
        node(hasText("继续编辑")).performClick()
        ui.activityRule.scenario.recreate()
        node(time).assertTextContains("25:00")
        node(hasText("沿岸连载") and isToggleable()).assertIsOn()
        node(hasText("跳过已有未读积压的作品") and isToggleable()).assertIsOn()
        val now = System.currentTimeMillis()
        val clock = SimpleDateFormat("HH:mm", Locale.ROOT).format(Date(now + 150_000L))
        node(time).performTextReplacement(clock)
        val concurrent = post(FAVORITE_PLAN, plan().put("time", "17:45"))
        assertEquals(1, concurrent.getInt("revision"))
        click("保存计划")
        node(hasText("读取最新计划并保留草稿") and isEnabled())
        ui.onNodeWithTag("favorite_schedule_save").assertIsNotEnabled()
        click("读取最新计划并保留草稿")
        node(hasText("已保存的计划 · 17:45", substring = true))
        node(time).assertTextContains(clock)
        click("保存计划")
        node(hasText("检查计划已保存"))
        val plan = plan()
        assertTrue(plan.getBoolean("enabled") && plan.getBoolean("skip_unread"))
        assertEquals(listOf(group), plan.getJSONArray("shelf_ids").let { List(it.length()) { i -> it.getString(i) } })
        assertEquals("shelves", plan.getString("scope"))
        assertEquals(clock, plan.getString("time"))
        assertTrue("设备与引擎所设时刻不一致", plan.getLong("next_run_at") * 1000 - now in 60_000L..151_000L)
        val startup = post("/api/manga/favorites/check-updates?trigger=startup", JSONObject())
        assertTrue(startup.getBoolean("scheduled") && startup.getInt("started") == 0)
        click("查看作品日期")
        node(hasText("第 1 / 1 页 · 3 部收藏"))
        ui.onAllNodesWithText("出版方预告 · 来源未提供").assertCountEquals(3)
        ui.onAllNodesWithText("历史估算 · 观察记录不足").assertCountEquals(3)
        assertEquals(2, ctx.getSharedPreferences("favorite_plan_wake", 0).getInt("revision", -1))
    }

    @Test fun checkReceiptsAndDisable() {
        val run = plan().getJSONObject("last_run")
        assertEquals("done", run.getString("status"))
        assertEquals(1, run.getInt("succeeded"))
        assertEquals(1, run.getInt("skipped"))
        assertEquals(0, run.getInt("failed"))
        editor()
        node(hasText("成功 1 · 失败 0 · 跳过 1 · 待查 0"))
        click("查看作品日期")
        ui.onAllNodesWithText("上次成功检查 · 尚无记录").assertCountEquals(2)
        click("每日检查漫画收藏")
        click("保存计划")
        node(hasText("当前计划已关闭"))
        assertFalse(plan().getBoolean("enabled"))
        assertFalse(ctx.getSharedPreferences("favorite_plan_wake", 0).getBoolean("enabled", true))
    }
}
