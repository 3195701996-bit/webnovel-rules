package com.webnovel.mobile

import android.graphics.Bitmap
import androidx.test.platform.app.InstrumentationRegistry
import java.io.File
import org.junit.Assume.assumeTrue
import org.junit.Test

class PersonalS3DeviceTest : PrivateFilesDeviceUi() {
    @Test fun savedBucketPaginatesThenReadsSelectedObjectInNativeReaderOffline() {
        val inst = InstrumentationRegistry.getInstrumentation()
        assumeTrue(inst.targetContext.packageName.endsWith(".inboxqa") &&
            Shell.run("getprop ro.boot.qemu.avd_name").trim() == "PersonalS3065")
        val location = "潮汐书库" + System.currentTimeMillis()
        openLocation("private_s3")
        js("""(() => { const f=document.querySelector('#connect'), e=f.elements;
            e.name.value='$location'; e.url.value='http://127.0.0.1:48666';
            e.bucket.value='reader-books'; e.prefix.value='本人书库/';
            e.username.value='QA065READER'; e.password.value='sample-only-read-065'; f.requestSubmit(); })()""")
        until("document.querySelector('#files').textContent.includes('海港 % 号')")
        js("window.__s3OldDocument = true; location.reload()")
        until("!window.__s3OldDocument && Array.from(document.querySelectorAll('#locations button')).some(b=>b.textContent==='$location')")
        js("Array.from(document.querySelectorAll('#locations button')).find(b=>b.textContent==='$location').click()")
        until("document.querySelector('#files').textContent.includes('海港 % 号')")
        js("Array.from(document.querySelectorAll('#files button')).find(b=>b.textContent.includes('海港 % 号')).click()")
        until("document.querySelector('#number').textContent==='第 1 页' && !document.querySelector('#next').disabled")
        js("document.querySelector('#next').click()")
        until("document.querySelector('#files').textContent.includes('潮汐 #1%?.txt')")
        val shot = inst.uiAutomation.takeScreenshot()
        try { File(inst.targetContext.getExternalFilesDir(null), "s3-directory.png").outputStream().use {
            shot.compress(Bitmap.CompressFormat.PNG, 100, it)
        } } finally { shot.recycle() }
        js("Array.from(document.querySelectorAll('#files button')).find(b=>b.textContent.includes('潮汐 #1%?.txt')).click()")
        until("!document.querySelector('#publish').hidden")
        Shell.run("svc wifi disable")
        Shell.run("svc data disable")
        try {
            js("document.querySelector('#publish').click()")
            until("!document.querySelector('#open').hidden")
            js("document.querySelector('#open').click()")
            readSecondChapterTwice()
        } finally {
            Shell.run("svc data enable")
            Shell.run("svc wifi enable")
        }
    }
}
