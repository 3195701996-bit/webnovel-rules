package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Paint
import android.graphics.Rect
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import com.google.android.gms.tasks.Tasks
import com.google.mlkit.vision.common.InputImage
import com.google.mlkit.vision.text.TextRecognition
import com.google.mlkit.vision.text.chinese.ChineseTextRecognizerOptions
import java.io.ByteArrayOutputStream
import kotlin.math.roundToInt
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray

internal data class DialogueLine(
    val x: Float,
    val y: Float,
    val w: Float,
    val h: Float,
    val text: String,
) {
    val language
        get() = if (text.any { it in '\u3400'..'\u9fff' }) "zh" else "en"
}

private suspend fun dialogueLines(
    context: Context,
    bitmap: Bitmap,
    rtl: Boolean,
): List<DialogueLine> =
    withContext(Dispatchers.IO) {
        val scale = minOf(1.0, 2048.0 / maxOf(bitmap.width, bitmap.height))
        val page =
            Bitmap.createBitmap(
                (bitmap.width * scale).roundToInt().coerceAtLeast(1),
                (bitmap.height * scale).roundToInt().coerceAtLeast(1),
                Bitmap.Config.ARGB_8888,
            )
        val reader = TextRecognition.getClient(ChineseTextRecognizerOptions.Builder().build())
        try {
            val canvas = android.graphics.Canvas(page)
            canvas.drawColor(android.graphics.Color.WHITE)
            canvas.drawBitmap(
                bitmap,
                null,
                Rect(0, 0, page.width, page.height),
                Paint(Paint.FILTER_BITMAP_FLAG),
            )
            val text = Tasks.await(reader.process(InputImage.fromBitmap(page, 0)))
            val rows = JSONArray()
            for (block in text.textBlocks) for (line in block.lines) {
                val box = line.boundingBox ?: continue
                if (line.text.isNotBlank())
                    rows.put(JSONArray(listOf(box.left, box.top, box.right, box.bottom, line.text)))
            }
            synchronized(Python::class.java) {
                if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
            }
            val py = Python.getInstance()
            val png =
                ByteArrayOutputStream().use {
                    page.compress(Bitmap.CompressFormat.PNG, 100, it)
                    it.toByteArray()
                }
            val grouped =
                py.getModule("engine.manga.dialogue")
                    .callAttr(
                        "mobile_groups",
                        py.builtins.callAttr("bytes", png),
                        rows.toString(),
                        if (rtl) "rtl" else "ltr",
                    )
            val result = JSONArray(grouped.toString())
            List(result.length()) { i ->
                val item = result.getJSONObject(i)
                DialogueLine(
                    item.getDouble("x").toFloat(),
                    item.getDouble("y").toFloat(),
                    item.getDouble("w").toFloat(),
                    item.getDouble("h").toFloat(),
                    item.getString("text"),
                )
            }
        } finally {
            reader.close()
            page.recycle()
        }
    }

internal class DialoguePlayback(private val output: SpeechOutput) : SpeechEvents {
    var lines by mutableStateOf(emptyList<DialogueLine>())
    var index by mutableIntStateOf(0)
        private set

    var message by mutableStateOf("")
        private set

    private var voices by mutableStateOf(emptyList<SpeechVoice>())
    private var serial = 0L
    private var current by mutableStateOf<String?>(null)
    val active
        get() = current != null

    val canRead
        get() = voice() != null

    private fun voice() =
        voices.firstOrNull {
            !it.online && it.language.language == lines.getOrNull(index)?.language
        }

    fun open() = output.open(this)

    override fun ready(voices: List<SpeechVoice>, reason: String) {
        this.voices = voices
        message = reason
    }

    override fun started(id: String) {
        if (current == id) message = "正在朗读第 ${index+1} 处"
    }

    override fun done(id: String) {
        if (current != id) return
        if (index == lines.lastIndex) stop("本页朗读完毕")
        else {
            index++
            speak()
        }
    }

    override fun failed(id: String, reason: String) {
        if (id == current) stop(reason)
    }

    override fun range(id: String, start: Int) {}

    override fun focusLost() = stop("朗读已中断")

    fun move(delta: Int) {
        if (index + delta in lines.indices) {
            stop("")
            index += delta
        }
    }

    fun speak() {
        val voice = voice() ?: return stop("没有匹配的本机声音，仍可逐处查看")
        if (!output.focus()) return stop("未获得系统音频焦点")
        val id = "dialogue-${++serial}"
        current = id
        if (!output.say(id, lines[index].text, voice, 1f)) stop("系统朗读不可用")
    }

    fun stop(reason: String) {
        current = null
        output.silence()
        message = reason
    }

    fun close() {
        current = null
        output.close()
    }
}

