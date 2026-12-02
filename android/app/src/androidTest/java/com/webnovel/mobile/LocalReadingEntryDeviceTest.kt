package com.webnovel.mobile

import android.content.Intent
import android.net.Uri
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Rule
import org.junit.Test
import java.util.UUID

class LocalReadingEntryDeviceTest {
    @get:Rule val ui = createAndroidComposeRule<MainActivity>()
    private val ctx get() = InstrumentationRegistry.getInstrumentation().targetContext

    @Test fun personalBookOpensFromShelfWithoutExchangeInDetailOrReaderMenu() {
        check(ctx.packageName.endsWith(".inboxqa") && Shell.run("getprop ro.kernel.qemu").trim() == "1")
        val key = UUID.randomUUID().toString()
        val book = SelfTestBook("local-only-$key", "个人观测记录-$key")
        book.create()
        try {
            ui.openCachedNovel(book.title)
            val read = ui.novelInfoNode(hasTestTag("novel_detail_read"))
            ui.onAllNodesWithTag("buddy_detail").assertCountEquals(0)
            ui.onAllNodesWithText("离线共读").assertCountEquals(0)
            read.performClick()
            ui.waitUntil(25_000) {
                ui.onAllNodesWithTag("novel_chapter_body").fetchSemanticsNodes().isNotEmpty()
            }
            ui.onNode(hasText("目录") and hasClickAction()).performClick()
            ui.waitUntil(25_000) {
                ui.onAllNodesWithText("目录（", substring = true).fetchSemanticsNodes().isNotEmpty()
            }
            ui.onAllNodesWithTag("buddy_reader").assertCountEquals(0)
            ui.onAllNodesWithText("离线共读").assertCountEquals(0)
        } finally {
            ui.activityRule.scenario.close()
            book.cleanupFixtureOnly()
        }
    }

    @Test fun embeddedEngineDoesNotServeRetiredPagesOrReceiveFiles() {
        val gateway = EngineGateway(ctx)
        try {
            runBlocking {
                val ep = (gateway.connect() as EngineState.Ready).endpoint
                for (route in listOf("/borrow/setup", "/borrow/book/1", "/books/chart/buddy-notes",
                    "/api/books/chart/buddy-notes")) {
                    val response = gateway.httpText(ep.port, route)
                    assertTrue("$route HTTP ${response.code}", response.code in setOf(404, 410))
                }
                for (route in listOf("/borrow/end", "/api/books/chart/buddy-notes/import")) {
                    val response = gateway.httpPost(ep.port, route, "{}")
                    assertTrue("$route HTTP ${response.code}", response.code in setOf(404, 410))
                }
            }
        } finally {
            gateway.close()
        }
    }

    @Test fun externalLinksResolveOnlySupportedReaderActions() {
        fun view(raw: String) = Intent(Intent.ACTION_VIEW, Uri.parse(raw)).setPackage(ctx.packageName)
        for (uri in listOf("webnovel://buddy-notes/book", "webnovel://borrow/setup")) {
            val intent = view(uri)
            assertNull(intent.resolveActivity(ctx.packageManager))
            assertNull(ReaderShortcutRequest.fromIntent(intent))
        }
        val attachment = Intent(Intent.ACTION_SEND).setType("application/json").setPackage(ctx.packageName)
        assertNull(attachment.resolveActivity(ctx.packageManager))
        val origin = "http://127.0.0.1:8766"
        for (route in listOf("/borrow/", "/borrow/book/1", "/books/chart/buddy-notes",
            "/api/books/chart/buddy-notes/import")) {
            assertTrue(retiredLibraryRoute(Uri.parse(origin + route), 8766))
        }
        for (route in listOf("/library", "/books/chart/notes/mind-map", "/api/books/chart/recap",
            "/api/books/buddy-notes/chapter/1")) {
            assertFalse(retiredLibraryRoute(Uri.parse(origin + route), 8766))
        }
        val own = view("webnovel://annotation/book/note")
        assertNotNull(own.resolveActivity(ctx.packageManager))
        assertNotNull(ReaderShortcutRequest.fromIntent(own))
    }
}
