package com.webnovel.mobile

import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import kotlinx.coroutines.*
import java.util.Calendar
import java.util.TimeZone

internal fun nextReminderTime(day: String, next: String?, now: Long, zone: TimeZone): Long {
    val date = Calendar.getInstance(zone).apply { timeInMillis = now }
    if (next != null && next > day) {
        val (year, month, dom) = next.split('-').map(String::toInt)
        date.set(year, month - 1, dom)
    } else date.add(Calendar.DAY_OF_MONTH, 1)
    date.set(Calendar.HOUR_OF_DAY, 0)
    date.set(Calendar.MINUTE, 0)
    date.set(Calendar.SECOND, 0)
    date.set(Calendar.MILLISECOND, 0)
    return date.timeInMillis
}

internal object DailyReminders {
    const val CHANNEL = "daily_reading"
    const val ALARM = "com.webnovel.mobile.DAILY_READING_ALARM"
    private const val JOB = 13501
    private const val NOTICE = 135
    private fun prefs(c: Context) = c.getSharedPreferences("daily_reminders", Context.MODE_PRIVATE)
    fun books(c: Context): Set<String> = prefs(c).getStringSet("books", emptySet()).orEmpty().toSet()
    fun enabled(c: Context, book: String) = book in books(c)

    fun channel(c: Context) {
        if (Build.VERSION.SDK_INT >= 26) {
            c.getSystemService(NotificationManager::class.java).createNotificationChannel(NotificationChannel(
                CHANNEL, c.getString(R.string.reminder_title), NotificationManager.IMPORTANCE_DEFAULT))
        }
    }
    fun allowed(c: Context): Boolean {
        val nm = c.getSystemService(NotificationManager::class.java)
        return nm.areNotificationsEnabled() && (Build.VERSION.SDK_INT < 26 ||
            nm.getNotificationChannel(CHANNEL)?.importance != NotificationManager.IMPORTANCE_NONE)
    }

    // All preference changes and notifications run on the main thread, including job completion.
    fun setEnabled(c: Context, book: String, on: Boolean) {
        val books = books(c)
        prefs(c).edit().putStringSet("books", if (on) books + book else books - book).apply()
        if (!on) {
            withdraw(c, book)
            val state = prefs(c)
            val edit = state.edit().remove("sent:$book")
            // Keep today's receipt after opt-out so toggling a book cannot replay today's alert.
            if (state.getString("day:$book", null) != dailyPlanDay()) edit.remove("day:$book")
            edit.apply()
        }
        refresh(c)
    }

    fun changed(context: Context, bookKey: String) {
        if (enabled(context, bookKey)) refresh(context)
    }

    fun refresh(c: Context) {
        val scheduler = c.getSystemService(JobScheduler::class.java)
        if (books(c).isEmpty()) {
            scheduler.cancel(JOB)
            alarm(c, null)
            return
        }
        scheduler.schedule(JobInfo.Builder(JOB, ComponentName(c, DailyReminderJob::class.java))
            .setOverrideDeadline(0).build())
    }

