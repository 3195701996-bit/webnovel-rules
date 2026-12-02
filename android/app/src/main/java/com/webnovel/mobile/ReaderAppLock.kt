package com.webnovel.mobile

import android.app.KeyguardManager
import android.content.Context
import android.content.Intent
import android.hardware.biometrics.BiometricManager.Authenticators
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.Bundle
import android.os.CancellationSignal
import android.os.SystemClock
import android.provider.Settings
import android.view.ViewTreeObserver
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import java.util.Collections
import java.util.WeakHashMap

internal enum class LockTiming(val label: String, val millis: Long) {
    IMMEDIATE("离开应用立即锁定", 0),
    MINUTE("离开 1 分钟后锁定", 60_000),
    FIVE_MINUTES("离开 5 分钟后锁定", 300_000)
}

// The preference is device-local. The foreground grant and monotonic timer never go to disk.
private object ReaderLockSession {
    private val windows = Collections.newSetFromMap(WeakHashMap<ReaderLockActivity, Boolean>())
    private val started = mutableSetOf<ReaderLockActivity>()
    var timing by mutableStateOf<LockTiming?>(null)
        private set
    var verified by mutableStateOf(false)
        private set
    private var leftAt: Long? = null
    private const val PREFS = "reader_interface_lock"

    fun attach(activity: ReaderLockActivity) {
        val saved = activity.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("timing", null)
        timing = saved?.let { name -> LockTiming.entries.find { it.name == name } ?: LockTiming.IMMEDIATE }
        windows.add(activity)
        activity.protectPreview(timing != null || BorrowShelf.active)
    }

    fun checkElapsed(since: Long?) {
        if (since != null && timing?.let { SystemClock.elapsedRealtime() - since >= it.millis } == true) verified = false
    }

    fun enter(activity: ReaderLockActivity) {
        checkElapsed(leftAt)
        leftAt = null
        started.add(activity)
    }

    fun leave(activity: ReaderLockActivity, leftTopAt: Long?) {
        if (!started.remove(activity) || started.isNotEmpty() || activity.isChangingConfigurations) return
        leftAt = leftTopAt ?: SystemClock.elapsedRealtime()
        if (activity.isFinishing || timing == LockTiming.IMMEDIATE) verified = false
    }

    fun detach(activity: ReaderLockActivity) {
        windows.remove(activity)
    }

    fun refreshPreviews() { windows.forEach { it.protectPreview(timing != null || BorrowShelf.active) } }

    fun grant() { verified = true }

    fun save(activity: ReaderLockActivity, value: LockTiming?): Boolean {
        val saved = activity.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("timing", value?.name).commit()
        if (saved) {
            windows.forEach { it.protectPreview(value != null || BorrowShelf.active) }
            timing = value
            verified = value != null
        }
        return saved
    }
}

internal val LocalLockActivity = staticCompositionLocalOf<ReaderLockActivity?> { null }

