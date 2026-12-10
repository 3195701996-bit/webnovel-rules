package com.webnovel.mobile

import androidx.test.platform.app.InstrumentationRegistry
import com.chaquo.python.Python
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Network fixture deliberately needs no activity launch or Compose test rule. */
class NovelProxyTransportDeviceTest {
    @Test fun realNovelRequestChangesProxyWhileOldResponseIsStillPending() = runBlocking {
        val inst = InstrumentationRegistry.getInstrumentation()
        org.junit.Assume.assumeTrue(inst.targetContext.packageName.endsWith(".inboxqa"))
        val gateway = EngineGateway(inst.targetContext)
        try {
            println("NOVEL_PROXY_EVIDENCE connecting to embedded engine")
            assertTrue(gateway.connect() is EngineState.Ready)
            println("NOVEL_PROXY_EVIDENCE engine ready; starting local-only HTTP fixture")
            val python = Python.getInstance()
            val fixture = python.getModule("types").callAttr("ModuleType", "novel_route_probe")
            val script = inst.context.assets.open("novel_proxy_routes/probe.py").bufferedReader().use { it.readText() }
            python.getModule("builtins").callAttr("exec", script, fixture.get("__dict__"))
            assertEquals("old=first,new=second,system_proxy_hits=0,retired_sessions=0", fixture.callAttr("run").toString())
            println("NOVEL_PROXY_EVIDENCE old request completed; new request used new proxy; system proxy did not replace it")
        } finally {
            try {
                gateway.stopEngine()
            } finally {
                gateway.close()
            }
        }
        Unit
    }
}
