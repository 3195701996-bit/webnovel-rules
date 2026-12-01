package com.webnovel.mobile

import android.content.Context
import androidx.compose.runtime.*
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

internal class ParallelReadingOwner : ViewModel() {
    private var current: ParallelSession? = null
    private var client: EngineGateway? = null

    fun session(id: String, context: Context, ep: EngineEndpoint, anchor: String): ParallelSession {
        current?.takeIf { it.id == id }?.let { return it }
        // A rotation closes the Activity's bound gateway. This client belongs to the engine-scoped owner.
        val gateway = client ?: EngineGateway.requestClient(context, ep).also { client = it }
        return ParallelSession(id, ParallelReadingApi(gateway, ep.port, anchor), viewModelScope).also { current = it }
    }

    override fun onCleared() { client?.close() }
}

internal class ParallelSession(val id: String, val api: ParallelReadingApi, private val scope: CoroutineScope) {
    var pair by mutableStateOf<ParallelPair?>(null)
        private set
    var active by mutableStateOf("left")
        private set
    var error by mutableStateOf("")
        private set
    var conflict by mutableStateOf(false)
        private set
    var busy by mutableStateOf(false)
        private set
    var closed by mutableStateOf(false)
        private set
    var generation by mutableIntStateOf(0)
        private set
    val invalid = mutableStateMapOf<String, String>()
    val captures = mutableMapOf<String, () -> ParallelCursor?>()
    private val pending = mutableStateMapOf<String, ParallelCursor>()
    private val mutex = Mutex()
    private var timer: Job? = null

    private fun failure(e: Exception) {
        error = e.message ?: "对读位置暂未保存，请重试。"
        if ((e as? ParallelFailure)?.code == "session_changed") conflict = true
    }
    private fun action(block: suspend () -> Unit) {
        if (busy || closed) return
        busy = true
        scope.launch {
            try { mutex.withLock { block() } }
            catch (e: CancellationException) { throw e }
            catch (e: Exception) { failure(e) }
            finally { busy = false }
        }
    }
    fun reload() = action {
        val fresh = api.session()
        timer?.cancel()
        generation++
        pending.clear()
        invalid.clear()
        captures.clear()
        active = fresh.active
        pair = fresh
        error = ""
        conflict = false
    }
    fun position(key: String) = pending[key] ?: pair?.positions?.get(key)
    fun observe(viewGeneration: Int, key: String, side: String, at: ParallelCursor, scrolling: Boolean) {
        // A refreshed pair can be published before Compose disposes the previous viewport.
        if (viewGeneration != generation || closed || conflict) return
        if (scrolling) activate(side)
        mark(key, at)
    }
    private fun mark(key: String, at: ParallelCursor) {
        if (closed || conflict || key in invalid || key != pair?.left && key != pair?.right || at == position(key)) return
        pending[key] = at
        later()
    }
    fun activate(side: String) {
        if (active == side || pair?.book(side) == null || busy || conflict) return
        capture()
        active = side
        later()
    }
    private fun later() {
        timer?.cancel()
        if (error.isNotEmpty() || closed || conflict) return
        timer = scope.launch {
            delay(400)
            // New scroll samples may cancel the timer. An HTTP write which already started must finish.
            scope.launch {
                mutex.withLock {
                    if (error.isEmpty() && !closed && !busy) try { flush() }
                    catch (e: CancellationException) { throw e }
                    catch (e: Exception) { failure(e) }
                }
            }
        }
    }
    private fun capture() {
        for ((key, sample) in captures.toMap()) sample()?.let { mark(key, it) }
    }
    private suspend fun flush() {
        check(!conflict) { "另一窗口已更新对读，请重新读取。" }
        for ((key, at) in pending.toMap()) {
            try {
                pair = api.change(requireNotNull(pair).revision, position = key to at)
            } catch (e: ParallelFailure) {
                if (e.code == "position_changed") {
                    invalid[key] = e.message.orEmpty()
                    pending.remove(key)
                }
                throw e
            }
            if (pending[key] == at) pending.remove(key)
        }
        val state = pair
        if (state != null && active != state.active) pair = api.change(state.revision, active = active)
    }
    private suspend fun saveVisible() {
        capture()
        do { flush() } while (pending.isNotEmpty())
    }
    fun retry() = action {
        saveVisible()
        error = ""
    }
    fun replace(side: String, key: String) = action {
        saveVisible()
        val updated = api.change(requireNotNull(pair).revision, key.takeIf { side == "left" }, key.takeIf { side == "right" }, side)
        pair = updated
        active = updated.active
        error = ""
    }
    fun swap() = action {
        saveVisible()
        val state = requireNotNull(pair)
        val next = if (active == "left") "right" else "left"
        pair = api.change(state.revision, requireNotNull(state.right), state.left, next)
        active = next
        error = ""
    }
    fun selectedChapter(key: String) {
        invalid.remove(key)
        if (!conflict) error = ""
    }
    fun leave() = action {
        if (pair != null) {
            saveVisible()
            check(invalid.isEmpty()) { "有一侧的位置已变化，可重选章节，或放弃未保存的位置后退出。" }
        }
        timer?.cancel()
        closed = true
    }
    fun discardAndLeave() = action {
        timer?.cancel()
        pending.clear()
        closed = true
    }
}
