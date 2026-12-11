package com.webnovel.mobile

import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Test

/** Real sockets and embedded requests; never modifies a daily reader library. */
class PublicResourceBudgetDeviceTest {
    @Test fun silentHeadersAndPartialBodyRespectWholeTransferBudget(): Unit = runBlocking {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val context = instrumentation.targetContext
        check(context.packageName.endsWith(".inboxqa"))
        val engine = EngineGateway(context)
        try {
            assertTrue(engine.connect() is EngineState.Ready)
            val script = instrumentation.context.assets.open("public_catalog/deadline.py")
                .bufferedReader().use { it.readText() }
            val python = Python.getInstance()
            val scope = python.getModule("builtins").callAttr("dict")
            python.getModule("builtins").callAttr("exec", script, scope)
        } finally { engine.close() }
    }
}
