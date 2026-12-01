package com.webnovel.mobile

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.AudioManager
import android.media.MediaMetadata
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.os.Build
import android.os.IBinder
import androidx.compose.runtime.snapshotFlow
import androidx.core.content.ContextCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

internal fun callAudioMode(mode: Int) = mode == AudioManager.MODE_RINGTONE ||
    mode == AudioManager.MODE_IN_CALL || mode == AudioManager.MODE_IN_COMMUNICATION

internal class PocketRouteReceiver(private val currentSession: () -> NovelSpeechSession?) : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == AudioManager.ACTION_AUDIO_BECOMING_NOISY)
            currentSession()?.let { if (it.busy) it.pause("耳机已断开，重新连接后按播放键续听。") }
    }
}

/** A system media session exists only for explicitly started pocket playback. */
class PocketSpeechService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var media: MediaSession
    private var owner: PocketSpeechPlayer? = null
    private var changes: Job? = null
    private var removeModeListener: (() -> Unit)? = null
    private val audio by lazy { getSystemService(AudioManager::class.java) }
    private val notifications by lazy { getSystemService(NotificationManager::class.java) }
    private val noisy = PocketRouteReceiver { current()?.session }

    override fun onCreate() {
        super.onCreate()
        if (Build.VERSION.SDK_INT >= 26)
            notifications.createNotificationChannel(NotificationChannel(CHANNEL, "后台听读", NotificationManager.IMPORTANCE_LOW))
        media = MediaSession(this, "PocketSpeech")
        @Suppress("DEPRECATION")
        media.setFlags(MediaSession.FLAG_HANDLES_MEDIA_BUTTONS or MediaSession.FLAG_HANDLES_TRANSPORT_CONTROLS)
        media.setPlaybackToLocal(android.media.AudioAttributes.Builder()
            .setUsage(android.media.AudioAttributes.USAGE_MEDIA).setContentType(android.media.AudioAttributes.CONTENT_TYPE_SPEECH).build())
        media.setCallback(object : MediaSession.Callback() {
            override fun onPlay() { current()?.play() }
            override fun onPause() { current()?.session?.let { if (it.busy) it.pause() } }
            override fun onStop() { current()?.stop() }
        })
        media.setSessionActivity(PendingIntent.getActivity(this, 125, Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
        ContextCompat.registerReceiver(this, noisy, IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY),
            ContextCompat.RECEIVER_NOT_EXPORTED)
        if (Build.VERSION.SDK_INT >= 31) {
            val listener = AudioManager.OnModeChangedListener { mode ->
                if (callAudioMode(mode)) interrupt("通话已中断朗读，结束后按播放键续听。")
            }
            audio.addOnModeChangedListener(mainExecutor, listener)
            removeModeListener = { audio.removeOnModeChangedListener(listener) }
        }
    }

    private fun current() = owner?.takeIf { it === PocketSpeechPlayer.active }

    private fun interrupt(reason: String) {
        current()?.session?.let { if (it.busy) it.pause(reason) }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val player = PocketSpeechPlayer.active
        if (player == null) {
            // The user may stop before Android delivers the original foreground start.
            if (intent != null && intent.action == null) startForeground(NOTICE, notification(null))
            stopSelfResult(startId)
            return START_NOT_STICKY
        }
        if (player.id != intent?.getStringExtra("player")) return START_NOT_STICKY
        if (intent.action != null) {
            if (current() === player) when (intent.action) {
                PLAY -> player.play()
                PAUSE -> if (player.session.busy) player.session.pause()
                STOP -> player.stop()
            }
            return START_NOT_STICKY
        }
        owner = player
        changes?.cancel()
        media.isActive = true
        startForeground(NOTICE, notification(player))
        // Acquire focus and start the first utterance only after the route listener
        // and the media foreground service are live, including when Home follows the tap.
        player.session.play()
        changes = scope.launch {
            var lastParagraph = -1
            var wasBusy: Boolean? = null
            snapshotFlow {
                Triple(PocketSpeechPlayer.active, player.session.state, player.session.paragraph)
            }.collect { (active, state, paragraph) ->
                if (active == null) { stopSelf(); return@collect }
                if (current() !== player) return@collect
                val playback = when (state) {
                    SpeechState.Playing -> PlaybackState.STATE_PLAYING
                    SpeechState.Waiting -> PlaybackState.STATE_BUFFERING
                    else -> PlaybackState.STATE_PAUSED
                }
                media.setPlaybackState(PlaybackState.Builder().setActions(PlaybackState.ACTION_PLAY or
                    PlaybackState.ACTION_PAUSE or PlaybackState.ACTION_PLAY_PAUSE or PlaybackState.ACTION_STOP)
                    .setState(playback, PlaybackState.PLAYBACK_POSITION_UNKNOWN, if (state == SpeechState.Playing) player.session.rate else 0f)
                    .build())
                if (paragraph != lastParagraph) {
                    media.setMetadata(MediaMetadata.Builder().putString(MediaMetadata.METADATA_KEY_TITLE, "小说朗读")
                        .putString(MediaMetadata.METADATA_KEY_ARTIST, "第 ${paragraph + 1} 段").build())
                }
                val busy = player.session.busy
                if (paragraph != lastParagraph || busy != wasBusy) notifications.notify(NOTICE, notification(player))
                lastParagraph = paragraph
                wasBusy = busy
            }
        }
        return START_NOT_STICKY
    }

    @Suppress("DEPRECATION")
    private fun notification(player: PocketSpeechPlayer?): Notification {
        val builder = if (Build.VERSION.SDK_INT >= 26) Notification.Builder(this, CHANNEL) else Notification.Builder(this)
        builder.setSmallIcon(android.R.drawable.ic_media_play).setShowWhen(false)
            .setContentTitle("小说朗读").setOnlyAlertOnce(true)
        if (player == null) return builder.build()
        fun action(name: String) = PendingIntent.getService(this, 125,
            Intent(this, PocketSpeechService::class.java).setAction(name)
                .setData(android.net.Uri.fromParts("reader-speech", player.id, null)).putExtra("player", player.id),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val playing = player.session.busy
        return builder.setContentText("第 ${player.session.paragraph + 1} 段")
            .setContentIntent(media.controller.sessionActivity)
            .addAction(if (playing) android.R.drawable.ic_media_pause else android.R.drawable.ic_media_play,
                if (playing) "暂停" else "继续", action(if (playing) PAUSE else PLAY))
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "停止", action(STOP))
            .setStyle(Notification.MediaStyle().setMediaSession(media.sessionToken).setShowActionsInCompactView(0, 1))
            .setVisibility(Notification.VISIBILITY_PUBLIC).build()
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        current()?.stop()
        stopSelf()
    }

    override fun onDestroy() {
        changes?.cancel()
        current()?.let { player ->
            player.session.pause("系统已结束后台听读。")
            player.releasePocket()
        }
        removeModeListener?.invoke()
        unregisterReceiver(noisy)
        media.release()
        stopForeground(STOP_FOREGROUND_REMOVE)
        scope.cancel()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private companion object {
        const val CHANNEL = "pocket_speech"
        const val NOTICE = 125051
        const val PLAY = "speech.play"
        const val PAUSE = "speech.pause"
        const val STOP = "speech.stop"
    }
}
