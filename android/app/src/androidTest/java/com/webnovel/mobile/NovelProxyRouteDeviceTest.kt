package com.webnovel.mobile

import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test

/** Uses only an isolated QA package and local proxy fixtures, never a source site. */
class NovelProxyRouteDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<ComponentActivity>()
    private val inst get() = InstrumentationRegistry.getInstrumentation()
    private lateinit var gateway: EngineGateway
    private lateinit var ep: EngineEndpoint
    private var savedProxy: String? = null

    private fun post(proxy: String): JSONObject = runBlocking {
        val response = gateway.httpPost(ep.port, "/api/net/proxy", JSONObject().put("proxy", proxy).toString())
        assertTrue(response.body, response.ok)
        JSONObject(response.body).getJSONObject("data")
    }

    @Before fun start() {
        org.junit.Assume.assumeTrue(inst.targetContext.packageName.endsWith(".inboxqa"))
        gateway = EngineGateway(inst.targetContext)
        ep = runBlocking { (gateway.connect() as EngineState.Ready).endpoint }
        val response = runBlocking { gateway.httpText(ep.port, "/api/net/proxy") }
        assertTrue(response.body, response.ok)
        savedProxy = JSONObject(response.body).getJSONObject("data").getJSONObject("health").optString("configured")
    }

    @After fun finish() {
        if (::gateway.isInitialized) {
            try {
                savedProxy?.let { post(it) }
            } finally {
                try {
                    runBlocking { gateway.stopEngine() }
                } finally {
                    gateway.close()
                }
            }
        }
    }

    @Test fun unavailableProxyKeepsEditableAddressAndReportsSystemRoute() {
        val data = post("http://127.0.0.1:1")
        assertTrue(data.getJSONObject("health").optBoolean("fell_back"))
        assertEquals("system", data.getJSONObject("novel").getString("mode"))
        ui.setContent { MaterialTheme { ProxySettingsScreen(gateway, ep, onBack = {}) } }
        ui.waitUntil(15_000) {
            ui.onAllNodes(hasTestTag("proxy_state") and hasText("暂不可达", substring = true)).fetchSemanticsNodes().isNotEmpty()
        }
        ui.onNodeWithTag("proxy_addr").assertTextContains("127.0.0.1:1")
        ui.onNodeWithTag("proxy_state").assertTextContains("当前由系统选择网络路径", substring = true)
        ui.onNodeWithTag("proxy_addr").performScrollTo().performTextClearance()
        ui.onNodeWithTag("proxy_addr").performTextInput("ftp://127.0.0.1:21")
        ui.onNodeWithTag("proxy_save").performScrollTo().performClick()
        ui.waitUntil(15_000) {
            ui.onAllNodes(hasTestTag("proxy_msg") and hasText("保存失败", substring = true)).fetchSemanticsNodes().isNotEmpty()
        }
        ui.onNodeWithTag("proxy_state").assertTextContains("暂不可达", substring = true)
        val afterReject = runBlocking { gateway.httpText(ep.port, "/api/net/proxy") }
        assertEquals("http://127.0.0.1:1", JSONObject(afterReject.body).getJSONObject("data")
            .getJSONObject("health").getString("configured"))
        ui.onNodeWithTag("proxy_clear").performScrollTo().performClick()
        ui.waitUntil(15_000) {
            ui.onAllNodes(hasTestTag("proxy_state") and hasText("包括系统 VPN 的分流规则", substring = true)).fetchSemanticsNodes().isNotEmpty()
        }
        assertFalse(runBlocking { gateway.httpText(ep.port, "/api/net/proxy") }.let {
            JSONObject(it.body).getJSONObject("data").optBoolean("proxied")
        })
        println("NOVEL_PROXY_EVIDENCE unreachable address retained in field; clear returned novel and manga to system routing")
    }
}
