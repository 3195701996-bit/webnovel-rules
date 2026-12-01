package com.webnovel.mobile

import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.provider.DocumentsContract
import android.text.Layout
import android.text.SpannableStringBuilder
import android.text.Spanned
import android.text.StaticLayout
import android.text.TextPaint
import android.text.style.RelativeSizeSpan
import android.text.style.StyleSpan
import androidx.core.content.FileProvider
import androidx.compose.ui.graphics.toArgb
import org.json.JSONObject
import java.io.File
import java.io.IOException
import java.io.OutputStream
import java.util.UUID

internal class NoteExportConflict : Exception("笔记已变化，请刷新并核对所选条目。")

internal data class ExportedNote(val id: String, val title: String, val quote: String,
                                 val color: AnnotationColor, val note: String)

internal data class NoteExportPayload(val title: String, val filename: String, val markdown: String,
                                      val items: List<ExportedNote>) {
    companion object {
        fun read(reply: HttpText, selected: Set<String>, notes: Boolean): NoteExportPayload {
            if (reply.code == 409) throw NoteExportConflict()
            check(reply.ok) { "读取导出内容失败（HTTP ${reply.code}）" }
            val json = JSONObject(reply.body)
            check(json.getBoolean("ok"))
            val rows = json.getJSONArray("items")
            val items = List(rows.length()) { i ->
                val row = rows.getJSONObject(i)
                ExportedNote(row.getString("id"), row.getString("title"), row.getString("quote"),
                    AnnotationColor.parse(row.getString("color")), row.getString("note"))
            }
            check(items.size == selected.size && items.map { it.id }.toSet() == selected &&
                (notes || items.all { it.note.isEmpty() })) { "导出结果与选择不符，请重新预览。" }
            val stem = json.getString("filename").removeSuffix(".md")
            return NoteExportPayload(json.getString("title"), Export.safeFileName(stem, "阅读摘录") + ".md",
                json.getString("markdown"), items)
        }
    }
}

/** One system-shaped layout for the whole card. Page boundaries fall between measured lines. */
internal class NoteCard(book: String, val item: ExportedNote) {
    companion object {
        const val WIDTH = 900
        const val HEIGHT = 1280
        const val MARGIN = 60
        const val TOP = 68
        const val BODY_HEIGHT = HEIGHT - TOP - 88
        val PAPER = android.graphics.Color.rgb(255, 253, 247)
    }

