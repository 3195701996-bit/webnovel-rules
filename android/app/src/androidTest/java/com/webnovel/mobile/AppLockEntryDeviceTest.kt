package com.webnovel.mobile

import android.content.Intent
import android.content.pm.PackageManager
import android.view.WindowManager
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createEmptyComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.test.core.app.ActivityScenario
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test

class AppLockEntryDeviceTest {
    @get:Rule val ui = createEmptyComposeRule()

    @Test fun coldExportActivitiesStartAtTheLock() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(context.packageName.endsWith(".lock104qa") &&
            Shell.run("getprop ro.boot.qemu.avd_name").trim() == "ReaderLock104")
        // A normal test discovery run has no configured lock. The host test first enables it using the real PIN.
        assumeTrue(context.getSharedPreferences("reader_interface_lock", 0).contains("timing"))
        @Suppress("DEPRECATION")
        val activities = context.packageManager.getPackageInfo(context.packageName, PackageManager.GET_ACTIVITIES).activities
        for (entry in requireNotNull(activities)) {
            val target = entry.targetActivity ?: entry.name
            if (target.startsWith("com.webnovel.mobile.")) {
                assertTrue(target, ReaderLockActivity::class.java.isAssignableFrom(Class.forName(target)))
            }
        }
        for (intent in listOf(VolumeExportActivity.novel(context, "qa-book", "测绘校样"),
                Intent(context, EpubUpdateActivity::class.java).putExtra("key", "qa-book"))) {
            ActivityScenario.launch<ReaderLockActivity>(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)).use { scenario ->
                ui.waitUntil(10_000) { ui.onAllNodesWithText("阅读应用已锁定").fetchSemanticsNodes().isNotEmpty() }
                ui.onNodeWithText("验证并解锁").assertIsDisplayed()
                ui.onNodeWithText("测绘校样").assertDoesNotExist()
                scenario.onActivity {
                    assertTrue(it.window.attributes.flags and WindowManager.LayoutParams.FLAG_SECURE != 0)
                }
            }
        }
    }
}
