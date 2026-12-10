package com.webnovel.mobile

import android.content.Context
import android.os.Build
import android.util.JsonReader
import android.util.JsonToken
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.File
import java.io.IOException
import java.io.InputStreamReader
import java.security.MessageDigest
import java.text.Normalizer
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap

/**
 * 离线本地索引（方向基线 §5.4 / §6.6）。
 *
 * 背景：主框架过去只在引擎 ready 时才出现，错误页却承诺"已下载内容仍可离线阅读"，
 * 而那时**根本进不去书架**。本文件让界面在**引擎完全不可用**时也能展示并使用
 * 已下载内容：直接读应用私有目录里的既有文件（Python 仍是业务写入权威，
 * 这里只做**只读**索引，不写任何业务文件，避免两套写入互相打架）。
 *
 * 目录契约（与引擎一致，改一处必须同时改另一处）：
 *   小说：`runtime/books/<key>/_state.json`（book/chapters/completed/failed）
 *         正文缓存 `runtime/books/<key>/<cache_key_of(url)>.cache`，内容为"章节名\n\n正文"
 *         阅读位置 `runtime/book_progress.json` → { "<key>": {"idx": N, "pct": …, "name": …, "ts": …} }
 *           ⚠ 服务端写的是 **`idx`**（见 server/novel_api.py::api_book_progress_save）。
 *           本文档曾写作 `index`，而读侧照着它 `optInt("index", 0)` → **永远读到 0**：
 *           离线书架显示不出"读到哪"、点开也总从第一章已下载章开始。两个键都读。
 *   漫画：`runtime/manga/_library.json`（书库元数据）
 *         已下载图片 `runtime/manga/downloads/<source>/<comic_id>/<chapter_id>/0000.jpg`
 */
object OfflineStore {

    // Offline shelf and reader can request the same comic in one app session. Keep the
    // validated file index so opening its detail does not reopen every image header.
    // Cache-hit fingerprints stay O(1); the app invalidates the index after its
    // own download/delete operations because nested mutations do not change the
    // comic root's mtime.
    private data class MangaIndexEntry(
        val fingerprint: List<String>,
        val catalog: MangaFileCatalog,
    )
    private val mangaIndex = ConcurrentHashMap<String, MangaIndexEntry>()
    private const val MANGA_INDEX_LIMIT = 32

    private fun mangaIndexKey(root: File, source: String, comicId: String) =
        "${root.absolutePath}|$source|$comicId"

    private fun mangaFingerprint(rootDir: File, source: String, comicId: String): List<String> =
        mangaSourceAliases(source).flatMap { alias ->
            mangaMediaRoots(rootDir).map { media ->
                val comic = File(media, "$alias/$comicId")
                buildString {
                    append(comic.absolutePath).append(':')
                    append(comic.lastModified()).append(':').append(comic.exists())
                    for (name in listOf("_info.json", "_info_full.json")) {
                        val manifest = File(comic, name)
                        append('|').append(manifest.length()).append('@').append(manifest.lastModified())
                    }
                }
            }
        }

    internal fun mangaFileCatalog(
        rootDir: File, source: String, comicId: String,
    ): MangaFileCatalog {
        val key = mangaIndexKey(rootDir, source, comicId)
        val fingerprint = mangaFingerprint(rootDir, source, comicId)
        mangaIndex[key]?.takeIf { it.fingerprint == fingerprint }?.let { return it.catalog }
        val catalog = scanMangaChapters(rootDir, source, comicId)
        mangaIndex[key] = MangaIndexEntry(fingerprint, catalog)
        if (mangaIndex.size > MANGA_INDEX_LIMIT) {
            val oldest = mangaIndex.keys.firstOrNull { it != key }
            if (oldest != null) mangaIndex.remove(oldest)
        }
        return catalog
    }

    internal fun invalidateMangaIndex(root: File, source: String, comicId: String) {
        mangaSourceAliases(source).forEach { alias ->
            mangaIndex.remove(mangaIndexKey(root, alias, comicId))
        }
    }

    /** CopyManga APP/Web adapters share comic identities but older builds used separate roots. */
    internal fun mangaSourceAliases(source: String): List<String> =
        if (source == "copymanga" || source == "copymanga_web") {
            listOf("copymanga", "copymanga_web")
        } else listOf(source)

    internal fun canonicalMangaSource(source: String): String =
        if (source == "copymanga_web") "copymanga" else source

    fun runtimeDir(ctx: Context): File = File(ctx.filesDir, "runtime")

    /**
     * 章节 URL → 缓存文件名键。**必须与服务端 `engine/app_utils.cache_key_of`
     * 算出逐字相同的结果**（磁盘上的缓存文件名是服务端写的，键不同就找不到文件，
     * 离线阅读会误报"这一章没有下载到本机"）。
     *
     * 服务端实现是 `re.sub(r"[^\w\u4e00-\u9fff-]", "_", url)[-60:]`，其中 Python 的
     * `\w` 是 **Unicode 感知**的（等价于"Unicode 字母/数字 + 下划线"）。
     * 而 Kotlin/Java 的 `\w` 只匹配 ASCII，旧实现仅补了 `\u4e00-\u9fff`：
     * 假名（第1話 的 話 在范围内、但 ぁ-ん 不在）、韩文、CJK 扩展 A/B
     * 都会与服务端算出**不同的键**。这里改用 `\p{L}\p{N}_`（字母/数字/下划线），
     * 与服务端语义对齐。由 `OfflineIndexTest` 用真实数据钉住。
     */
    fun cacheKeyOf(url: String): String {
        val key = invalidCacheKeyChars.replace(url, "_")
        val length = key.codePointCount(0, key.length)
        return if (length <= 60) key else key.substring(key.offsetByCodePoints(0, length - 60))
    }

    private val invalidCacheKeyChars = Regex("[^\\p{L}\\p{N}_-]")

    data class OfflineNovel(
        val key: String,
        val name: String,
        val author: String,
        val chapterCount: Int,
        val downloadedCount: Int,
        val lastIndex: Int,
        val lastChapterName: String,
        /** 已下载的章节序号（升序）：离线阅读只在这些章之间跳 */
        val downloadedIndices: List<Int> = emptyList(),
        val needsSelection: Boolean = false,
        val ambiguousLegacyCache: Boolean = false,
    ) {
        /** 打开时从哪一章开始：优先上次读到且已下载，否则第一章已下载 */
        val startIndex: Int
            get() = if (needsSelection) 0 else if (lastIndex in downloadedIndices) lastIndex
                    else (downloadedIndices.firstOrNull() ?: 1)

        val label: String
            get() {
                // ⚠ 必须先取到局部变量：`buildString { }` 的接收者是 StringBuilder，
                // 它带来的 `CharSequence.lastIndex`（= 当前长度-1）**遮蔽**本类的
                // `lastIndex` 字段。此前写成 `if (lastIndex in 1..chapterCount …)`
                // 实际比较的是"字符串长度-1 是否 ≤ 章数"，几乎恒为假
                // ——"读到…"这段**从来没有显示过**（2026-09-18 用 JVM 单测抓到）。
                if (isLocalPdf(key)) return "PDF · 共 ${chapterCount} 页"
                val idx = lastIndex
                return buildString {
                    append(if (author.isBlank()) "佚名" else author)
                    append(" · 已下载 ").append(downloadedCount).append("/")
                        .append(chapterCount).append(" 章")
                    if (ambiguousLegacyCache) append(" · 旧缓存无法唯一定位")
                    if (idx in 1..chapterCount && lastChapterName.isNotBlank()) {
                        append(" · 读到 ").append(lastChapterName)
                    }
                }
            }
    }

