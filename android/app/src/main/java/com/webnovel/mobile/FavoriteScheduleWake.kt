package com.webnovel.mobile

import android.app.AlarmManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import androidx.annotation.Keep
import kotlinx.coroutines.*
import org.json.JSONObject
import java.util.Calendar

internal const val FAVORITE_PLAN = "/api/manga/favorites/check-schedule"

/** Mirror only the next wake. The shared SQLite plan and daily receipts own all work. */
internal object FavoriteScheduleWake {
    private const val ALARM = "com.webnovel.mobile.FAVORITE_PLAN_WAKE"
    private const val JOB = 25001
    private fun prefs(c: Context) = c.getSharedPreferences("favorite_plan_wake", Context.MODE_PRIVATE)
    private fun scheduler(c: Context) = c.getSystemService(JobScheduler::class.java)
    private fun optedIn(c: Context) = prefs(c).getBoolean("enabled", false) && !prefs(c).getBoolean("paused", false)

    private fun pending(c: Context) = PendingIntent.getBroadcast(c, JOB,
        Intent(c, FavoriteScheduleReceiver::class.java).setAction(ALARM),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)

    private fun alarm(c: Context, at: Long) {
        c.getSystemService(AlarmManager::class.java).setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pending(c))
    }

    private fun tomorrow(c: Context): Long {
        val clock = prefs(c).getString("clock", "08:00")!!.split(':')
        return Calendar.getInstance().apply {
            add(Calendar.DAY_OF_MONTH, 1)
            set(Calendar.HOUR_OF_DAY, clock[0].toInt()); set(Calendar.MINUTE, clock[1].toInt())
            set(Calendar.SECOND, 0); set(Calendar.MILLISECOND, 0)
        }.timeInMillis
    }

    private fun cancel(c: Context) {
        c.getSystemService(AlarmManager::class.java).cancel(pending(c))
        scheduler(c).cancel(JOB)
    }

    private fun queue(c: Context) {
        val jobs = scheduler(c)
        if (jobs.getPendingJob(JOB) == null) {
            val info = JobInfo.Builder(JOB, ComponentName(c, FavoriteScheduleJob::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true)
                .setBackoffCriteria(60_000, JobInfo.BACKOFF_POLICY_EXPONENTIAL).build()
            if (jobs.schedule(info) != JobScheduler.RESULT_SUCCESS)
                alarm(c, System.currentTimeMillis() + 5 * 60_000)
        }
    }

    @Synchronized fun reconcile(c: Context, plan: JSONObject, queueDue: Boolean = true) {
        val state = prefs(c)
        val revision = plan.getInt("revision")
        if (revision < state.getInt("revision", -1)) return
        if (revision != state.getInt("revision", -1)) {
            state.edit().putInt("revision", revision).putBoolean("enabled", plan.getBoolean("enabled"))
                .putString("clock", plan.getString("time")).commit()
        }
        if (!optedIn(c)) { cancel(c); return }
        val due = plan.getLong("next_run_at") * 1000L
        val active = plan.optJSONObject("last_run")?.optString("status") == "running"
        if (due <= System.currentTimeMillis() || active) {
            alarm(c, if (due > System.currentTimeMillis()) due else tomorrow(c))
            if (queueDue) queue(c)
        } else alarm(c, due)
    }

    @Synchronized fun wake(c: Context) {
        if (!optedIn(c)) return
        alarm(c, tomorrow(c))
        queue(c)
    }

    @Synchronized fun pause(c: Context) {
        prefs(c).edit().putBoolean("paused", true).commit()
        cancel(c)
    }
    @Synchronized fun foreground(c: Context) {
        if (prefs(c).getBoolean("paused", false)) {
            prefs(c).edit().putBoolean("paused", false).commit()
            wake(c)
        }
    }

    fun enabled(c: Context) = optedIn(c)
}

/** Called after an accepted settings write, including the local Web editor. */
@Keep
class FavoriteScheduleObserver(private val context: Context) {
    fun saved(json: String) = FavoriteScheduleWake.reconcile(context, JSONObject(json))
}

class FavoriteScheduleReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) = FavoriteScheduleWake.wake(context)
}

class FavoriteScheduleJob : JobService() {
    private var work: Job? = null
    override fun onStartJob(params: JobParameters): Boolean {
        if (!FavoriteScheduleWake.enabled(this)) return false
        work = CoroutineScope(Dispatchers.Main).launch {
            val gateway = EngineGateway(applicationContext)
            var retry = true
            try {
                val ep = (gateway.connect() as? EngineState.Ready)?.endpoint ?: return@launch
                // The ordinary worker checks due time, deduplicates and selects one edition at a time.
                // A stopped job releases just its binding. The next attempt resumes shared receipts.
                withTimeoutOrNull(75_000L) {
                    while (FavoriteScheduleWake.enabled(this@FavoriteScheduleJob)) {
                        val reply = gateway.httpText(ep.port, FAVORITE_PLAN)
                        check(reply.ok)
                        val view = JSONObject(reply.body)
                        val running = view.optJSONObject("last_run")?.optString("status") == "running"
                        if (!view.getBoolean("enabled") || (!running &&
                                view.optLong("next_run_at") * 1000 > System.currentTimeMillis())) {
                            FavoriteScheduleWake.reconcile(this@FavoriteScheduleJob, view, queueDue = false)
                            retry = false
                            break
                        }
                        delay(1500)
                    }
                }
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { android.util.Log.w("FavoriteSchedule", "检查计划稍后重试", e) }
            finally {
                gateway.close()
                if (isActive) jobFinished(params, retry && FavoriteScheduleWake.enabled(this@FavoriteScheduleJob))
            }
        }
        return true
    }
    override fun onStopJob(params: JobParameters): Boolean {
        work?.cancel()
        return FavoriteScheduleWake.enabled(this)
    }
    override fun onDestroy() { work?.cancel(); super.onDestroy() }
}
