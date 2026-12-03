package com.webnovel.mobile

import android.content.Intent
import android.net.Uri
import androidx.core.content.FileProvider
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import org.junit.Assert.*
import org.junit.Assume.assumeNotNull
import org.junit.Test

class LicensedReadingDeviceTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext

    @Test fun expiredSignedBookIsRejectedThroughContentResolver() {
        val shares = File(context.cacheDir, "note-shares").apply { mkdirs() }
        val book = File.createTempFile("expiry-", ".epub", shares)
        try {
            instrumentation.context.assets.open("expired-basic.epub").use { input ->
                book.outputStream().use { input.copyTo(it) }
            }
            val uri = FileProvider.getUriForFile(context, context.packageName + ".noteexports", book)
            assertTrue(licensedBookPreflight(context, uri).contains("已经到期"))
        } finally {
            book.delete()
        }
    }

    @Test fun handoffOnlyGrantsReadToChosenReader() {
        val uri = Uri.parse("content://test.local/one-book")
        assertNull(licensedBookIntent(context, uri, "com.example.other"))
        val pkg = "org.geometerplus.zlibrary.ui.android"
        assertNull(licensedBookIntent(context, Uri.parse("https://example.org/book.epub"), pkg))
        val intent = licensedBookIntent(context, uri, pkg)
        assumeNotNull(intent) // The separately installed official app is needed to resolve this action.
        requireNotNull(intent)
        assertEquals(pkg, intent.`package`)
        assertEquals(Intent.FLAG_GRANT_READ_URI_PERMISSION, intent.flags)
        assertEquals(1, intent.clipData!!.itemCount)
        assertEquals(uri, intent.clipData!!.getItemAt(0).uri)
    }
}