    data class OfflineManga(
        val source: String,
        val comicId: String,
        val title: String,
        val chapterCount: Int,
        val imageCount: Int,
    ) {
        val label: String get() = "已下载 $chapterCount 话 · $imageCount 张图"
    }

    internal fun readJson(f: File): JSONObject? =
        runCatching { if (f.isFile) JSONObject(f.readText(Charsets.UTF_8)) else null }.getOrNull()

    private fun readJsonArray(f: File): JSONArray? =
        runCatching { if (f.isFile) JSONArray(f.readText(Charsets.UTF_8)) else null }.getOrNull()

    private fun readProgress(root: File): JSONObject? =
        readJson(File(root, "book_progress.json"))

    internal fun novelDisplayInfo(dir: File, state: JSONObject): JSONObject {
        val info = state.optJSONObject("book") ?: JSONObject()
        // Independent confirmed display fields; never mutate the crawler's
        // files and never apply a record belonging to another book URL.
        val metadata = readJson(File(dir, "_metadata.json"))
        val bookUrl = info.optString("book_url")
        val fields = metadata?.optJSONObject("metadata")
        val fieldNames = fields?.keys()?.asSequence()?.toList().orEmpty()
        if (bookUrl.isNotBlank() && metadata?.opt("version") == 1 &&
            metadata.optString("book_url") == bookUrl && fields != null &&
            fieldNames.isNotEmpty() && fieldNames.all { it in listOf("name", "author") } &&
            fieldNames.all { name -> fields.opt(name).let { it is String && it.length <= 300 } } &&
            (fields.opt("name") as? String)?.isNotBlank() == true) {
            for (field in listOf("name", "author")) {
                val value = fields.opt(field)
                if (value is String && value.isNotBlank()) info.put(field, value)
            }
        }
        if (metadata?.opt("version") == 1 && bookUrl.isNotBlank() && metadata.optString("book_url") == bookUrl) {
            val external = metadata.optJSONObject("catalog_fields")
            for ((field, limit) in mapOf("name" to 300, "author" to 300, "intro" to 8000)) {
                val value = external?.opt(field)
                if (value is String && value.isNotBlank() && value.length <= limit) info.put(field, value)
            }
        }
        return info
    }

    // ── 小说 ──

    fun novels(ctx: Context): List<OfflineNovel> = novelsFrom(runtimeDir(ctx))

    /**
     * 离线小说索引（**纯文件读取**，便于用 JVM 单测覆盖）。
     *
     * 抽成接收 root 而不是 Context 的原因：这段解析决定用户在离线模式下
     * "看到什么、从哪一章接着读"，历史上却只因为 `index`/`idx` 一个键名之差
     * 就永远读到 0（离线书架不显示"读到哪"、点开总回到第一章已下载章）。
     * 纯函数才好用用例钉住。
     */
    internal fun novelsFrom(root: File): List<OfflineNovel> {
        val booksDir = File(root, "books")
        if (!booksDir.isDirectory) return emptyList()
        val progress = readProgress(root)
        val out = ArrayList<OfflineNovel>()
        for (dir in booksDir.listFiles().orEmpty().sortedBy { it.name }) {
            if (!dir.isDirectory) continue
            val state = readJson(File(dir, "_state.json")) ?: continue
            val info = novelDisplayInfo(dir, state)
            if (isLocalPdf(dir.name)) {
                val pages = state.optJSONObject("local_import")?.optInt("page_count") ?: 0
                if (pages in 1..4096 && File(dir, "original.pdf").isFile) {
                    out.add(OfflineNovel(dir.name, info.optString("name"), "", pages, pages, 0, ""))
                }
                continue
            }
            val catalog = OfflineNovelCatalog(dir, state)
            val downloadedIdx = catalog.downloaded.keys.toList()
            if (downloadedIdx.isEmpty() && !catalog.hasAmbiguousLegacyCache) continue
            val record = progress?.optJSONObject(dir.name)
            val resume = catalog.resume(record)
            out.add(OfflineNovel(
                key = dir.name,
                name = info.optString("name").ifBlank { dir.name },
                author = info.optString("author"),
                chapterCount = catalog.total,
                downloadedCount = downloadedIdx.size,
                lastIndex = resume.index,
                lastChapterName = resume.title,
                needsSelection = resume.needsSelection || catalog.unreadableLegacy(resume.index) ||
                    (resume.index == 0 && catalog.hasAmbiguousLegacyCache),
                ambiguousLegacyCache = catalog.hasAmbiguousLegacyCache,
                downloadedIndices = downloadedIdx,
            ))
        }
        return out
    }

    internal fun isBareNovelOrdinal(record: JSONObject) =
        (record.has("idx") || record.has("index")) &&
            (record.opt("chapter_url") as? String).isNullOrEmpty() &&
            (record.opt("name") as? String).isNullOrEmpty()

    /** Old ordinal-only writes refer to the initial TXT edition, including after restoring its default rule. */
    internal fun bindOriginalTxtOrdinal(record: JSONObject, localImport: JSONObject?): JSONObject? {
        if (!isBareNovelOrdinal(record) || localImport?.optString("format") != "txt" ||
            !localImport.has("chapter_apply_revision")) return record
        val ordinal = when (val value = record.opt(if (record.has("idx")) "idx" else "index")) {
            is Int -> value.toLong()
            is Long -> value
            else -> return null
        }
        val digest = localImport.opt("sha256") as? String
        if (ordinal <= 0 || digest.isNullOrBlank()) return null
        return JSONObject(record.toString()).put("chapter_url", "urn:webnovel:local:$digest:$ordinal")
    }

    internal data class NovelResume(val index: Int, val title: String, val byIdentity: Boolean) {
        val needsSelection get() = byIdentity && index == 0
    }

    private fun novelResume(chapters: JSONArray, record: JSONObject?): NovelResume {
        val oldIndex = record?.optInt("idx", record.optInt("index", 0)) ?: 0
        val url = record?.opt("chapter_url") as? String ?: ""
        val lastNameRecord = (record?.opt("name") as? String).orEmpty().trim().take(100)
        val positions = 0 until chapters.length()
        fun name(i: Int) = chapters.optJSONObject(i)?.optString("name").orEmpty().trim().take(100)
        val byIdentity = url.isNotEmpty() || (lastNameRecord.isNotEmpty() && positions.any { name(it).isNotEmpty() })
        val lastIndex = when {
            url.isNotEmpty() -> positions.singleOrNull { chapters.optJSONObject(it)?.optString("url") == url }?.plus(1) ?: 0
            byIdentity -> {
                val matches = positions.filter { name(it) == lastNameRecord }
                val heading = Regex("""(第[0-9]+章)\s+.+""").matchEntire(lastNameRecord)?.groupValues?.get(1)
                val match = if (matches.isEmpty() && heading != null) positions.singleOrNull { name(it) == heading }
                            else matches.singleOrNull()
                match?.plus(1) ?: 0
            }
            else -> oldIndex
        }
        val title = if (url.isNotEmpty() && lastIndex > 0) name(lastIndex - 1)
                    else lastNameRecord.ifBlank { name(lastIndex - 1) }
        return NovelResume(lastIndex, title, byIdentity)
    }

