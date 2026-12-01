package com.webnovel.mobile

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.util.Base64
import androidx.core.graphics.ColorUtils
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject
import java.io.File

internal enum class FixedAccent(val label: String, val rgb: Int) {
    Ink("蓝灰", 0xff31546b.toInt()), Pine("松绿", 0xff236c55.toInt()), Plum("梅紫", 0xff85486c.toInt())
}

internal sealed interface DetailCover {
    data class Novel(val key: String) : DetailCover
    data class Manga(val source: String, val id: String) : DetailCover
}

private const val MAX_IMAGE = 12 * 1024 * 1024

private fun localFile(root: File, relative: String, max: Int): File? {
    val file = File(root, relative)
    return file.takeIf { it.canonicalFile == File(root.canonicalFile, relative) && it.isFile && it.length() in 1..max.toLong() }
}

internal fun mangaCover(root: File, cover: DetailCover.Manga): ByteArray? {
    val (source, id) = cover
    if (listOf(source, id).any { it.isBlank() || it.startsWith('.') || '/' in it || '\\' in it }) return null
    val canonical = OfflineStore.canonicalMangaSource(source)
    val comic = if (canonical == "jm") id.trim().replace(Regex("(?i)^jm\\s*(?=\\d+$)"), "") else id
    val personal = personalMetadataPath(canonical, comic)
    localFile(root, personal, 6 * 1024 * 1024)?.let { file ->
        val encoded = runCatching {
            validatePersonalMetadataSchema(personal, JSONObject(file.readText()))
        }.getOrNull()
        if (!encoded.isNullOrEmpty()) return Base64.decode(encoded, Base64.DEFAULT)
    }
    for (storage in listOf("downloads", "_cache")) {
        for (alias in (listOf(source) + OfflineStore.mangaSourceAliases(source)).distinct()) {
            for (ext in listOf("webp", "jpg", "jpeg", "png", "gif", "avif")) {
                localFile(root, "manga/$storage/$alias/$comic/cover.$ext", MAX_IMAGE)?.let { return it.readBytes() }
            }
        }
    }
    return null
}

internal fun readDetailAccent(context: Context, cover: DetailCover): Int? {
    val root = OfflineStore.runtimeDir(context)
    val data = when (cover) {
        is DetailCover.Manga -> mangaCover(root, cover)
        is DetailCover.Novel -> {
            synchronized(Python::class.java) {
                if (!Python.isStarted()) Python.start(AndroidPlatform(context.applicationContext))
            }
            Python.getInstance().getModule("android_novel_cover").callAttr("read", root.path, cover.key).toJava(ByteArray::class.java)
        }
    } ?: return null
    if (data.size !in 1..MAX_IMAGE) return null
    val options = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(data, 0, data.size, options)
    if (options.outWidth <= 0 || options.outHeight <= 0) return null
    options.inSampleSize = 1
    while (maxOf(options.outWidth, options.outHeight) / options.inSampleSize > 96) options.inSampleSize *= 2
    options.inJustDecodeBounds = false
    options.inPreferredConfig = Bitmap.Config.ARGB_8888
    val image = BitmapFactory.decodeByteArray(data, 0, data.size, options) ?: return null
    return try { dominantCoverColor(image) } finally { image.recycle() }
}

internal fun dominantCoverColor(image: Bitmap): Int? {
    // Count chromatic pixels by hue. Neutral borders and transparent backgrounds do not vote.
    val counts = IntArray(24)
    val red = IntArray(24)
    val green = IntArray(24)
    val blue = IntArray(24)
    val hsv = FloatArray(3)
    var visible = 0
    for (y in 0 until image.height) for (x in 0 until image.width) {
        val pixel = image.getPixel(x, y)
        if (Color.alpha(pixel) < 192) continue
        visible++
        Color.colorToHSV(pixel, hsv)
        if (hsv[1] < .17f || hsv[2] < .12f) continue
        val bin = ((hsv[0] + 7.5f) / 15f).toInt() % 24
        counts[bin]++
        red[bin] += Color.red(pixel)
        green[bin] += Color.green(pixel)
        blue[bin] += Color.blue(pixel)
    }
    val bin = counts.indices.maxBy { counts[it] }
    val n = counts[bin]
    if (n == 0 || n * 25 < visible) return null
    return Color.rgb(red[bin] / n, green[bin] / n, blue[bin] / n)
}

internal fun legibleAccent(seed: Int, surfaces: List<Int>, highContrast: Boolean): Int {
    val target = if (highContrast) 7.0 else 4.5
    val pole = if (ColorUtils.calculateLuminance(surfaces.first()) < .5) Color.WHITE else Color.BLACK
    for (step in 0..100) {
        val color = ColorUtils.blendARGB(seed, pole, step / 100f)
        if (surfaces.all { ColorUtils.calculateContrast(color, it) >= target } &&
            maxOf(ColorUtils.calculateContrast(Color.BLACK, color), ColorUtils.calculateContrast(Color.WHITE, color)) >= target) return color
    }
    return pole
}