/** All reader Activity windows, including notification and share targets, use this gate. */
abstract class ReaderLockActivity : ComponentActivity() {
    private var readerUi by mutableStateOf<(@Composable () -> Unit)?>(null)
    private var started by mutableStateOf(false)
    private var leftTopAt: Long? = null
    private var resumed = false
    private var lockComposed = false
    private var guestComposed = false
    // A warm timeout is detected in onStart. Hold the first frame until Compose has removed the old screen.
    private val safeFrame = ViewTreeObserver.OnPreDrawListener {
        if (BorrowShelf.active) guestComposed else lockTiming == null || ReaderLockSession.verified || lockComposed
    }
    private var onVerified: (() -> Unit)? = null
    private var acceptedAt: Long? = null
    private var cancellation: CancellationSignal? = null
    internal var message by mutableStateOf("")
        private set
    internal var checking by mutableStateOf(false)
        private set
    internal val lockTiming get() = ReaderLockSession.timing
    private val keyguard get() = getSystemService(KeyguardManager::class.java)
    private val legacy = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
        if (it.resultCode == RESULT_OK) accept() else endCheck("验证已取消，可重新验证。")
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        BorrowShelf.attach(this)
        ReaderLockSession.attach(this)
        window.decorView.viewTreeObserver.addOnPreDrawListener(safeFrame)
        setContent {
            val holder = rememberSaveableStateHolder()
            CompositionLocalProvider(LocalLockActivity provides this@ReaderLockActivity) {
                if (BorrowShelf.active) {
                    BorrowReader(this@ReaderLockActivity)
                    DisposableEffect(Unit) {
                        guestComposed = true
                        onDispose { guestComposed = false }
                    }
                } else if (lockTiming != null && !ReaderLockSession.verified) {
                    ReaderLockedScreen(this@ReaderLockActivity)
                    DisposableEffect(Unit) {
                        lockComposed = true
                        onDispose { lockComposed = false }
                    }
                } else {
                    val screen = readerUi
                    if (screen != null) holder.SaveableStateProvider("reader_content") { screen() }
                    else if (started) LaunchedEffect(Unit) { onReaderReady(savedInstanceState) }
                }
            }
        }
    }

    protected abstract fun onReaderReady(savedInstanceState: Bundle?)
    protected fun readerContent(content: @Composable () -> Unit) { readerUi = content }

    override fun onStart() {
        ReaderLockSession.enter(this)
        super.onStart()
        started = true
    }
    override fun onResume() {
        super.onResume()
        resumed = true
        deliver()
    }
    @androidx.annotation.RequiresApi(29)
    override fun onTopResumedActivityChanged(isTopResumedActivity: Boolean) {
        super.onTopResumedActivityChanged(isTopResumedActivity)
        // Overview can keep the full-screen reader resumed until the user selects another task.
        if (isTopResumedActivity) {
            ReaderLockSession.checkElapsed(leftTopAt)
            leftTopAt = null
        } else if (!isInMultiWindowMode && !checking) {
            leftTopAt = SystemClock.elapsedRealtime()
        }
    }
    override fun onPause() {
        resumed = false
        super.onPause()
    }
    override fun onStop() {
        started = false
        ReaderLockSession.leave(this, leftTopAt)
        leftTopAt = null
        super.onStop()
    }
    override fun onDestroy() {
        window.decorView.viewTreeObserver.removeOnPreDrawListener(safeFrame)
        cancellation?.cancel()
        endCheck("")
        ReaderLockSession.detach(this)
        super.onDestroy()
    }

    internal fun protectPreview(enabled: Boolean) {
        if (Build.VERSION.SDK_INT >= 33) setRecentsScreenshotEnabled(!enabled)
        // Launcher overview can display the live surface even when stored task snapshots are disabled.
        if (enabled) window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        else window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
    }

    internal fun unlock() = authenticate("解锁阅读应用") { ReaderLockSession.grant() }
    internal fun setLock(value: LockTiming?) = authenticate(
        if (value == null) "关闭应用锁" else "确认应用锁设置"
    ) {
        if (!ReaderLockSession.save(this, value)) message = "设置保存失败，请重试。"
    }

    internal fun beginBorrow(books: List<BorrowBook>) = authenticate("确认进入临时借阅") {
        if (BorrowShelf.begin(this, books)) changeBorrowWindow()
        else message = "借阅书架保存失败，请重试。"
    }

    internal fun endBorrow() = authenticate("机主验证并结束借阅") {
        if (BorrowShelf.end(this)) {
            ReaderLockSession.grant()
            changeBorrowWindow()
        } else message = "借阅状态保存失败，请重试。"
    }

    private fun changeBorrowWindow() {
        ReaderLockSession.refreshPreviews()
        if (BorrowShelf.active) {
            stopService(Intent(this, PocketSpeechService::class.java))
            RecentReadingWidget.concealForBorrow(this)
            ChapterNotices.withdrawVisible(this)
            DailyReminders.books(this).forEach { DailyReminders.withdraw(this, it) }
        } else RecentReadingWidget.refresh(this)
        ChapterNotices.refresh()
        startActivity(Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        finish()
    }

    internal fun hasCredential() = keyguard?.isDeviceSecure == true
    internal fun openSecuritySettings() {
        try { startActivity(Intent(Settings.ACTION_SECURITY_SETTINGS)) }
        catch (_: android.content.ActivityNotFoundException) { message = "请在系统设置中设置屏幕锁定。" }
    }

    @Suppress("DEPRECATION")
    private fun authenticate(title: String, success: () -> Unit) {
        if (checking || !resumed) return
        if (!hasCredential()) {
            message = "请先在系统设置中设置 PIN、图案或密码，再返回验证。"
            return
        }
        message = ""
        checking = true
        onVerified = success
        try {
            if (Build.VERSION.SDK_INT >= 29) {
                val builder = BiometricPrompt.Builder(this).setTitle(title)
                if (Build.VERSION.SDK_INT >= 30) {
                    builder.setAllowedAuthenticators(Authenticators.BIOMETRIC_STRONG or Authenticators.DEVICE_CREDENTIAL)
                } else builder.setDeviceCredentialAllowed(true)
                val signal = CancellationSignal()
                cancellation = signal
                builder.build().authenticate(signal, mainExecutor, object : BiometricPrompt.AuthenticationCallback() {
                    override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                        if (cancellation === signal) accept()
                    }
                    override fun onAuthenticationError(code: Int, text: CharSequence) {
                        if (cancellation === signal) endCheck("验证未完成。$text")
                    }
                })
            } else {
                val prompt = keyguard?.createConfirmDeviceCredentialIntent(title, "使用设备屏幕锁定方式验证")
                if (prompt == null) endCheck("设备验证暂不可用，请检查系统屏幕锁定。") else legacy.launch(prompt)
            }
        } catch (_: RuntimeException) { endCheck("无法打开系统验证，请检查系统屏幕锁定后重试。") }
    }

    private fun accept() {
        if (onVerified == null || isFinishing || isDestroyed) return
        acceptedAt = SystemClock.elapsedRealtime()
        deliver()
    }

    private fun deliver() {
        if (!resumed) return
        val time = acceptedAt ?: return
        if (SystemClock.elapsedRealtime() - time > 5_000) {
            endCheck("请重新验证。")
            return
        }
        val action = onVerified
        endCheck("")
        action?.invoke()
    }

    private fun endCheck(text: String) {
        onVerified = null
        acceptedAt = null
        checking = false
        cancellation = null
        message = text
    }
}