    /** 离线读一章：返回正文（章节名 + 内容），没有缓存返回 null（界面照实说"这一章没下载"） */
    fun readNovelChapter(ctx: Context, key: String, index: Int): Pair<String, String>? =
        readNovelChapterFrom(runtimeDir(ctx), key, index)

    internal fun readNovelChapterFrom(root: File, key: String, index: Int): Pair<String, String>? =
        readNovelContentFrom(root, key, index)?.let { it.name to it.content }

    fun readNovelContent(ctx: Context, key: String, index: Int): ChapterContent? =
        readNovelContentFrom(runtimeDir(ctx), key, index)

    internal data class OfflineNovelSnapshot(val chapter: ChapterContent, val imageMarkers: Set<String>)

    internal fun readNovelSnapshot(ctx: Context, key: String, index: Int): OfflineNovelSnapshot? =
        readNovelSnapshotFrom(runtimeDir(ctx), key, index)

    internal fun readNovelContentFrom(root: File, key: String, index: Int): ChapterContent? =
        readNovelSnapshotFrom(root, key, index)?.chapter

    internal fun openNovelUtf8(file: File): BufferedReader =
        InputStreamReader(file.inputStream(), Charsets.UTF_8.newDecoder()).buffered()

    internal fun novelImageMarkers(entry: JSONObject): Set<String> = buildSet {
        entry.optJSONObject("images")?.keys()?.forEach { add(it) }
        entry.optJSONArray("unavailable_images")?.let { notes ->
            for (i in 0 until notes.length()) (notes.opt(i) as? String)?.let(::add)
        }
    }

    internal data class OfflineNovelRow(val index: Int, val url: String, val title: String)

    // Only cache validation results when the OS supplies nanosecond modification and change times.
    private val verifiedBodies = java.util.Collections.synchronizedMap(
        object : LinkedHashMap<File, Pair<OfflineChapterStamp, Boolean>>(128, 0.75f, true) {
            override fun removeEldestEntry(eldest: MutableMap.MutableEntry<File, Pair<OfflineChapterStamp, Boolean>>) =
                size > 4096
        }
    )

    /** Reject blank, invalid UTF-8 and linked bodies using the same decoder as the file reader. */
    private fun readableBody(file: File): Boolean {
        val stamp = if (Build.VERSION.SDK_INT >= 27) localStamp(file) ?: return false else null
        if (stamp != null) verifiedBodies[file]?.takeIf { it.first == stamp }?.let { return it.second }
        if (!file.isFile || file.length() == 0L) return false
        val readable = try {
            if (file.canonicalFile != File(file.parentFile?.canonicalFile ?: return false, file.name)) return false
            openNovelUtf8(file).use { input ->
                val chars = CharArray(4096)
                var hasText = false
                var count = input.read(chars)
                while (count >= 0) {
                    if (!hasText) hasText = (0 until count).any { !chars[it].isWhitespace() }
                    count = input.read(chars)
                }
                hasText
            }
        } catch (_: IOException) { false }
        if (stamp != null && localStamp(file) == stamp) verifiedBodies[file] = stamp to readable
        return readable
    }

    /** Old imports can have one unnamed .cache. More than one possible owner makes it unreadable. */
    internal class OfflineNovelCatalog(private val dir: File, state: JSONObject?) {
        private val chapters = state?.optJSONArray("chapters") ?: JSONArray()
        private val localImport = state?.optJSONObject("local_import")
        val hasSourceHistory get() = localImport == null
        val isEpub get() = localImport?.optString("format") == "epub"
        val total = chapters.length()
        val speechEdition by lazy {
            val book = state?.optJSONObject("book")
            JSONArray().put(dir.name).put(book?.optString("source_uid").orEmpty())
                .put(book?.optString("book_url").orEmpty()).put(localImport?.optString("sha256").orEmpty()).toString()
        }
        val title by lazy { state?.let { novelDisplayInfo(dir, it).optString("name") }.orEmpty().ifBlank { dir.name } }
        val recordedRows by lazy {
            (0 until total).mapNotNull { i -> chapters.optJSONObject(i)?.let {
                OfflineNovelRow(i + 1, it.opt("url") as? String ?: "", it.optString("name"))
            } }
        }

        fun savedStart(fallback: OfflineNovelRow? = null, fallbackPct: Int = 0): Pair<OfflineNovelRow, Int>? {
            val progressFile = File(dir.parentFile?.parentFile ?: return null, "book_progress.json")
            val progress = readJson(progressFile)
            if (progress == null && progressFile.exists()) return null
            val record = progress?.optJSONObject(dir.name)
            if (record == null) {
                if (progress?.has(dir.name) == true) return null
                if (fallback != null) return resolve(fallback)?.let { it to fallbackPct }
                return downloaded.values.firstOrNull()?.let { it to 0 }
            }
            val row = downloaded[resume(record).index] ?: return null
            return row to record.optInt("pct").coerceIn(0, 100)
        }

        val downloaded: Map<Int, OfflineNovelRow>
        private val legacyIndices: Set<Int>
        val hasAmbiguousLegacyCache: Boolean

        init {
            val available = linkedMapOf<Int, OfflineNovelRow>()
            val owners = HashMap<String, Int>()
            val legacy = mutableSetOf<Int>()
            for (i in 0 until total) {
                val entry = chapters.optJSONObject(i) ?: continue
                val url = if (entry.isNull("url")) "" else (entry.opt("url") as? String ?: continue).ifBlank { "" }
                val filename = cacheKeyOf(url)
                val index = i + 1
                if (url.isEmpty()) legacy.add(index)
                val previous = owners.put(filename, index)
                if (previous != null) {
                    available.remove(previous)
                    continue
                }
                val cache = File(dir, "$filename.cache")
                if (readableBody(cache)) {
                    available[index] = OfflineNovelRow(index, url, entry.optString("name"))
                }
            }
            downloaded = available
            legacyIndices = legacy
            val unnamed = File(dir, ".cache")
            hasAmbiguousLegacyCache = legacy.size > 1 && unnamed.isFile && unnamed.length() > 0
        }

        fun unreadableLegacy(index: Int) = index in legacyIndices && index !in downloaded

        fun resume(saved: JSONObject?): NovelResume {
            val record = if (saved == null) null else
                bindOriginalTxtOrdinal(saved, localImport) ?: return NovelResume(0, "", true)
            val position = novelResume(chapters, record)
            // An original-edition ordinal cannot resume at a different downloaded chapter.
            return if (record !== saved && position.index !in downloaded) NovelResume(0, "", true) else position
        }

        fun startRow(suggestedIndex: Int): OfflineNovelRow? {
            if (suggestedIndex == 0) return null
            val record = dir.parentFile?.parentFile?.let(::readProgress)?.optJSONObject(dir.name)
            val resume = resume(record)
            if (resume.needsSelection || unreadableLegacy(resume.index)) return null
            val index = if (resume.byIdentity) resume.index else suggestedIndex
            if (unreadableLegacy(index)) return null
            return downloaded[index] ?: downloaded.values.firstOrNull()
        }

