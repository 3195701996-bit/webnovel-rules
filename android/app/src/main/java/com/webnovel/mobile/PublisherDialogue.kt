package com.webnovel.mobile

import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RectF
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color as UiColor
import androidx.compose.ui.unit.dp
import java.io.File
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.sqrt

internal data class PublisherArea(val box: Panel, val points: List<Pair<Float, Float>>, val text: String,
                                  val background: Int, val transparent: Boolean, val inverted: Boolean, val overlay: Boolean)
internal data class PublisherPage(val languages: List<String>, val frames: List<Panel>,
                                 val layers: Map<String, List<PublisherArea>>, val outlines: List<List<Pair<Float,Float>>>)

private fun JSONObject.points(): List<Pair<Float,Float>> {
    val vertices = getJSONArray("points")
    require(vertices.length() in 3..48)
    return List(vertices.length()) { i ->
        val p = vertices.getJSONArray(i)
        val x = p.getDouble(0).toFloat()
        val y = p.getDouble(1).toFloat()
        require(x in 0f..1f && y in 0f..1f)
        x to y
    }
}

internal class PublisherBook(private val data: JSONObject) {
    fun page(number: Int, joined: Boolean): PublisherPage {
        val langs = data.optJSONArray("languages") ?: JSONArray()
        val languages = (0 until minOf(langs.length(), 32)).map { langs.optString(it) }
        val page = if (joined) null else data.optJSONObject("pages")?.optJSONObject(number.toString())
        val rows = page?.optJSONArray("frames") ?: JSONArray()
        val geometry = runCatching {
            require(rows.length() <= 64)
            orderedPanels(rows) to List(rows.length()) { rows.getJSONObject(it).points() }
        }.getOrNull()
        val layers = languages.associateWith { lang ->
            val areas = page?.optJSONObject("layers")?.optJSONArray(lang) ?: JSONArray()
            (0 until minOf(areas.length(), 64)).mapNotNull { i ->
                val a = areas.optJSONObject(i) ?: return@mapNotNull null
                runCatching {
                    val box = a.panelBounds()
                    PublisherArea(box, a.points(), a.getString("text").take(4096), Color.parseColor(a.getString("bg")),
                        a.optBoolean("transparent"), a.optBoolean("inverted"), a.optBoolean("overlay", true))
                }.getOrNull()
            }
        }
        return PublisherPage(languages, geometry?.first.orEmpty(), layers, geometry?.second.orEmpty())
    }

    companion object {
        fun fromDisk(directory: File?): PublisherBook? {
            if (directory == null) return null
            val file = File(directory, ".acbf.json")
            if (!file.isFile) return null
            return runCatching {
                require(!java.nio.file.Files.isSymbolicLink(file.toPath()) && file.length() <= 4L * 1024 * 1024)
                PublisherBook(JSONObject(file.readText()))
            }.getOrElse { PublisherBook(JSONObject()) }
        }
    }
}

internal fun PublisherArea.intersects(frame: Panel) = box.x < frame.x + frame.w && frame.x < box.x + box.w &&
    box.y < frame.y + frame.h && frame.y < box.y + box.h

internal fun publisherPath(points: List<Pair<Float,Float>>, frame: Panel, dest: RectF): Path = Path().apply {
    points.forEachIndexed { i, (px, py) ->
        val x = dest.left + ((px-frame.x)/frame.w*dest.width()).toFloat()
        val y = dest.top + ((py-frame.y)/frame.h*dest.height()).toFloat()
        if (i == 0) moveTo(x, y) else lineTo(x, y)
    }
    close()
}

internal fun drawPublisherAreas(canvas: Canvas, dest: RectF, frame: Panel, areas: List<PublisherArea>, density: Float) {
    val w = (dest.width() / frame.w).toFloat()
    val h = (dest.height() / frame.h).toFloat()
    fun x(v: Double) = dest.left + ((v - frame.x) * w).toFloat()
    fun y(v: Double) = dest.top + ((v - frame.y) * h).toFloat()
    val save = canvas.save()
    canvas.clipRect(dest)
    for (a in areas) {
        if (!a.overlay) continue
        val path = publisherPath(a.points, frame, dest)
        val at = canvas.save()
        canvas.clipPath(path)
        if (!a.transparent) canvas.drawPath(path, Paint(Paint.ANTI_ALIAS_FLAG).apply { color = a.background })
        val box = a.box
        val width = (box.w * w).toInt().coerceIn(1, 32768)
        val height = (box.h * h).toFloat()
        val paint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
            color = if (a.inverted) Color.WHITE else Color.BLACK
            textSize = (.8f * sqrt(width * height / (a.text.length + 1))).coerceIn(8*density, 24*density)
        }
        val layout = StaticLayout.Builder.obtain(a.text, 0, a.text.length, paint, width)
            .setAlignment(Layout.Alignment.ALIGN_CENTER).setIncludePad(false).build()
        canvas.translate(x(box.x), y(box.y) + (height-layout.height)/2)
        layout.draw(canvas)
        canvas.restoreToCount(at)
    }
    canvas.restoreToCount(save)
}

@Composable
internal fun PublisherLanguage(page: PublisherPage, selected: String, onSelect: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        TextButton(onClick = { open = true }) { Text("书内对白 · " + selected.ifEmpty { "原图" }, color = UiColor.White) }
        DropdownMenu(open, onDismissRequest = { open = false }) {
            for (lang in listOf("") + page.languages) {
                DropdownMenuItem(text = { Text(lang.ifEmpty { "原图" }) }, onClick = { onSelect(lang); open = false })
            }
        }
    }
}

@Composable
internal fun PublisherTranscript(areas: List<PublisherArea>, page: PublisherPage, language: String) {
    val text = when {
        page.languages.isEmpty() -> "本书没有可用的书内对白，显示原图。"
        language.isNotEmpty() && page.layers[language].isNullOrEmpty() -> "本页没有 $language 对白，显示原图。"
        else -> areas.joinToString("\n") { it.text }
    }
    if (text.isNotEmpty()) key(text) {
        Text(text, Modifier.heightIn(max = 96.dp).verticalScroll(rememberScrollState()).padding(horizontal = 12.dp),
             color = UiColor.White)
    }
}
