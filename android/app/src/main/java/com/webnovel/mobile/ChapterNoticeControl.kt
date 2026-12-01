package com.webnovel.mobile

import android.Manifest
import android.app.NotificationManager
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
internal fun ChapterNoticeControl(gateway: EngineGateway, ep: EngineEndpoint) {
    val c = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val scope = rememberCoroutineScope()
    val generation by ChapterNotices.updates.collectAsState()
    var resumed by remember { mutableIntStateOf(0) }
    var busy by remember { mutableStateOf(false) }
    var blocked by rememberSaveable { mutableStateOf(false) }
    var problem by rememberSaveable { mutableStateOf("") }
    val enabled = remember(generation,resumed) { ChapterNotices.enabled(c) }
    DisposableEffect(lifecycle) {
        val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_RESUME) {
            resumed++
            if (ChapterNotices.enabled(c) && !ChapterNotices.allowed(c)) ChapterNotices.refresh()
            if (ChapterNotices.allowed(c)) blocked = false
        } }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    fun start() {
        if (busy) return
        busy = true
        scope.launch {
            try {
                val page = noticePage(gateway,ep.port)
                check(page.getJSONArray("items").length() == 0) { "无法确认开启时间，请重试。" }
                ChapterNotices.enable(c,page.getString("cursor"))
                blocked = false
                problem = ""
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { problem = e.message ?: "开启失败，请重试。" }
            finally { busy = false }
        }
    }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted && ChapterNotices.allowed(c)) start() else blocked = true
    }
    Column(Modifier.fillMaxWidth()) {
        Row(Modifier.fillMaxWidth().heightIn(min=48.dp).testTag("chapter_notice_switch")
            .toggleable(enabled,enabled = !busy,role = Role.Switch) { on ->
                problem = ""
                if (!on) { ChapterNotices.disable(c); blocked = false }
                else {
                    ChapterNotices.channel(c)
                    when {
                        ChapterNotices.allowed(c) -> start()
                        Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(c,Manifest.permission.POST_NOTIFICATIONS) !=
                            PackageManager.PERMISSION_GRANTED -> permission.launch(Manifest.permission.POST_NOTIFICATIONS)
                        else -> blocked = true
                    }
                }
            }, verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("作品更新")
                Text("本机引擎检查收藏漫画时，通知开启后确认的新章。点通知可读该章。",style = MaterialTheme.typography.bodySmall)
            }
            Switch(checked = enabled,onCheckedChange = null,enabled = !busy)
        }
        if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (problem.isNotEmpty()) Text(problem,style = MaterialTheme.typography.bodySmall)
        if ((blocked || enabled || ChapterNotices.systemBlocked(c)) && !ChapterNotices.allowed(c)) {
            Text("请在系统设置中允许本应用的「收藏作品新章」通知。")
            TextButton(onClick = {
                val intent = when {
                    Build.VERSION.SDK_INT < 26 -> Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:${c.packageName}"))
                    !c.getSystemService(NotificationManager::class.java).areNotificationsEnabled() ->
                        Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE,c.packageName)
                    else -> Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE,c.packageName).putExtra(Settings.EXTRA_CHANNEL_ID,ChapterNotices.CHANNEL)
                }
                c.startActivity(intent)
            }) { Text("系统通知设置") }
        }
    }
}