        fun read(index: Int): OfflineNovelSnapshot? =
            downloaded[index]?.let { readNovelSnapshot(dir, chapters, it) }

        fun resolve(row: OfflineNovelRow): OfflineNovelRow? = if (row.url.isEmpty()) {
            downloaded[row.index]?.takeIf { it == row }
        } else downloaded.values.firstOrNull { it.url == row.url }

        fun read(row: OfflineNovelRow): OfflineNovelSnapshot? =
            resolve(row)?.let { readNovelSnapshot(dir, chapters, it) }
    }

    internal fun novelCatalogFrom(root: File, key: String): OfflineNovelCatalog {
        val dir = File(File(root, "books"), key)
        return OfflineNovelCatalog(dir, readJson(File(dir, "_state.json")))
    }

    internal fun readNovelSnapshotFrom(root: File, key: String, index: Int): OfflineNovelSnapshot? =
        novelCatalogFrom(root, key).read(index)

    private fun readNovelSnapshot(dir: File, chapters: JSONArray, row: OfflineNovelRow): OfflineNovelSnapshot? {
        val (index, url, name) = row
        val entry = chapters.getJSONObject(index - 1)
        val f = File(dir, cacheKeyOf(url) + ".cache")
        if (!f.isFile || f.length() == 0L) return null
        val raw = try {
            if (f.canonicalFile != File(dir.canonicalFile, f.name)) return null
            openNovelUtf8(f).use { it.readText() }
        } catch (_: IOException) {
            return null
        }
        if (raw.isBlank()) return null
        val images = novelIllustrations(entry.optJSONObject("images"))
        // A marker changing between a wrapped paragraph and an illustration changes its layout.
        val metadata = JSONArray().put(name)
        for ((marker, image) in images.toSortedMap()) {
            metadata.put(JSONArray().put(marker).put(image.file).put(image.width).put(image.height)
                .put(image.alt).put(image.decorative))
        }
        val digest = MessageDigest.getInstance("SHA-256")
        digest.update(metadata.toString().toByteArray(Charsets.UTF_8))
        digest.update(0)
        val revision = digest.digest(raw.toByteArray(Charsets.UTF_8)).joinToString("") { "%02x".format(it) }
        val body = raw.removePrefix(name + "\n\n")
        val chapter = ChapterContent(index, name, true, body, index.takeIf { it > 1 }?.minus(1),
            index.takeIf { it < chapters.length() }?.plus(1), chapters.length(),
            images = images, url = url, revision = revision, imageMarkers = novelImageMarkers(entry), diskSource = raw)
        return OfflineNovelSnapshot(chapter, chapter.imageMarkers)
    }

    fun novelChapterCount(ctx: Context, key: String): Int =
        novelChapterCountFrom(runtimeDir(ctx), key)

    internal fun novelChapterCountFrom(root: File, key: String): Int {
        val state = readJson(File(File(File(root, "books"), key), "_state.json"))
            ?: return 0
        return state.optJSONArray("chapters")?.length() ?: 0
    }

    /** 已下载的章节序号（离线阅读器只在这些章之间跳，避免点进空白章） */
    fun novelDownloadedIndices(ctx: Context, key: String): List<Int> =
        novelDownloadedIndicesFrom(runtimeDir(ctx), key)

    internal fun novelDownloadedIndicesFrom(root: File, key: String): List<Int> =
        novelCatalogFrom(root, key).downloaded.keys.toList()

    // ── 漫画 ──

    fun manga(ctx: Context): List<OfflineManga> = mangaFrom(runtimeDir(ctx))

    /** 离线漫画索引（**纯文件读取**，便于 JVM 单测覆盖；理由同 novelsFrom） */
    internal fun mangaFrom(rootDir: File): List<OfflineManga> {
        val mangaDir = File(rootDir, "manga")
        val root = File(mangaDir, "downloads")
        val legacyCacheRoot = MangaCacheLocation.rootFor(rootDir)
        if (!root.isDirectory && !legacyCacheRoot.isDirectory) return emptyList()
        val titles = mangaTitles(mangaDir)
        val identities = LinkedHashSet<Pair<String, String>>()
        for (mediaRoot in listOf(root, legacyCacheRoot)) {
            for (src in mediaRoot.listFiles().orEmpty().sortedBy { it.name }) {
                if (!src.isDirectory) continue
                for (comic in src.listFiles().orEmpty().sortedBy { it.name }) {
                    if (!comic.isDirectory) continue
                    identities.add(canonicalMangaSource(src.name) to comic.name)
                }
            }
        }
        return identities.mapNotNull { (source, comicId) -> diskManga(rootDir, source, comicId, titles) }
            .sortedByDescending { it.imageCount }
    }

    internal fun diskManga(root: File, source: String, comicId: String): OfflineManga? =
        diskManga(root, source, comicId, mangaTitles(File(root, "manga")))