    private val ink = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
        typeface = Typeface.create("sans-serif", Typeface.NORMAL)
        textSize = 34f
        color = android.graphics.Color.rgb(37, 38, 36)
    }
    private val content = SpannableStringBuilder().apply {
        append(book, StyleSpan(Typeface.BOLD), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        if (book.isNotEmpty()) setSpan(RelativeSizeSpan(1.22f), 0, length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        append("\n")
        append(item.title, StyleSpan(Typeface.BOLD), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
        append("\n\n").append(item.quote)
        if (item.note.isNotEmpty()) append("\n\n我的想法\n").append(item.note)
    }
    internal val layout = StaticLayout.Builder.obtain(content, 0, content.length, ink, WIDTH - 2 * MARGIN)
        .setAlignment(Layout.Alignment.ALIGN_NORMAL).setIncludePad(true).setLineSpacing(5f, 1f)
        .apply { if (Build.VERSION.SDK_INT >= 28) setUseLineSpacingFromFallbacks(true) }.build()
    private val starts = buildList {
        add(0)
        for (line in 1 until layout.lineCount) {
            if (layout.getLineBottom(line) - layout.getLineTop(last()) > BODY_HEIGHT) add(line)
        }
        add(layout.lineCount)
    }
    val pages get() = starts.size - 1
    fun pageText(page: Int): CharSequence = layout.text.subSequence(layout.getLineStart(starts[page]),
        layout.getLineEnd(starts[page + 1] - 1))
    internal fun top(page: Int) = layout.getLineTop(starts[page])
    internal fun bottom(page: Int) = layout.getLineTop(starts[page + 1])

    fun render(page: Int, scale: Float = 1f): Bitmap {
        val image = Bitmap.createBitmap((WIDTH * scale).toInt(), (HEIGHT * scale).toInt(), Bitmap.Config.ARGB_8888)
        val canvas = Canvas(image)
        canvas.scale(scale, scale)
        canvas.drawColor(PAPER)
        val accent = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = item.color.ink.toArgb() }
        canvas.drawRect(MARGIN.toFloat(), 34f, MARGIN + 94f, 43f, accent)
        canvas.save()
        canvas.clipRect(MARGIN, TOP, WIDTH - MARGIN, TOP + bottom(page) - top(page))
        canvas.translate(MARGIN.toFloat(), (TOP - top(page)).toFloat())
        layout.draw(canvas)
        canvas.restore()
        val footer = Paint(ink).apply { textSize = 23f; textAlign = Paint.Align.RIGHT }
        canvas.drawText("${page + 1} / $pages", (WIDTH - MARGIN).toFloat(), HEIGHT - 33f, footer)
        return image
    }
}

internal enum class NoteFormat(val mime: String) { Markdown("text/markdown"), PNG("image/png") }

internal class NoteArtifact(val payload: NoteExportPayload, val format: NoteFormat) {
    val card = if (format == NoteFormat.PNG) NoteCard(payload.title, payload.items.single()) else null
    val count get() = card?.pages ?: 1

    fun name(page: Int): String {
        if (card == null) return payload.filename
        val suffix = if (count == 1) "" else "-${(page + 1).toString().padStart(count.toString().length, '0')}"
        return payload.filename.removeSuffix(".md") + suffix + ".png"
    }

    private fun write(page: Int, out: OutputStream) {
        if (card == null) out.write(payload.markdown.toByteArray(Charsets.UTF_8))
        else {
            val bitmap = card.render(page)
            try { if (!bitmap.compress(Bitmap.CompressFormat.PNG, 100, out)) throw IOException("PNG 编码失败") }
            finally { bitmap.recycle() }
        }
    }

    fun save(context: Context, uri: Uri) {
        val resolver = context.contentResolver
        fun writeUri(page: Int, doc: Uri) {
            val stream = resolver.openOutputStream(doc, "wt") ?: throw IOException("无法打开保存位置")
            stream.use { write(page, it) }
        }
        if (count == 1) return writeUri(0, uri)
        val dir = DocumentsContract.buildDocumentUriUsingTree(uri, DocumentsContract.getTreeDocumentId(uri))
        val created = mutableListOf<Uri>()
        try {
            repeat(count) { page ->
                val file = DocumentsContract.createDocument(resolver, dir, format.mime, name(page))
                    ?: throw IOException("无法创建第 ${page + 1} 张图卡")
                created += file
                writeUri(page, file)
            }
        } catch (e: Exception) {
            var cleaned = true
            created.forEach { if (!runCatching { DocumentsContract.deleteDocument(resolver, it) }.getOrDefault(false)) cleaned = false }
            if (!cleaned) throw IOException("写入中断，请检查所选目录中的图卡文件。", e)
            throw e
        }
    }

    fun chooser(context: Context): Intent {
        val root = File(context.cacheDir, "note-shares")
        root.listFiles()?.filter { it.lastModified() < System.currentTimeMillis() - 86_400_000L }
            ?.forEach { it.deleteRecursively() }
        val dir = File(root, UUID.randomUUID().toString())
        check(dir.mkdirs()) { "无法准备分享文件" }
        try {
            val uris = ArrayList<Uri>(count)
            repeat(count) { page ->
                val file = File(dir, name(page))
                file.outputStream().buffered().use { write(page, it) }
                uris += FileProvider.getUriForFile(context, "${context.packageName}.noteexports", file)
            }
            val send = Intent(if (count == 1) Intent.ACTION_SEND else Intent.ACTION_SEND_MULTIPLE).apply {
                type = format.mime
                if (count == 1) putExtra(Intent.EXTRA_STREAM, uris.first())
                else putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris)
                clipData = ClipData.newRawUri("阅读摘录", uris.first()).apply {
                    uris.drop(1).forEach { addItem(ClipData.Item(it)) }
                }
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            return Intent.createChooser(send, "分享阅读摘录")
        } catch (e: Exception) { dir.deleteRecursively(); throw e }
    }
}
