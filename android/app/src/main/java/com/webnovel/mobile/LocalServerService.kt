package com.webnovel.mobile

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Binder
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import java.security.SecureRandom
import java.util.concurrent.Executors
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow

/**
 * 本机服务器：在应用进程里跑内嵌 Python（Chaquopy）+ WSGI(Waitress)。
 *
 * 设计对齐点：
 *  - 前台服务类型按用户发起的下载/数据传输评估为 dataSync（§6.2）；
 *  - 先满足前台通知要求，再异步初始化 Python，避免启动阶段阻塞（§6.1）；
 *  - onTimeout（Android 15+，dataSync 后台累计 6 小时）到来时立刻停止派发、
 *    有界清理并停止服务，把原因落盘供下次界面展示（§6.2）——不重启刷额度；
 *  - START_NOT_STICKY：不做开机自启/后台自行拉起（§6.2/§6.4）；
 *  - 停止时落盘并关闭监听，重复调用安全（§5）。
 */
class LocalServerService : Service() {

    companion object {
        private const val TAG = "MobileServer"
        const val ACTION_START = "com.webnovel.mobile.action.START"
        const val ACTION_STOP = "com.webnovel.mobile.action.STOP"
        const val CHANNEL_ID = "mobile_server"
        const val NOTIF_ID = 1001
        const val PREFS = "mobile_server"
        const val KEY_PORT = "port"
        const val KEY_LAST_REASON = "last_stop_reason"
        const val DEFAULT_PORT = 8766

        // get_runtime() 是进程单例。即使旧 Service 被销毁，新实例也必须排在旧实例清理之后。
        private val worker = Executors.newSingleThreadExecutor { Thread(it, "mobile-engine") }
    }

    inner class LocalBinder : Binder() {
        // 只有 IO 调用方等待结果。备份恢复必须收到真正的 stopped 才能写入文件。
        fun ensureStarted(): Map<String, Any?> =
            worker.submit<Map<String, Any?>> {
                check(interrupted.value == null) { "本机服务已停止，等待用户重新启动" }
                startServerIfNeeded()
            }.get()
        fun status(): Map<String, Any?> = currentStatus()
        fun stop(reason: String): Map<String, Any?> {
            val id = lastStartId
            val result = worker.submit<Map<String, Any?>> { stopServer(reason) }.get()
            if (result["state"] == "stopped") main.post {
                if (id > 0 && lastStartId == id && !destroyed && stopSelfResult(id)) {
                    stopForegroundCompat()
                }
            }
            return result
        }
        val interruptions: StateFlow<String?> get() = interrupted
        fun sessionToken(): String = token
        fun port(): Int = port
        fun lastReason(): String = lastStopReason
    }

    private val binder = LocalBinder()
    private var chapterNotices: ChapterNoticeMonitor? = null
    @Volatile private var runtime: PythonRuntime? = null
    @Volatile private var token: String = ""
    @Volatile private var port: Int = 0
    @Volatile private var stateDesc: String = "stopped"
    @Volatile private var lastStopReason: String = ""
    @Volatile private var restoreRecoveryBlocked: Boolean = false
    private val main = Handler(Looper.getMainLooper())
    private val interrupted = MutableStateFlow<String?>(null)
    @Volatile private var lastStartId = 0
    @Volatile private var destroyed = false
    @Volatile private var foreground = false

    override fun onBind(intent: Intent?): IBinder = binder

    override fun onCreate() {
        super.onCreate()
        createChannel()
        // A JobService may bind from the background. Only an explicit start command owns
        // a foreground notification; a background binding ends when its job releases it.
        lastStopReason = prefs().getString(KEY_LAST_REASON, "") ?: ""
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        lastStartId = startId
        when (intent?.action) {
            ACTION_STOP -> interrupt("user_notification")
            else -> {
                // 同一个 Service 实例可能在 stopForeground() 后尚未销毁时再次收到
                // startForegroundService()。此时不会重跑 onCreate；若只在 onCreate
                // 前台化，新的 FGS startId 会一直 pending，最终触发系统 ANR。
                interrupted.value = null
                try {
                    promoteToForeground()
                } catch (e: IllegalStateException) {
                    // 系统拒绝后台前台化时保留界面绑定能力，不再尝试自行拉起。
                    Log.w(TAG, "无法进入前台服务", e)
                    stopSelf(startId)
                    return START_NOT_STICKY
                }
                worker.execute {
                    if (destroyed || lastStartId != startId || interrupted.value != null) return@execute
                    try {
                        FavoriteScheduleWake.foreground(this)
                        startServerIfNeeded()
                    } catch (t: Throwable) {
                        Log.e(TAG, "启动失败", t)
                        recordReason("start_failed:${t.javaClass.simpleName}")
                    }
                }
            }
        }
        return START_NOT_STICKY   // 不自动复活（设计 §6.2）
    }