    private fun mangaTitles(mangaDir: File): Map<String, String> {
        val titles = HashMap<String, String>()          // "source|comicId" → title
        readJsonArray(File(mangaDir, "_library.json"))?.let { arr ->
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val s = o.optString("source"); val c = o.optString("comic_id")
                if (s.isNotBlank() && c.isNotBlank()) {
                    titles["$s|$c"] = o.optString("title").ifBlank { c }
                }
            }
        }
        return titles
    }

    private fun diskManga(rootDir: File, source: String, comicId: String, titles: Map<String, String>): OfflineManga? {
        val catalog = mangaFileCatalog(rootDir, source, comicId)
        val chapters = catalog.chapters
        if (chapters.isEmpty()) return null
        val title = mangaSourceAliases(source).asSequence()
            .mapNotNull { titles["$it|$comicId"]?.takeIf(String::isNotBlank) }
            .firstOrNull { it != comicId } ?: catalog.bookTitle.ifBlank { comicId }
        return OfflineManga(
            source = source,
            comicId = comicId,
            title = title,
            chapterCount = chapters.size,
            imageCount = chapters.sumOf { it.second.size },
        )
    }

    /** 已下载的（章节id → 图片文件列表，按页码排序） */
    fun mangaChapters(ctx: Context, source: String, comicId: String): List<Pair<String, List<File>>> {
        return mangaChaptersFrom(runtimeDir(ctx), source, comicId)
    }

    internal fun mangaChaptersFrom(
        rootDir: File, source: String, comicId: String,
    ): List<Pair<String, List<File>>> = mangaFileCatalog(rootDir, source, comicId).chapters

    internal class MangaFileCatalog(
        val chapters: List<Pair<String, List<File>>>,
        private val labels: Map<String, String>,
        private val aliases: Map<String, String>,
        val rightToLeft: Boolean = false,
        private val groups: Map<String, String> = emptyMap(),
        private val exactIds: Set<String> = emptySet(),
        val bookTitle: String = "",
        private val releaseLabels: Map<String, String> = emptyMap(),
    ) {
        private fun chapter(id: String) =
            MangaChapter(id, labels[id].orEmpty(), groups[id].orEmpty(), releaseLabels[id].orEmpty())

        val readingChapters by lazy { chapters.map { (id, _) -> chapter(id) } }
        val recordedChapters by lazy {
            labels.keys.filter { stableId(it) == it }.map(::chapter)
        }
        private val localIds by lazy { chapters.mapTo(HashSet()) { it.first } }
        // Include undownloaded manifest rows when deciding whether an old label is unique.
        private val byLabel by lazy {
            labels.entries.groupBy({ mangaReadIdentityLabel(it.value) }, { stableId(it.key) })
                .mapValues { (_, ids) -> ids.distinct().singleOrNull() }
        }

        private fun stableId(id: String) = if (id in localIds) id else aliases[id] ?: id

        fun readablePosition(cursor: MangaShortcutPosition): MangaShortcutPosition? {
            val id = resolveReadId(cursor.id, if (cursor.id.isBlank()) cursor.label else "") ?: return null
            val pages = chapters.firstOrNull { it.first == id }?.second ?: return null
            return if (cursor.page in 1..pages.size) cursor.copy(id = id, label = labels[id].orEmpty().ifBlank { id }) else null
        }

        fun resolveReadId(id: String, label: String): String? {
            val stable = stableId(id)
            if (stable in localIds) return stable
            if (id in labels || label.isBlank()) return null
            return byLabel[mangaReadIdentityLabel(label)]?.takeIf { it in localIds && it !in exactIds }
        }
    }

    private val jmBookNumber = Regex("""(?:jm)?\s*(\d+)""", RegexOption.IGNORE_CASE)

    internal fun matchesMangaHistoryKey(key: String, source: String, comicId: String): Boolean {
        val separator = key.indexOf(':')
        if (separator < 0 || !sameMangaIdentitySource(key.substring(0, separator), source)) return false
        val stored = key.substring(separator + 1)
        return canonicalMangaId(source, stored) == canonicalMangaId(source, comicId)
    }

    internal fun canonicalMangaId(source: String, id: String): String =
        if (source == "jm") jmBookNumber.matchEntire(id.trim())?.groupValues?.get(1) ?: id.trim() else id

    internal data class MangaFileHistory(val readIds: Set<String>, val position: MangaShortcutPosition?,
                                         val timestamp: Double = 0.0, val claimed: Boolean = false) {
        val claimedPosition get() = position.takeIf { claimed }
    }
    private data class FileCursor(val at: Double, val claimed: Boolean, val position: MangaShortcutPosition)

    /** Read the shared history as a stream. Only the selected work contributes read IDs. */
    internal fun mangaFileReadIds(
        rootDir: File, source: String, comicId: String, catalog: MangaFileCatalog,
    ): Set<String> = mangaFileHistory(rootDir, source, comicId, catalog).readIds

    internal fun mangaFileHistory(rootDir: File, source: String, comicId: String, catalog: MangaFileCatalog): MangaFileHistory {
        val history = File(rootDir, "manga/_history.json")
        var newest: FileCursor? = null
        val ids = mutableSetOf<String>()
        // Read pending first: the engine publishes the history before acknowledging an observation.
        for (event in OfflineMangaReads.pending(rootDir, source, comicId)) {
            val pos = MangaShortcutPosition.from(event)
            catalog.resolveReadId(pos.id, "")?.let(ids::add)
            val ts = event.getDouble("ts")
            if (ts > (newest?.at ?: Double.NEGATIVE_INFINITY)) newest = FileCursor(ts, false, pos)
        }
        if (!history.exists()) return MangaFileHistory(ids, newest?.position, newest?.at ?: 0.0)
        val decoder = Charsets.UTF_8.newDecoder()
        JsonReader(java.io.InputStreamReader(history.inputStream(), decoder).buffered()).use { reader ->
            reader.beginObject()
            while (reader.hasNext()) {
                if (matchesMangaHistoryKey(reader.nextName(), source, comicId)) {
                    val cursor = readMangaHistoryRow(reader) { id, label ->
                        catalog.resolveReadId(id, label)?.let(ids::add)
                    }
                    if (cursor.at >= (newest?.at ?: Double.NEGATIVE_INFINITY)) newest = cursor
                } else reader.skipValue()
            }
            reader.endObject()
            check(reader.peek() == JsonToken.END_DOCUMENT)
        }
        return MangaFileHistory(ids, newest?.position?.takeIf { it.id.isNotBlank() || it.label.isNotBlank() },
            newest?.at ?: 0.0, newest?.claimed == true)
    }

    private fun readMangaHistoryRow(reader: JsonReader, record: (String, String) -> Unit): FileCursor {
        fun optionalText(): String {
            if (reader.peek() != JsonToken.NULL) return reader.nextString()
            reader.nextNull()
            return ""
        }
        var currentId = ""
        var currentLabel = ""
        var position = ""
        var claimed = false
        var at = 0.0
        reader.beginObject()
        while (reader.hasNext()) {
            when (reader.nextName()) {
                "chapter_id" -> currentId = optionalText()
                "chapter_label" -> currentLabel = optionalText()
                "pos" -> position = optionalText()
                "ts" -> if (reader.peek() in listOf(JsonToken.NUMBER, JsonToken.STRING)) at = reader.nextString().toDoubleOrNull() ?: 0.0 else reader.skipValue()
                "position_claimed" -> if (reader.peek() == JsonToken.BOOLEAN) claimed = reader.nextBoolean() else reader.skipValue()
                "read_chapter_ids" -> {
                    reader.beginArray()
                    while (reader.hasNext()) record(reader.nextString(), "")
                    reader.endArray()
                }
                "read_chapters" -> {
                    reader.beginArray()
                    while (reader.hasNext()) {
                        var id = ""
                        var label = ""
                        reader.beginObject()
                        while (reader.hasNext()) when (reader.nextName()) {
                            "id" -> id = optionalText()
                            "label" -> label = optionalText()
                            else -> reader.skipValue()
                        }
                        reader.endObject()
                        record(id, label)
                    }
                    reader.endArray()
                }
                else -> reader.skipValue()
            }
        }
        reader.endObject()
        val pos = MangaShortcutPosition.from(JSONObject().put("chapter_id", currentId).put("chapter_label", currentLabel).put("pos", position))
        if (!claimed) record(pos.id, pos.label)
        return FileCursor(at, claimed, pos)
    }

    private fun scanMangaChapters(
        rootDir: File, source: String, comicId: String,
    ): MangaFileCatalog {
        data class MangaRoot(
            val alias: String,
            val dir: File,
            val metadata: Map<String, MangaChapterMetadata>,
            val full: Map<String, MangaChapterMetadata>,
            val directories: Set<String>,
            val legacyCache: Boolean,
            val direction: String?,
            val title: String,
        )

        val mangaDir = File(rootDir, "manga")
        val aliases = mangaSourceAliases(source)
        val cacheRoot = MangaCacheLocation.rootFor(rootDir)
        if (aliases.none { alias ->
                File(mangaDir, "downloads/$alias/$comicId").isDirectory ||
                    File(cacheRoot, "$alias/$comicId/_info.json").isFile
            }) return MangaFileCatalog(emptyList(), emptyMap(), emptyMap())
        val roots = aliases.flatMap { alias ->
            listOf(
                File(mangaDir, "downloads/$alias/$comicId") to false,
                File(cacheRoot, "$alias/$comicId") to true,
            ).mapNotNull { (dir, legacyCache) ->
                if (!dir.isDirectory) return@mapNotNull null
                val manifest = readJson(File(dir, "_info.json"))
                val full = readJson(File(dir, "_info_full.json"))?.optJSONObject("data")
                val saved = chapterMetadata(dir, manifest)
                val directories = if (legacyCache && saved.isEmpty()) emptySet() else dir.listFiles().orEmpty().asSequence()
                    .filter { (!legacyCache || it.name in saved) && !it.name.endsWith(".repair_old") && it.isDirectory }
                    .map { it.name }.toSet()
                MangaRoot(alias, dir, saved, chapterMetadata(dir, full, fullCatalog = true),
                    directories, legacyCache, manifest?.optString("page_direction")?.takeIf(String::isNotBlank)
                        ?: full?.optString("page_direction"),
                    manifest?.optString("title").orEmpty().ifBlank { full?.optString("title").orEmpty() })
            }
        }
        // Download manifests own their IDs. Cached catalogs can fill missing fields by exact ID.
        val metadata = LinkedHashMap<String, MangaChapterMetadata>()
        roots.forEach { root -> root.metadata.forEach { (id, row) -> metadata.putIfAbsent(id, row) } }
        val declaredIds = metadata.keys.toSet()
        roots.forEach { root ->
            root.full.forEach { (id, hint) ->
                val saved = metadata[id]
                metadata[id] = when {
                    saved == null -> hint
                    else -> {
                        val named = if (saved.sortName.isBlank() || saved.sortName == id) hint else saved
                        named.copy(ordinal = saved.ordinal, group = saved.group.ifBlank { hint.group },
                            isVolume = named.isVolume || (hint.isVolume && named.sortName == hint.sortName),
                            releaseLabel = saved.releaseLabel.ifBlank { hint.releaseLabel },
                            exactIdOnly = saved.exactIdOnly || hint.exactIdOnly)
                    }
                }
            }
        }
        // Old CopyManga APP/Web adapters may persist different chapter IDs for the
        // same source chapter. Match their persisted Unicode-normalized labels, but
        // only when each alias has at most one row for that label; duplicate labels
        // within one catalog are ambiguous and must remain distinct.
        val idsByNameAndAlias = mutableMapOf<String, MutableMap<String, MutableSet<String>>>()
        val groupByName = mutableMapOf<String, String>()
        val ambiguousNames = mutableSetOf<String>()
        val exactIds = mutableSetOf<String>()
        roots.forEach { root ->
            for ((id, row) in root.metadata.asSequence() + root.full.asSequence()) {
                if (row.exactIdOnly) exactIds.add(id)
                val name = mangaChapterIdentityName(row.sortName)
                if (name.isNotEmpty()) {
                    val chosenName = mangaChapterIdentityName(metadata[id]?.sortName.orEmpty())
                    if (chosenName != name) {
                        ambiguousNames.add(chosenName)
                        ambiguousNames.add(name)
                    }
                    val ids = idsByNameAndAlias.getOrPut(name) { mutableMapOf() }
                        .getOrPut(root.alias) { mutableSetOf() }
                    ids.add(id)
                    val group = mangaGroupIdentityName(row.group)
                    val previousGroup = if (group.isEmpty()) null else groupByName.putIfAbsent(name, group)
                    if (id !in declaredIds || row.exactIdOnly || ids.size > 1 || (previousGroup != null && previousGroup != group)) {
                        ambiguousNames.add(name)
                    }
                }
            }
        }
        val transports = roots.groupBy { it.alias }
        val ids = roots.flatMap { it.directories }.toSortedSet()
        val out = ids.mapNotNull { chapterId ->
            val counts = mutableSetOf<Int>()
            val copies = mutableListOf<MangaPageCopy>()
            for (transport in transports.values) {
                val hintedCounts = transport.mapNotNull { it.full[chapterId]?.expectedPageCount }.toSet()
                val effective = mutableSetOf<Int>()
                for (root in transport) {
                    val declared = root.metadata[chapterId]
                    val hasPagesDir = chapterId in root.directories
                    if (declared == null && !hasPagesDir) continue
                    val expected = declared?.expectedPageCount ?: root.full[chapterId]?.expectedPageCount
                    val sizes = expected?.let(::setOf) ?: hintedCounts
                    effective.addAll(sizes)
                    if (!hasPagesDir) continue
                    val pages = indexedChapterPages(File(root.dir, chapterId))
                    if (pages.isNotEmpty()) copies += MangaPageCopy(pages, sizes.singleOrNull(), root.legacyCache)
                }
                counts.addAll(effective.ifEmpty { hintedCounts })
            }
            readableChapterPages(copies, counts)?.let { chapterId to it }
        }

        val canonicalIds = roots.filter {
            it.alias == canonicalMangaSource(source) && !it.legacyCache
        }.flatMap { it.metadata.keys }.toSet()
        val aliasesById = mutableMapOf<String, String>()
        val deduplicated = out.groupBy { (chapterId, _) ->
            val name = metadata[chapterId]?.let { mangaChapterIdentityName(it.sortName) }.orEmpty()
            if (name.isNotEmpty() && name !in ambiguousNames) "name:$name" else "id:$chapterId"
        }.mapNotNull { (identity, aliases) ->
            val bestPages = aliases.maxByOrNull { it.second.size } ?: return@mapNotNull null
            val stableId = aliases.firstOrNull { it.first in canonicalIds }?.first
                ?: bestPages.first
            if (identity.startsWith("name:")) {
                idsByNameAndAlias[identity.removePrefix("name:")]?.values?.forEach { ids ->
                    ids.filter { it != stableId }.forEach { aliasesById[it] = stableId }
                }
            }
            stableId to bestPages.second
        }

        val volumeRank = { id: String -> if (metadata[id]?.isVolume == true) 0 else 1 }
        val order = if (source == "local_cbz") {
            compareBy(volumeRank, { id -> metadata[id]?.ordinal ?: Int.MAX_VALUE })
        } else compareBy(volumeRank,
            { id -> metadata[id]?.sortCategory ?: Int.MAX_VALUE },
            { id -> metadata[id]?.sortNumber ?: Double.POSITIVE_INFINITY },
            { id -> metadata[id]?.sortVolume ?: Double.POSITIVE_INFINITY },
            { id -> metadata[id]?.sortName.orEmpty() },
            { id -> metadata[id]?.ordinal ?: Int.MAX_VALUE },
            { id -> id },
        )
        val pagesById = deduplicated.toMap()
        val orderedIds = (metadata.keys + pagesById.keys).sortedWith(order)
        val sorted = orderedIds.mapNotNull { id -> pagesById[id]?.let { id to it } }
        val direction = roots.firstNotNullOfOrNull { it.direction?.takeIf { d -> d == "rtl" || d == "ltr" } }
        return MangaFileCatalog(sorted, orderedIds.associateWith { metadata[it]?.sortName.orEmpty() }, aliasesById, direction == "rtl",
            metadata.mapValues { it.value.group }, exactIds, roots.firstOrNull { it.title.isNotBlank() }?.title.orEmpty(),
            metadata.mapNotNull { (id, row) -> row.releaseLabel.takeIf { it.isNotEmpty() }?.let { id to it } }.toMap())
    }

    private data class MangaChapterMetadata(
        val ordinal: Int,
        val isVolume: Boolean,
        val expectedPageCount: Int?,
        val sortCategory: Int,
        val sortNumber: Double,
        val sortVolume: Double,
        val sortName: String,
        val group: String,
        val exactIdOnly: Boolean,
        val releaseLabel: String,
    )

    /** Use the persisted source catalog for both completeness checks and volume-first reading. */
    private fun chapterMetadata(comicDir: File, manifest: JSONObject?, fullCatalog: Boolean = false): Map<String, MangaChapterMetadata> {
        if (manifest == null) return emptyMap()
        return buildMap {
            val fields = if (fullCatalog) listOf("volumes", "chapters") else listOf("chapters")
            for (field in fields) {
                val rows = manifest.optJSONArray(field) ?: continue
                for (i in 0 until rows.length()) {
                    val row = rows.optJSONObject(i) ?: continue
                    if (row.isNull("id")) continue
                    val id = row.optString("id")
                    if (id.isBlank() || containsKey(id)) continue
                    val name = if (row.isNull("name")) "" else row.optString("name")
                    val sort = mangaChapterSortKey(name)
                    val count = row.optInt("download_page_count", 0).takeIf { it > 0 }
                    put(id, MangaChapterMetadata(
                        ordinal = size,
                        isVolume = if (comicDir.parentFile?.name == "local_cbz")
                            isVolumeOnlyTitle(name.substringAfterLast('/'))
                        else (sort.first == 1 && sort.third.isFinite()) ||
                            (field == "volumes" && !volumeMarker.containsMatchIn(name)),
                        expectedPageCount = count,
                        sortCategory = sort.first,
                        sortNumber = sort.second,
                        sortVolume = sort.third,
                        sortName = name,
                        group = row.optString("group").takeUnless { row.isNull("group") }.orEmpty(),
                        releaseLabel = row.optJSONObject("release")?.mangaReleaseLabel().orEmpty(),
                        exactIdOnly = row.optBoolean("local_archive") ||
                            (row.optJSONObject("release")?.length() ?: 0) > 0 ||
                            (!row.isNull("release_slot") && row.optString("release_slot").isNotBlank()),
                    ))
                }
            }
        }
    }

    /** Mirrors engine.manga.download_manager._VOL_ONLY_RE (whole-title match only). */
    private const val VOLUME_NUMBER = """(\d+|[一二三四五六七八九十百零〇廿卅]+)"""
    private val volumeOnlyTitle = Regex(
        """(?:單行本|单行本)?\s*(?:第\s*$VOLUME_NUMBER\s*[卷巻]|[卷巻]\s*$VOLUME_NUMBER|""" +
            """$VOLUME_NUMBER\s*[卷巻]|Vol(?:ume)?\.?\s*(\d+))""", RegexOption.IGNORE_CASE)

    private fun isVolumeOnlyTitle(title: String) = volumeOnlyTitle.matches(title.trim())

    private const val CHAPTER_NUMERAL = """(?:\d+(?:\.\d+)?|[零〇一二两兩三四五六七八九十百廿卅]+)"""
    private val numberedEpisode = Regex("""第\s*($CHAPTER_NUMERAL)(?:\s*[-–—－~～]\s*$CHAPTER_NUMERAL)?\s*(?:话|話|回|章|集|话数|話数)""")
    private val volumeMarker = Regex("""(?:第\s*)?($CHAPTER_NUMERAL)\s*[卷巻]|[卷巻]\s*($CHAPTER_NUMERAL)|Vol(?:ume)?\.?\s*(\d+(?:\.\d+)?)""", RegexOption.IGNORE_CASE)
    private val extraTitle = Regex(
        "特别篇|特別篇|番外|休載|休载|贺图|賀圖|公告|通知|後記|后记|" +
            "外传|外傳|小剧场|小劇場|总集篇|總集篇|设定集|設定集|插图|插圖|" +
            "动画化|動畫化|纪念|紀念|预告|預告|附錄|附录|加筆|加笔|宣傳圖|宣传图|單本|单本|Extra\\b|OVA|SP\\b",
        RegexOption.IGNORE_CASE,
    )

    private val translatedEpisode = Regex(
        """^\s*(?:[eé]pisode|episodio|エピソード|제)\s*(\d+(?:\.\d+)?)\s*(?:화\s*)?(?=[:：]|$)""", RegexOption.IGNORE_CASE)

    /**
     * Keep legacy offline manifests in the same display order as the service's
     * `_sort_chapters`: numeric episodes first, then volume-only entries, then
     * appendices/unnumbered entries. New manifests may already be canonical, but
     * old users must not get a different chapter order merely because they are offline.
     */
    private fun mangaChapterSortKey(title: String): Triple<Int, Double, Double> {
        val name = title.trim()
        volumeOnlyTitle.matchEntire(name)?.let { match ->
            val number = match.groupValues.drop(1).first(String::isNotEmpty)
            return Triple(1, Double.POSITIVE_INFINITY, parseMangaNumber(number))
        }
        val episode = numberedEpisode.find(name)?.groupValues?.get(1)?.let(::parseMangaNumber)
            ?: translatedEpisode.find(name)?.groupValues?.get(1)?.toDoubleOrNull()
        val volume = volumeMarker.find(name)?.groupValues?.drop(1)?.firstOrNull(String::isNotEmpty)
            ?.let(::parseMangaNumber)
        if (episode != null) return Triple(0, episode, volume ?: 0.0)
        val extra = extraTitle.containsMatchIn(name)
        if (volume != null && !extra) return Triple(1, Double.POSITIVE_INFINITY, volume)

        Regex("^\\s*(\\d+(?:\\.\\d+)?)\\s*$").find(name)?.let {
            return Triple(0, it.groupValues[1].toDoubleOrNull() ?: Double.POSITIVE_INFINITY, 0.0)
        }
        if (!extra) {
            Regex("(?<![\\d.])(\\d{1,4})\\s*[-–—－]\\s*(\\d+)(?=[\\s(（)）]|$)")
                .find(name)?.let {
                    val number = "${it.groupValues[1]}.${it.groupValues[2]}".toDoubleOrNull()
                    if (number != null) return Triple(0, number, 0.0)
                }
            Regex("(?<![\\d.\\-–—－~])(\\d{1,4}(?:\\.\\d+)?)(?=[\\s(（)）]|$)")
                .find(name)?.let {
                    val number = it.groupValues[1].toDoubleOrNull()
                    if (number != null) return Triple(0, number, 0.0)
                }
        }
        return Triple(1, Double.POSITIVE_INFINITY, Double.POSITIVE_INFINITY)
    }

    private data class MangaPageCopy(val pages: Map<Int, File>, val expected: Int?, val cache: Boolean)

    private fun indexedChapterPages(dir: File): Map<Int, File> {
        val pages = sortedMapOf<Int, File>()
        for (file in dir.listFiles().orEmpty().sortedBy { it.name }) {
            val index = pageIndex(file.name) ?: continue
            if (index !in pages && isReadableImage(file)) pages[index] = file
        }
        return pages
    }

    /** Prefer a verified complete copy, then join only fragments with compatible page counts. */
    private fun readableChapterPages(copies: List<MangaPageCopy>, counts: Set<Int>): List<File>? {
        fun complete(pages: Map<Int, File>, expected: Int?) = pages.isNotEmpty() &&
            (expected == null || pages.size == expected) && pages.keys.withIndex().all { (i, page) -> i == page }

        if (copies.isEmpty()) return null
        val preferred = copies.sortedWith(compareByDescending<MangaPageCopy> { it.pages.size }.thenBy { it.cache })
        val verified = preferred.firstOrNull { it.expected != null && complete(it.pages, it.expected) }
        if (verified != null) return verified.pages.values.toList()
        if (counts.size > 1) return null
        val expected = counts.singleOrNull()
        val longest = preferred.first()
        if (complete(longest.pages, expected)) {
            val coversAll = expected != null || preferred.all { longest.pages.keys.containsAll(it.pages.keys) }
            if (coversAll) return longest.pages.values.toList()
        }
        val merged = sortedMapOf<Int, File>()
        for (copy in preferred) copy.pages.forEach { (i, page) -> merged.putIfAbsent(i, page) }
        return merged.takeIf { complete(it, expected) }?.values?.toList()
    }

    private val pageFileName = Regex("^(\\d+)(?:\\.[^.]+)?$")

    internal fun pageIndex(name: String): Int? {
        val match = pageFileName.matchEntire(name) ?: return null
        return match.groupValues[1].toIntOrNull()
    }

    /** Align offline discovery with the engine's image-header integrity check. */
    internal fun isReadableImage(file: File): Boolean {
        if (!isImage(file.name) || pageIndex(file.name) == null || !file.isFile) return false
        return try {
            val header = ByteArray(12)
            java.io.DataInputStream(file.inputStream()).use { it.readFully(header) }
            (header[0] == 0xff.toByte() && header[1] == 0xd8.toByte()) ||
                header.copyOfRange(0, 8).contentEquals(
                    byteArrayOf(0x89.toByte(), 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a)) ||
                header.copyOfRange(0, 6).contentEquals("GIF87a".toByteArray()) ||
                header.copyOfRange(0, 6).contentEquals("GIF89a".toByteArray()) ||
                (header.copyOfRange(0, 4).contentEquals("RIFF".toByteArray()) &&
                    header.copyOfRange(8, 12).contentEquals("WEBP".toByteArray())) ||
                (header.copyOfRange(4, 8).contentEquals("ftyp".toByteArray()) &&
                    (header.copyOfRange(8, 12).contentEquals("avif".toByteArray()) ||
                        header.copyOfRange(8, 12).contentEquals("avis".toByteArray())))
        } catch (_: Exception) {
            false
        }
    }

    /**
     * 是否算"一张已下载的图"。
     *
     * ⚠ **必须与服务端的扩展名白名单逐字一致**：服务端在 5 处使用
     * `(".webp", ".jpg", ".jpeg", ".png", ".gif", ".avif")`
     * （`server/manga_api.py` 的媒体路由与目录扫描、`engine/manga/downloader.py`
     * 的 `cache_path` 校验），且还有 AVIF magic byte 识别。
     * 客户端此前少了 `.avif` → 纯 avif 的章节会被**整章漏计**：图数偏少，
     * 若该话是唯一已下载的话，整部漫画甚至**不进离线书架**（内容明明在本机）。
     * 由 `OfflineIndexTest` 钉住这份契约。
     * 说明：`.avif` 的实际解码能力取决于系统（Android 12+ 的平台解码器支持），
     * 旧设备上与在线阅读同样可能不显示——这是解码能力问题，不是索引问题，
     * 索引必须先把"本机有什么"如实列出来。
     */
    internal fun isImage(name: String): Boolean {
        val n = name.lowercase()
        return n.endsWith(".jpg") || n.endsWith(".jpeg") || n.endsWith(".png") ||
            n.endsWith(".webp") || n.endsWith(".gif") || n.endsWith(".avif")
    }
}

