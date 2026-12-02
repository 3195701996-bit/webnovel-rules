package com.webnovel.mobile

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.net.HttpURLConnection
import java.net.Proxy
import java.net.URL

class OpdsOwnerBoundaryTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()

    @Test fun oldDestinationDropsOutOfSavedNavigation() {
        val previous = encodeDest(Dest.Backup)
        val retired = """{"type":"opds_publish"}"""
        assertNull(decodeDest(retired))
        assertEquals(listOf(Dest.Backup), listOf(previous, retired).mapNotNull(::decodeDest))
    }

    @Test fun settingsAndShelfKeepPersonalFilesAndPublicCatalog() {
        ui.waitUntil(60_000) { ui.onAllNodesWithTag("nav_shelf").fetchSemanticsNodes().isNotEmpty() }
        ui.onNodeWithTag("nav_shelf").performClick()
        ui.waitUntil(30_000) {
            ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty() ||
                ui.onAllNodesWithText("在线书目").fetchSemanticsNodes().isNotEmpty()
        }
        if (ui.onAllNodesWithText("已缓存").fetchSemanticsNodes().isNotEmpty()) {
            ui.onNodeWithText("已缓存").performClick()
        }
        ui.waitUntil(15_000) { ui.onAllNodesWithText("在线书目").fetchSemanticsNodes().isNotEmpty() }
        for (label in listOf("导入 TXT、EPUB 或 CBZ / CBR、PDF", "导入单书转移包", "在线书目")) {
            ui.onNodeWithText(label).performScrollTo().assertIsEnabled()
        }
        ui.onNodeWithText("在线书目").performClick()
        ui.waitUntil(15_000) {
            ui.onAllNodesWithText("古登堡计划").fetchSemanticsNodes().isNotEmpty()
        }
        ui.onNodeWithText("古登堡计划").assertIsEnabled()
        ui.onNodeWithText("← 返回").performClick()
        ui.onNodeWithTag("nav_settings").performClick()
        ui.onNodeWithText("阅读器邮箱").performScrollTo().assertIsDisplayed()
        ui.onNodeWithText("发布 OPDS").assertDoesNotExist()
        ui.onNodeWithTag("opds_publish_entry").assertDoesNotExist()
        ui.onNodeWithText("备份与恢复").performScrollTo().performClick()
        ui.onNodeWithTag("backup_create").performScrollTo().assertIsEnabled()
        ui.onNodeWithTag("backup_restore").performScrollTo().assertIsEnabled()
    }

    @Test fun embeddedEngineServesPublicCatalogAndRetiresReaderCredentials(): Unit = runBlocking {
        val gateway = EngineGateway(ui.activity.applicationContext)
        try {
            val ep = (gateway.connect() as EngineState.Ready).endpoint
            val publicCatalogs = gateway.httpText(ep.port, "/api/opds/catalogs")
            assertEquals(200, publicCatalogs.code)
            assertTrue(JSONObject(publicCatalogs.body).getJSONArray("catalogs").length() > 0)
            val manage = "/api/opds/publish"
            val feed = "/opds/library"
            for (path in listOf(manage, "/opds/publish", feed, "$feed/${"0".repeat(64)}.txt")) {
                assertEquals(path, 404, gateway.httpText(ep.port, path).code)
            }
            assertEquals(404, gateway.httpPost(ep.port, manage, "{}").code)

            // A separate reader supplies only Basic credentials, outside the owner's mobile session.
            val request = URL(ep.origin + feed).openConnection(Proxy.NO_PROXY) as HttpURLConnection
            try {
                request.connectTimeout = 5000
                request.readTimeout = 5000
                request.setRequestProperty("Authorization", "Basic cmVhZGVyOmxlZ2FjeQ==")
                assertEquals(401, request.responseCode)
                assertNull(request.getHeaderField("WWW-Authenticate"))
            } finally {
                request.disconnect()
            }
        } finally {
            gateway.close()
        }
    }
}
