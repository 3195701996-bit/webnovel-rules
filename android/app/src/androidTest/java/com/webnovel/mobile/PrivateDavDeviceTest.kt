package com.webnovel.mobile

import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import org.junit.Test

/** Uses tests/dav_fixture.py via adb reverse. The fixture stops serving after the selected TXT. */
class PrivateDavDeviceTest : PrivateFilesDeviceUi() {
    companion object {
        @BeforeClass @JvmStatic fun isolatedOnly() {
            assumeTrue(InstrumentationRegistry.getInstrumentation().targetContext.packageName.endsWith(".davqa") &&
                Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderDav065")
        }
    }

    @Test fun browseSelectAndResumeInNativeReaderAfterServerStops() {
        openLocation("private_dav")
        js("""(() => { const f=document.querySelector('#connect'), e=f.elements;
            e.name.value='验收目录'; e.url.value='http://127.0.0.1:48665/cabinet/';
            e.username.value='fixture'; e.password.value='local-only'; f.requestSubmit(); })()""")
        until("document.querySelector('#files').textContent.includes('港湾 图册')")
        js("document.querySelector('#files button').click()")
        until("document.querySelector('#files').textContent.includes('流标观测.txt')")
        js("Array.from(document.querySelectorAll('#files button')).find(b=>b.textContent.includes('流标观测.txt')).click()")
        until("document.querySelector('#publish').hidden === false")
        js("document.querySelector('#publish').click()")
        until("!document.querySelector('#open').hidden")
        js("document.querySelector('#open').click()")
        readSecondChapterTwice()
    }
}
