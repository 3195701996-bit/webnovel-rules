package com.webnovel.mobile

import org.json.JSONObject

/** Describe the default novel route; individual sources may override it. */
internal fun novelProxySummary(state: JSONObject): String = when (state.optString("mode")) {
    "set", "file" -> "跟随已保存的应用代理，重启后继续使用。"
    "env" -> "使用环境变量指定的应用代理。"
    "system" -> "应用代理暂不可达，当前由系统选择网络路径；已保存的地址仍保留。"
    "pool" -> "当前由系统选择网络路径；连接失败的站点可尝试备用代理（${state.optInt("pool_size")} 个）。"
    else -> "由系统选择网络路径，包括系统 VPN 的分流规则。"
}
