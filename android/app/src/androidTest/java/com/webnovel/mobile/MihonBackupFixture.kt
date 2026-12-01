package com.webnovel.mobile

import java.io.ByteArrayOutputStream
import java.util.zip.GZIPOutputStream

/** Minimal Mihon Backup, BackupManga, BackupChapter, BackupCategory, BackupHistory and BackupSource messages. */
internal class MihonBackupFixture {
    private val library = Message()

    class Message : ByteArrayOutputStream() {
        private fun varint(input: Long) {
            var rest = input
            while (rest ushr 7 != 0L) {
                write((rest.toInt() and 127) or 128)
                rest = rest ushr 7
            }
            write(rest.toInt())
        }
        fun number(field: Int, value: Long) { varint(field.toLong() shl 3); varint(value) }
        private fun bytes(field: Int, value: ByteArray) {
            varint((field.toLong() shl 3) or 2)
            varint(value.size.toLong())
            write(value)
        }
        fun text(field: Int, value: String) = bytes(field, value.toByteArray(Charsets.UTF_8))
        fun message(field: Int, content: Message.() -> Unit) = bytes(field, Message().apply(content).toByteArray())
    }

    fun source(id: Long, name: String) { library.message(101) { text(1, name); number(2, id) } }
    fun group(order: Long, name: String) { library.message(2) { text(1, name); number(2, order) } }
    fun work(source: Long, url: String, title: String, data: Message.() -> Unit = {}) {
        library.message(1) { number(1, source); text(2, url); text(3, title); data() }
    }
    fun compressed(): ByteArray {
        val out = ByteArrayOutputStream()
        GZIPOutputStream(out).use { it.write(library.toByteArray()) }
        return out.toByteArray()
    }
}
