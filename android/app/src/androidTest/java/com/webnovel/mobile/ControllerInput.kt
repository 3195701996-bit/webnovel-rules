package com.webnovel.mobile

import android.os.SystemClock
import android.view.InputDevice
import android.view.KeyCharacterMap
import android.view.KeyEvent
import android.view.MotionEvent
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertTrue

/** Inject into Android's focused window, including platform popups and dialogs. */
internal object ControllerInput {
    private val automation get() = InstrumentationRegistry.getInstrumentation().uiAutomation

    fun press(code: Int, repeats: Int = 0) {
        val down = SystemClock.uptimeMillis()
        fun send(action: Int, repeat: Int) {
            val event = KeyEvent(down, SystemClock.uptimeMillis(), action, code, repeat, 0,
                KeyCharacterMap.VIRTUAL_KEYBOARD, 0, 0, InputDevice.SOURCE_GAMEPAD)
            assertTrue("gamepad key $code", automation.injectInputEvent(event, true))
        }
        for (repeat in 0..repeats) send(KeyEvent.ACTION_DOWN, repeat)
        send(KeyEvent.ACTION_UP, 0)
    }

    fun move(x: Float = 0f, y: Float = 0f, hatX: Float = 0f, hatY: Float = 0f) {
        val time = SystemClock.uptimeMillis()
        val axes = MotionEvent.PointerCoords().apply {
            setAxisValue(MotionEvent.AXIS_X, x)
            setAxisValue(MotionEvent.AXIS_Y, y)
            setAxisValue(MotionEvent.AXIS_HAT_X, hatX)
            setAxisValue(MotionEvent.AXIS_HAT_Y, hatY)
        }
        val event = MotionEvent.obtain(time, time, MotionEvent.ACTION_MOVE, 1,
            arrayOf(MotionEvent.PointerProperties().apply { id = 0 }), arrayOf(axes),
            0, 0, 1f, 1f, 0, 0, InputDevice.SOURCE_JOYSTICK, 0)
        try {
            assertTrue("joystick motion", automation.injectInputEvent(event, true))
        } finally {
            event.recycle()
        }
    }
}