    fun alarm(c: Context, at: Long?) {
        val manager = c.getSystemService(AlarmManager::class.java)
        val intent = Intent(c, DailyReminderReceiver::class.java).setAction(ALARM)
        val existing = PendingIntent.getBroadcast(c, 0, intent, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_NO_CREATE)
        if (at == null) {
            if (existing != null) manager.cancel(existing)
        } else {
            val pending = existing ?: PendingIntent.getBroadcast(c, 0, intent, PendingIntent.FLAG_IMMUTABLE)
            manager.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pending)
        }
    }

    fun withdraw(c: Context, book: String) {
        c.getSystemService(NotificationManager::class.java).cancel(book, NOTICE)
    }

    suspend fun deliver(c: Context, book: String, schedule: DailySchedule, day: String, title: suspend () -> String?) {
        if (LegacyShelfLock.pending(c) || !enabled(c, book) || dailyPlanDay() != day) return
        val target = schedule.firstUnread?.let { ReminderTarget(book, it, schedule.revision, day) }
        if (target == null || !schedule.matchesReminder(target) || !allowed(c)) {
            withdraw(c, book)
            return
        }
        val nm = c.getSystemService(NotificationManager::class.java)
        val state = prefs(c)
        val sameDay = state.getString("day:$book", null) == day
        val identity = target.uri().toString()
        // Refresh a visible notice silently if its target changed. A dismissal, tap or reboot
        // must not resurrect an already delivered reminder on the same local day.
        if (sameDay && (state.getString("sent:$book", null) == identity ||
                nm.activeNotifications.none { it.tag == book && it.id == NOTICE })) return
        val bookTitle = title()
        currentCoroutineContext().ensureActive()
        if (LegacyShelfLock.pending(c) || !enabled(c, book) || dailyPlanDay() != day || !allowed(c)) return
        val open = ReminderEntry.intent(c, target)
        val click = PendingIntent.getActivity(c, 0, open, PendingIntent.FLAG_IMMUTABLE)
        val notice = NotificationCompat.Builder(c, CHANNEL)
            .setSmallIcon(R.drawable.daily_reminder_book)
            .setContentTitle(bookTitle?.takeIf { it.isNotBlank() } ?: c.getString(R.string.reminder_title))
            .setContentText(c.getString(R.string.reminder_due, target.number, schedule.dueCount))
            .setCategory(NotificationCompat.CATEGORY_REMINDER)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setContentIntent(click).setAutoCancel(true).setOnlyAlertOnce(sameDay).build()
        nm.notify(book, NOTICE, notice)
        state.edit().putString("sent:$book", identity).putString("day:$book", day).apply()
    }
}

class DailyReminderReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action in setOf(DailyReminders.ALARM, Intent.ACTION_BOOT_COMPLETED,
                Intent.ACTION_MY_PACKAGE_REPLACED, Intent.ACTION_DATE_CHANGED, Intent.ACTION_TIME_CHANGED,
                Intent.ACTION_TIMEZONE_CHANGED)) DailyReminders.refresh(context)
    }
}

// A broadcast only queues work. JobScheduler owns the process lifetime during the authenticated
// local-engine read. One job + one inexact alarm serves all opted-in books.
class DailyReminderJob : JobService() {
    private var run: Job? = null
    override fun onStartJob(params: JobParameters): Boolean {
        run?.cancel()
        run = CoroutineScope(Dispatchers.Main).launch {
            val gateway = EngineGateway(applicationContext)
            var retry = false
            try {
                val books = DailyReminders.books(this@DailyReminderJob)
                if (books.isEmpty()) return@launch
                DailyReminders.channel(this@DailyReminderJob)
                val ep = (gateway.connect() as? EngineState.Ready)?.endpoint ?: error("local engine unavailable")
                val day = dailyPlanDay()
                var next: Long? = null
                for (book in books) {
                    ensureActive()
                    try {
                        val api = DailyScheduleApi(ReminderGateway(gateway), ep.port, bookPath(book), day)
                        val schedule = api.list()
                        ensureActive()
                        if (!DailyReminders.enabled(this@DailyReminderJob, book)) continue
                        if (dailyPlanDay() != day) { retry = true; break }
                        DailyReminders.deliver(this@DailyReminderJob, book, schedule, day) {
                            val detail = gateway.httpText(ep.port, bookPath(book))
                            if (detail.ok) org.json.JSONObject(detail.body).optString("name") else null
                        }
                        if (dailyPlanDay() != day) { retry = true; break }
                        if (schedule.status == DailyPlanStatus.Active && schedule.firstUnread != null) {
                            val at = nextReminderTime(day, schedule.nextOn, System.currentTimeMillis(), TimeZone.getDefault())
                            next = minOf(next ?: at, at)
                        }
                    } catch (e: CancellationException) {
                        throw e
                    } catch (_: ScheduleChanged) {
                        DailyReminders.withdraw(this@DailyReminderJob, book)
                    } catch (_: Exception) {
                        retry = true
                    }
                }
                DailyReminders.alarm(this@DailyReminderJob, next)
            } catch (e: CancellationException) {
                throw e
            } catch (_: Exception) {
                retry = true
            } finally {
                gateway.close()
                if (isActive) jobFinished(params, retry)
            }
        }
        return true
    }
    override fun onStopJob(params: JobParameters): Boolean {
        run?.cancel()
        return DailyReminders.books(this).isNotEmpty()
    }
    override fun onDestroy() {
        run?.cancel()
        super.onDestroy()
    }
}
