package com.webnovel.mobile

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.DialogProperties
import androidx.compose.ui.window.SecureFlagPolicy

@Composable
internal fun ReaderLockedScreen(activity: ReaderLockActivity) {
    MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
        Surface(Modifier.fillMaxSize().testTag("reader_locked")) {
            Column(Modifier.safeDrawingPadding().verticalScroll(rememberScrollState()).padding(24.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text("阅读应用已锁定", style = MaterialTheme.typography.headlineSmall)
                Text("通过系统验证后继续。")
                Button(activity::unlock, enabled = !activity.checking) { Text("验证并解锁") }
                if (activity.message.isNotEmpty()) Text(activity.message)
                if (!activity.hasCredential()) TextButton(activity::openSecuritySettings) { Text("打开系统安全设置") }
                TextButton({ activity.finish() }) { Text("退出") }
            }
        }
    }
}

@Composable
internal fun AppLockSettings() {
    val activity = LocalLockActivity.current ?: return
    val timing = activity.lockTiming
    var editing by rememberSaveable { mutableStateOf(false) }
    TextButton({ editing = true }) { Text("应用锁 · " + (timing?.label ?: "未开启")) }
    BorrowShelfSetting(activity)
    if (!editing) return
    AlertDialog(onDismissRequest = { editing = false },
        properties = DialogProperties(securePolicy = SecureFlagPolicy.SecureOn), title = { Text("应用锁") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("每次冷启动都需要验证。选择离开应用后多久再次锁定。开启期间会限制截屏，隐藏最近任务中的阅读画面。")
            LockTiming.entries.forEach { option ->
                TextButton({ activity.setLock(option) }, enabled = !activity.checking && timing != option) {
                    Text(option.label + if (timing == option) "（当前）" else "")
                }
            }
            if (timing != null) TextButton({ activity.setLock(null) }, enabled = !activity.checking) { Text("验证并关闭应用锁") }
            if (activity.message.isNotEmpty()) Text(activity.message)
            if (!activity.hasCredential()) TextButton(activity::openSecuritySettings) { Text("打开系统安全设置") }
        }
    }, confirmButton = { TextButton({ editing = false }) { Text("完成") } })
}