    override fun onDestroy() {
        destroyed = true
        foreground = false
        worker.execute {
            chapterNotices?.close()
            chapterNotices = null
            if (runtime != null) stopServer(interrupted.value ?: "service_destroy")
        }
        super.onDestroy()
    }

    /** Android 15+：dataSync 前台服务后台配额耗尽回调（设计 §6.2） */
    override fun onTimeout(startId: Int, fgsType: Int) {
        Log.w(TAG, "前台服务超时（fgsType=$fgsType），停止派发并做有界清理")
        interrupt("fgs_timeout")
    }

    // Android 的停止宽限期短于 Python 下载线程和两个 HTTP 监听器的退出时限。
    // 先排入清理任务再通知界面，任何重连都排在其后。主线程始终立即交还前台服务。
    private fun interrupt(reason: String) {
        worker.execute { stopServer(reason) }
        interrupted.value = reason
        releaseService()
    }

    private fun releaseService() {
        try {
            stopForegroundCompat()
        } finally {
            stopSelf()
        }
    }

    private fun promoteToForeground() {
        // 幂等刷新同一常驻通知，同时满足每个 startForegroundService 调用对应的
        // 前台化时限；此方法只在主线程的 onCreate/onStartCommand 同步执行。
        startForeground(NOTIF_ID, buildNotification(
            if (stateDesc == "ready" && port > 0) "运行中 · 127.0.0.1:$port"
            else "正在启动本机服务…"))
        foreground = true
    }

    private fun startServerIfNeeded(): Map<String, Any?> {
        check(!destroyed) { "本机服务已销毁" }
        runtime?.let { rt ->
            val st = rt.status()
            if (st["state"] == "ready") return st
        }
        Log.i(TAG, "步骤1 开始：Python.isStarted=${Python.isStarted()}")
        if (!Python.isStarted()) {
            val t0 = System.currentTimeMillis()
            Python.start(AndroidPlatform(applicationContext))
            Log.i(TAG, "步骤2 Python 运行时就绪，用时 ${System.currentTimeMillis() - t0}ms")
        }
        val py = Python.getInstance()
        val mod = py.getModule("server.mobile_entry")
        Log.i(TAG, "步骤3 入口模块已加载")
        val rt = PythonRuntime(mod.callAttr("get_runtime"))
        if (rt.status()["state"] != "stopped") {
            // 上次清理可能因工作线程仍在运行而失败。保留原句柄直到真正停止。
            val closed = rt.stop("before_restart")
            if (closed["state"] != "stopped") return closed
        }
        runtime = rt

        // 会话凭据：每次启动随机生成，只在本应用内部传递（不进 URL/日志）
        token = randomToken()
        // 端口：沿用上次端口以保持 WebView origin（设计 §5.3）
        val preferred = prefs().getInt(KEY_PORT, DEFAULT_PORT)

        val dataDir = File(filesDir, "runtime").absolutePath
        val cacheDir = cacheDir.absolutePath
        val interruptedRestores = Backup.recoverInterruptedRestores(File(dataDir))
        if (interruptedRestores.isNotEmpty()) {
            restoreRecoveryBlocked = true
            stateDesc = "failed"
            updateNotification("恢复事务需要人工处理；引擎已阻止启动")
            throw IllegalStateException(
                "检测到未完成的备份恢复，已阻止引擎读写以保护数据：" +
                    interruptedRestores.joinToString("；"),
            )
        }
        restoreRecoveryBlocked = false
        // 内置书源：从 APK 的 assets/sources 解到应用私有目录（设计 §7：
        // 首启只复制经审核的初始书源，且不覆盖用户已有修改）
        // 解压内置书源：与备份共用同一实现（BundledSources），幂等
        val srcDir = File(dataDir, "sources")
        val srcNew = BundledSources.ensure(this, srcDir)
        // 按内置源种子清单**逐文件合并**启用状态：只动"与出厂内容一致"的文件，
        // 用户改过的一律跳过（升级合并策略，方向基线 §6.4）
        val seeded = BundledSources.applySeed(this, srcDir)
        Log.i(TAG, "步骤4 初始化数据目录 $dataDir（本次解出书源 $srcNew 个，" +
            "现有 ${BundledSources.count(srcDir)} 个，种子改动 $seeded 个）")
        val mangaCache = MangaCacheLocation.beforeEngineStart(this)
        rt.initialize(dataDir, cacheDir, token, preferred, mangaCache.absolutePath)
        Log.i(TAG, "步骤5 初始化完成，启动 WSGI 服务")
        py.getModule("android_favorite_wake").callAttr("install", FavoriteScheduleObserver(applicationContext))
        val st = rt.start()
        port = (st["port"] as? Number)?.toInt() ?: 0
        stateDesc = st["state"] as? String ?: "unknown"
        chapterNotices?.close()
        chapterNotices = if (stateDesc == "ready" && port > 0) {
            ChapterNoticeMonitor(applicationContext, EngineEndpoint(st["instance_id"].toString(), port, token))
        } else null
        if (port > 0) prefs().edit().putInt(KEY_PORT, port).apply()
        updateNotification(if (stateDesc == "ready") "运行中 · 127.0.0.1:$port" else "启动失败：${st["error"]}")
        Log.i(TAG, "服务状态=$stateDesc port=$port instance=${st["instance_id"]}")
        return st
    }