@Composable
internal fun MangaDialogueDialog(bitmap: Bitmap, number: Int, rtl: Boolean, close: () -> Unit) {
    val ctx = LocalContext.current
    val player =
        remember(bitmap, rtl) { DialoguePlayback(AndroidNovelSpeech(ctx.applicationContext)) }
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    var whole by remember(bitmap) { mutableStateOf(false) }
    var attempt by remember { mutableIntStateOf(0) }
    var recognition by remember(bitmap, attempt) { mutableStateOf("正在识别本页对白…") }
    var failed by remember(bitmap, attempt) { mutableStateOf(false) }
    DisposableEffect(player, lifecycle) {
        player.open()
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_STOP && player.active) player.stop("已停止朗读")
        }
        lifecycle.addObserver(observer)
        onDispose {
            lifecycle.removeObserver(observer)
            player.close()
        }
    }
    LaunchedEffect(player, attempt) {
        try {
            player.lines = dialogueLines(ctx, bitmap, rtl)
            recognition = if (player.lines.isEmpty()) "未识别到可读对白" else ""
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            failed = true
            recognition = "文字识别不可用，可重试或返回原页"
        }
    }
    Dialog(onDismissRequest = close) {
        Surface(shape = MaterialTheme.shapes.large) {
            Column(Modifier.fillMaxWidth().padding(12.dp)) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text("对白气泡", style = MaterialTheme.typography.titleLarge)
                    TextButton(onClick = close) { Text("返回原页") }
                }
                Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())) {
                    val box = player.lines.getOrNull(player.index)
                    val image = remember(bitmap) { bitmap.asImageBitmap() }
                    Canvas(
                        Modifier.fillMaxWidth()
                            .heightIn(max = 300.dp)
                            .aspectRatio(bitmap.width.toFloat() / bitmap.height)
                            .testTag("dialogue_page")
                    ) {
                        val w = image.width
                        val h = image.height
                        val cw =
                            if (box == null || whole) w
                            else (w * maxOf(.24f, box.w * 1.55f)).roundToInt().coerceIn(1, w)
                        val ch =
                            if (box == null || whole) h
                            else (h * maxOf(.13f, box.h * 2.4f)).roundToInt().coerceIn(1, h)
                        val x =
                            if (box == null) 0
                            else ((box.x + box.w / 2) * w - cw / 2).roundToInt().coerceIn(0, w - cw)
                        val y =
                            if (box == null) 0
                            else ((box.y + box.h / 2) * h - ch / 2).roundToInt().coerceIn(0, h - ch)
                        val scale = minOf(size.width / cw, size.height / ch)
                        val width = cw * scale
                        val height = ch * scale
                        val left = (size.width - width) / 2
                        val top = (size.height - height) / 2
                        drawImage(
                            image,
                            srcOffset = IntOffset(x, y),
                            srcSize = IntSize(cw, ch),
                            dstOffset = IntOffset(left.roundToInt(), top.roundToInt()),
                            dstSize =
                                IntSize(
                                    width.roundToInt().coerceAtLeast(1),
                                    height.roundToInt().coerceAtLeast(1),
                                ),
                        )
                        box?.let {
                            val origin =
                                Offset(left + (it.x * w - x) * scale, top + (it.y * h - y) * scale)
                            val extent = Size(it.w * w * scale, it.h * h * scale)
                            drawRect(Color.Black, origin, extent, style = Stroke(6f))
                            drawRect(Color.Yellow, origin, extent, style = Stroke(3f))
                        }
                    }
                    if (box != null)
                        TextButton(onClick = { whole = !whole }) {
                            Text(if (whole) "放大对白" else "查看整页")
                        }
                    Text("本机识别 · 横排中文、英文", style = MaterialTheme.typography.bodySmall)
                    Text(
                        "原第 ${number} 页" +
                            if (box == null) ""
                            else " · 对白 ${player.index+1} / ${player.lines.size}"
                    )
                    if (box != null) Text(box.text, Modifier.testTag("dialogue_text"))
                    Text(
                        recognition.ifEmpty {
                            player.message.ifEmpty {
                                if (box != null && !player.canRead) "没有匹配的本机声音，仍可逐处查看" else ""
                            }
                        },
                        Modifier.testTag("dialogue_status"),
                    )
                    if (failed) TextButton(onClick = { attempt++ }) { Text("重新识别") }
                }
                Row {
                    TextButton(enabled = player.index > 0, onClick = { player.move(-1) }) {
                        Text("上一处")
                    }
                    TextButton(
                        enabled = player.index < player.lines.lastIndex,
                        onClick = { player.move(1) },
                    ) {
                        Text("下一处")
                    }
                }
                TextButton(
                    enabled = player.canRead,
                    onClick = { if (player.active) player.stop("已停止朗读") else player.speak() },
                ) {
                    Text(if (player.active) "停止朗读" else "从此朗读")
                }
            }
        }
    }
}
