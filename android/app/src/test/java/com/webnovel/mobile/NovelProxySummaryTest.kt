package com.webnovel.mobile

import org.json.JSONObject
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class NovelProxySummaryTest {
    @Test fun savedProxyAndRestartDescribeTheSameSharedSetting() {
        for (mode in listOf("set", "file")) {
            val text = novelProxySummary(JSONObject().put("mode", mode))
            assertTrue(text.contains("跟随已保存的应用代理"))
            assertFalse(text.contains("直连"))
        }
    }

    @Test fun unavailableProxyDoesNotClaimItIsActiveOrThatVpnIsBypassed() {
        val text = novelProxySummary(JSONObject().put("mode", "system"))
        assertTrue(text.contains("暂不可达"))
        assertTrue(text.contains("系统选择"))
        assertTrue(text.contains("地址仍保留"))
        assertFalse(text.contains("直连"))
    }

    @Test fun noAppProxyRespectsTheSystemVpnAndPoolIsOnlyAConditionalFallback() {
        assertTrue(novelProxySummary(JSONObject()).contains("VPN"))
        val text = novelProxySummary(JSONObject().put("mode", "pool").put("pool_size", 2))
        assertTrue(text.contains("连接失败的站点"))
        assertFalse(text.contains("全部"))
    }
}
