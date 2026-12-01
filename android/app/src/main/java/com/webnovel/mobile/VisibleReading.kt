package com.webnovel.mobile

import android.app.KeyguardManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.view.ViewTreeObserver
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner

@Composable
internal fun MarkDecodedPage(index: Int, decoded: MutableMap<Int, Boolean>) {
    DisposableEffect(decoded, index) {
        decoded[index] = true
        onDispose { decoded.remove(index) }
    }
}

@Composable
internal fun VisibleReading(kind: String, hasBody: Boolean) {
    if (!hasBody || LocalPrivateReading.current) return
    val context = LocalContext.current.applicationContext
    val owner = LocalLifecycleOwner.current
    val view = LocalView.current
    val onVisible = LocalBookVisible.current
    DisposableEffect(kind, context, owner, view, onVisible) {
        val outbox = ReadingIntervals.get(context)
        val clock = ReadingIntervalClock { begin, end -> outbox.record(kind, begin, end) }
        val power = context.getSystemService(PowerManager::class.java)
        val keyguard = context.getSystemService(KeyguardManager::class.java)
        val handler = Handler(Looper.getMainLooper())
        var running = false

        fun observe(active: Boolean) {
            clock.observe(active, SystemClock.elapsedRealtime(), System.currentTimeMillis())
        }
        fun foreground() = owner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED) &&
            view.isShown && view.hasWindowFocus() && power.isInteractive && !keyguard.isKeyguardLocked

        val tick = object : Runnable {
            override fun run() {
                running = foreground()
                observe(running)
                if (running) handler.postDelayed(this, 5_000)
            }
        }
        fun update(allowed: Boolean = true) {
            val active = allowed && foreground()
            if (running == active) return
            running = active
            observe(active)
            handler.removeCallbacks(tick)
            if (active) {
                onVisible?.invoke()
                handler.postDelayed(tick, 5_000)
            }
        }
        val tree = view.viewTreeObserver
        val focus = ViewTreeObserver.OnWindowFocusChangeListener { update(it) }
        val lifecycle = LifecycleEventObserver { _, _ -> update() }
        val screen = object : BroadcastReceiver() {
            override fun onReceive(ctx: Context, intent: Intent) = update(intent.action != Intent.ACTION_SCREEN_OFF)
        }
        tree.addOnWindowFocusChangeListener(focus)
        owner.lifecycle.addObserver(lifecycle)
        ContextCompat.registerReceiver(context, screen, IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_USER_PRESENT)
        }, ContextCompat.RECEIVER_NOT_EXPORTED)
        update()
        onDispose {
            update(false)
            handler.removeCallbacks(tick)
            if (tree.isAlive) tree.removeOnWindowFocusChangeListener(focus)
            owner.lifecycle.removeObserver(lifecycle)
            context.unregisterReceiver(screen)
        }
    }
}
