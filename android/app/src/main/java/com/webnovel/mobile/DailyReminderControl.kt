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
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner

// Keep the permission launcher outside the keyed schedule page. The permission sheet
// pauses the reader and returning to it rebuilds that page with a fresh local date.
@Composable
internal fun rememberDailyReminderControl(book: String): @Composable () -> Unit {
    val c = LocalContext.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var enabled by remember(book) { mutableStateOf(DailyReminders.enabled(c, book)) }
    var blocked by rememberSaveable(book) { mutableStateOf(false) }
    fun update(value: Boolean) {
        DailyReminders.setEnabled(c, book, value)
        enabled = value
        blocked = false
    }
    val permission = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted && DailyReminders.allowed(c)) update(true) else blocked = true
    }
    DisposableEffect(lifecycle, book) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                enabled = DailyReminders.enabled(c, book)
                if (DailyReminders.allowed(c)) blocked = false else if (enabled) blocked = true
                if (enabled) DailyReminders.refresh(c)
            }
        }
        lifecycle.addObserver(observer)
        onDispose { lifecycle.removeObserver(observer) }
    }
    return {
        Row(Modifier.fillMaxWidth().testTag("daily_reminder_switch")
            .toggleable(enabled, role = Role.Switch) { on ->
                if (!on) update(false)
                else {
                    DailyReminders.channel(c)
                    when {
                        DailyReminders.allowed(c) -> update(true)
                        Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(
                            c, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED ->
                            permission.launch(Manifest.permission.POST_NOTIFICATIONS)
                        else -> blocked = true
                    }
                }
            }, verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(stringResource(R.string.reminder_book_switch))
                Text(stringResource(R.string.reminder_frequency), style = MaterialTheme.typography.bodySmall)
            }
            Switch(checked = enabled, onCheckedChange = null)
        }
        if (blocked) {
            Text(stringResource(R.string.reminder_blocked))
            TextButton(onClick = {
                val intent = when {
                    Build.VERSION.SDK_INT < 26 -> Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        Uri.parse("package:${c.packageName}"))
                    !c.getSystemService(NotificationManager::class.java).areNotificationsEnabled() ->
                        Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, c.packageName)
                    else -> Intent(Settings.ACTION_CHANNEL_NOTIFICATION_SETTINGS)
                        .putExtra(Settings.EXTRA_APP_PACKAGE, c.packageName)
                        .putExtra(Settings.EXTRA_CHANNEL_ID, DailyReminders.CHANNEL)
                }
                c.startActivity(intent)
            }) { Text(stringResource(R.string.reminder_settings)) }
        }
    }
}
