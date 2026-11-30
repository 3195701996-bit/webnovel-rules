package com.webnovel.mobile

import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class SourceRepositoryProbeTest {
    @Test
    fun sampleEachDeclarativeCandidate() = runBlocking {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(ctx.packageName.endsWith(".inboxqa") && InstrumentationRegistry.getArguments().getString("catalogLive") == "true")
        val gateway = EngineGateway(ctx)
        val ep = (gateway.connect() as EngineState.Ready).endpoint
        val api = "/api/sources/repositories"
        val shuxiang = InstrumentationRegistry.getArguments().getString("sourceCollection") == "shuxiang"
        val url = if (shuxiang)
            "https://raw.githubusercontent.com/aikankankanhhh998/shuxiangzhijiayuan/af4209e5cc687d773a2d98d0f56ef8cb00a80d40/All.json"
        else "https://raw.githubusercontent.com/XIU2/Yuedu/426b24f59aa763ee0f2d9cc094612d2ef42c8293/shuyuan"
        val listing = JSONObject(gateway.httpText(ep.port, api).body).getJSONArray("saved")
        val wasSaved = (0 until listing.length()).any { listing.getJSONObject(it).getString("url") == url }
        val response = gateway.httpPost(ep.port, api, JSONObject().put("url", url).toString())
        assertTrue(response.body.take(200), response.ok)
        val snapshot = JSONObject(response.body)
        val id = snapshot.getString("id")
        try {
            val list = snapshot.getJSONArray("items")
            assertEquals(if (shuxiang) 34 else 22, list.length())
            for (i in 0 until list.length()) {
                val row = list.getJSONObject(i)
                if (row.getString("state") == "unsupported") continue
                val body = JSONObject().put("generation", snapshot.getString("generation"))
                    .put("index", i).put("action", "sample").put("expected", row.getString("expected"))
                val result = gateway.httpPost(ep.port, "$api/$id/action", body.toString())
                assertTrue(result.body.take(200), result.ok)
                val sample = JSONObject(result.body).getJSONObject("sample")
                val stages = sample.getJSONObject("stages")
                Log.i("RepositoryProbe", listOf(row.getString("name"), sample.getString("status"),
                    sample.optString("reason"), stages.optJSONObject("search")?.optInt("count"),
                    stages.optJSONObject("toc")?.optInt("count"), stages.optJSONObject("content")?.optInt("chars"),
                    stages.optJSONObject("content")?.optJSONObject("sample")?.optString("name")).joinToString(" | "))
            }
        } finally {
            if (!wasSaved) gateway.httpDelete(ep.port, "$api/$id")
        }
        Unit
    }
}
