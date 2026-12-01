package com.webnovel.mobile

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import java.security.KeyStore
import java.security.MessageDigest
import javax.crypto.KeyGenerator
import javax.crypto.Mac
import javax.crypto.SecretKey

internal data class ReminderTarget(val bookKey: String, val number: Int, val revision: String, val day: String) {
    fun uri(): Uri = Uri.Builder().scheme("daily-reading").authority("installment")
        .appendPath(bookKey).appendPath(number.toString()).appendPath(revision).appendPath(day).build()
}
internal val LocalReminderTarget = staticCompositionLocalOf<ReminderTarget?> { null }

internal object ReminderEntry {
    private const val KEY = "reading_schedule_click_v1"
    @Synchronized private fun sign(data: Uri): ByteArray {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val key = store.getKey(KEY, null) as? SecretKey ?: KeyGenerator.getInstance(
            KeyProperties.KEY_ALGORITHM_HMAC_SHA256, "AndroidKeyStore").run {
            init(KeyGenParameterSpec.Builder(KEY, KeyProperties.PURPOSE_SIGN).build())
            generateKey()
        }
        return Mac.getInstance("HmacSHA256").run { init(key); doFinal(data.toString().toByteArray(Charsets.UTF_8)) }
    }

    fun intent(c: Context, target: ReminderTarget): Intent = Intent(c, DailyReminderActivity::class.java).apply {
        val uri = target.uri()
        data = uri
        putExtra("signature", Base64.encodeToString(sign(uri), Base64.NO_WRAP))
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
    }

    fun verify(intent: Intent): ReminderTarget? = runCatching {
        val uri = intent.data ?: return null
        val signature = intent.getStringExtra("signature") ?: return null
        if (!MessageDigest.isEqual(sign(uri), Base64.decode(signature, Base64.NO_WRAP))) return null
        val (book, rawNumber, revision, day) = uri.pathSegments
        ReminderTarget(book, rawNumber.toInt(), revision, day).takeIf { it.number > 0 && validPlanDay(day) && it.uri() == uri }
    }.getOrNull()
}

internal fun DailySchedule.matchesReminder(target: ReminderTarget): Boolean =
    revision == target.revision && firstUnread == target.number && status == DailyPlanStatus.Active &&
        dueCount > 0 && items.any { it.number == target.number && !it.read && it.available }

// Deleted books and replaced plans expire outstanding notifications. Transport and storage
// failures remain retryable. The schedule and anchor APIs used here never mark a portion read.
internal class ReminderGateway(private val engine: MangaSearchGateway) : MangaSearchGateway by engine {
    override suspend fun httpText(port: Int, path: String, auth: Boolean): HttpText {
        val reply = engine.httpText(port, path, auth)
        if (reply.code == 404 || reply.code == 409 &&
            org.json.JSONObject(reply.body).optString("code") == "ineligible") throw ScheduleChanged()
        return reply
    }
}

internal suspend fun resolveReminder(
    api: DailyScheduleApi, target: ReminderTarget, stillCurrent: () -> Boolean,
    position: suspend (ChapterContent, NovelTextTarget) -> Unit,
) {
    fun checkCurrent() { if (!stillCurrent()) throw ScheduleChanged() }
    checkCurrent()
    val schedule = api.list()
    if (!schedule.matchesReminder(target)) throw ScheduleChanged()
    val selected = api.inspect(schedule, target.number)
    val (chapter, text) = api.read(selected, end = false)
    checkCurrent()
    position(chapter, text.copy(followReflow = true))
    // Measurement can take time. Check the plan once more while the candidate is still hidden.
    val final = api.inspect(selected, target.number)
    if (!final.matchesReminder(target) || final.portion != selected.portion) throw ScheduleChanged()
    checkCurrent()
}

@Composable
internal fun ReminderStatus(problem: Int?, retry: () -> Unit, close: () -> Unit) {
    Column(Modifier.padding(24.dp)) {
        if (problem == null) CircularProgressIndicator()
        else {
            Text(stringResource(problem), Modifier.testTag("daily_reminder_problem"))
            if (problem == R.string.reminder_unavailable) {
                TextButton(onClick = retry) { Text(stringResource(R.string.reminder_retry)) }
            }
            TextButton(onClick = close) { Text(stringResource(R.string.reminder_close)) }
        }
    }
}

class DailyReminderActivity : ComponentActivity() {
    private lateinit var gateway: EngineGateway
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val target = ReminderEntry.verify(intent)
        if (target == null) { finish(); return }
        gateway = EngineGateway(applicationContext)
        setContent {
            MaterialTheme(colorScheme = wnColorScheme(), typography = wnTypography()) {
                var attempt by remember { mutableIntStateOf(0) }
                var problem by remember { mutableStateOf<Int?>(null) }
                var endpoint by remember { mutableStateOf<EngineEndpoint?>(null) }
                LaunchedEffect(attempt) {
                    problem = null
                    if (savedInstanceState == null && (target.day != dailyPlanDay() ||
                            !DailyReminders.enabled(this@DailyReminderActivity, target.bookKey))) {
                        problem = R.string.reminder_expired
                        return@LaunchedEffect
                    }
                    val ready = gateway.connect() as? EngineState.Ready
                    if (ready == null) problem = R.string.reminder_unavailable else endpoint = ready.endpoint
                }
                val ready = endpoint
                if (ready == null) ReminderStatus(problem, { attempt++ }, ::finish)
                else CompositionLocalProvider(LocalReminderTarget provides target) {
                    NovelReaderScreen(gateway, ready, target.bookKey, 1, 0, onBack = ::finish)
                }
            }
        }
    }

    override fun onDestroy() {
        if (::gateway.isInitialized) gateway.close()
        super.onDestroy()
    }
}