private const val READ_NUMBER = """(\d+(?:\.\d+)?|[零〇一二两兩三四五六七八九十百廿卅]+)"""
private const val READ_RANGE = """$READ_NUMBER(?:\s*[-–—~至到]\s*$READ_NUMBER)?"""
private val suffixOrdinal = Regex("""(?:第\s*)?$READ_RANGE\s*(话数|话|章|回|集|卷)""")
private val prefixOrdinal = Regex("""(volume|vol|卷|chapter|ch|episode)\.?\s*$READ_RANGE""")
private val plainOrdinal = Regex("""\d+(?:\.\d+)?""")

/** Complete ordinals may migrate. Keep subtitles, volume type and both range bounds. */
internal fun mangaReadIdentityLabel(label: String): String {
    val text = mangaChapterIdentityName(label).replace('話', '话').replace('巻', '卷').replace('數', '数')
    if (text.isEmpty()) return ""
    fun ordinal(unit: String, start: String, end: String): String {
        fun number(value: String): String {
            if (value.first().isDigit()) {
                val whole = value.substringBefore('.').trimStart('0').ifEmpty { "0" }
                return whole + if ('.' in value) "." + value.substringAfter('.') else ""
            }
            if (value.length > 9) return value
            val parsed = parseMangaNumber(value)
            return if (parsed.isFinite()) parsed.toLong().toString() else value
        }
        val kind = if (unit in setOf("卷", "vol", "volume")) "volume" else "episode"
        return "$kind:" + number(start) + if (end.isEmpty()) "" else "-" + number(end)
    }
    suffixOrdinal.matchEntire(text)?.destructured?.let { (start, end, unit) -> return ordinal(unit, start, end) }
    prefixOrdinal.matchEntire(text)?.destructured?.let { (unit, start, end) -> return ordinal(unit, start, end) }
    return if (plainOrdinal.matches(text)) ordinal("话", text, "") else "title:$text"
}