    private fun stopServer(reason: String): Map<String, Any?> {
        if (restoreRecoveryBlocked) {
            return mapOf("state" to "failed",
                "error" to "未完成恢复事务需要处理；为保护用户数据，拒绝继续操作")
        }
        val rt = runtime
        val st = try {
            rt?.stop(reason) ?: mapOf("state" to "stopped")
        } catch (t: Throwable) {
            Log.w(TAG, "stop: $t")
            mapOf("state" to "failed", "error" to (t.message ?: t.javaClass.simpleName))
        }
        stateDesc = st["state"] as? String ?: "stopped"
        recordReason(reason)
        if (reason in setOf("ui", "user_notification", "fgs_timeout")) {
            runCatching { FavoriteScheduleWake.pause(this) }
                .onFailure { Log.w(TAG, "无法暂停收藏检查", it) }
        }
        if (stateDesc == "stopped") {
            chapterNotices?.close()
            chapterNotices = null
            runtime = null
            port = 0
            token = ""
        }
        return st
    }

    private fun currentStatus(): Map<String, Any?> = try {
        runtime?.status() ?: mapOf("state" to "stopped", "port" to 0, "token" to "")
    } catch (t: Throwable) { mapOf("state" to "failed", "error" to t.toString()) }

    private fun recordReason(reason: String) {
        lastStopReason = reason
        prefs().edit().putString(KEY_LAST_REASON, reason).apply()
    }

    private fun prefs() = getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    private fun randomToken(): String {
        val b = ByteArray(24); SecureRandom().nextBytes(b)
        return b.joinToString("") { "%02x".format(it) }
    }

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val nm = getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(NotificationChannel(
                CHANNEL_ID, getString(R.string.notif_channel),
                NotificationManager.IMPORTANCE_LOW).apply {
                    description = getString(R.string.notif_channel_desc)
                })
        }
    }

    private fun buildNotification(text: String): Notification {
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(
            this, 1, Intent(this, LocalServerService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE)
        val b = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O)
            Notification.Builder(this, CHANNEL_ID) else @Suppress("DEPRECATION") Notification.Builder(this)
        return b.setContentTitle(getString(R.string.app_name))
            .setContentText(text)
            .setSmallIcon(android.R.drawable.stat_sys_download_done)
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "停止", stop).build())
            .build()
    }

    private fun updateNotification(text: String) {
        main.post {
            if (foreground) getSystemService(NotificationManager::class.java)
                .notify(NOTIF_ID, buildNotification(text))
        }
    }

    private fun stopForegroundCompat() {
        foreground = false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) stopForeground(STOP_FOREGROUND_REMOVE)
        else @Suppress("DEPRECATION") stopForeground(true)
    }
}