/** Keep alias matching aligned with the server's NFKC/whitespace/case-fold key. */
private val identityWhitespace = Regex("\\s+")

private fun mangaChapterIdentityName(value: String): String =
    Normalizer.normalize(value, Normalizer.Form.NFKC)
        .trim().replace(identityWhitespace, " ").lowercase(Locale.ROOT)

private fun mangaGroupIdentityName(value: String): String = when (val key = mangaChapterIdentityName(value)) {
    "默认", "默認", "default", "正篇", "正片", "本篇", "主线", "主線" -> "default"
    else -> key
}

private fun parseMangaNumber(token: String): Double {
    token.toDoubleOrNull()?.let { return it }
    val digits = mapOf('零' to 0, '〇' to 0, '一' to 1, '二' to 2, '两' to 2,
        '兩' to 2, '三' to 3, '四' to 4, '五' to 5, '六' to 6, '七' to 7,
        '八' to 8, '九' to 9)
    if (token == "廿") return 20.0
    if (token == "卅") return 30.0
    if (token.startsWith("廿")) return 20.0 + parseMangaNumber(token.drop(1))
    if (token.startsWith("卅")) return 30.0 + parseMangaNumber(token.drop(1))
    if ('十' !in token && '百' !in token) {
        return token.mapIndexed { index, char ->
            (digits[char] ?: return Double.POSITIVE_INFINITY) *
                Math.pow(10.0, (token.length - index - 1).toDouble())
        }.sum()
    }
    var section = 0
    var pending: Int? = null
    for (char in token) {
        when {
            char in digits -> pending = digits.getValue(char)
            char == '十' -> { section += (pending ?: 1) * 10; pending = null }
            char == '百' -> { section += (pending ?: 1) * 100; pending = null }
            else -> return Double.POSITIVE_INFINITY
        }
    }
    return (section + (pending ?: 0)).toDouble()
}
