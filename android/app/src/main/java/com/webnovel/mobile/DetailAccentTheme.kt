package com.webnovel.mobile

import android.app.Activity
import android.app.UiModeManager
import android.content.ContextWrapper
import android.content.Context
import android.content.SharedPreferences
import android.database.ContentObserver
import android.graphics.drawable.ColorDrawable
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import androidx.core.graphics.ColorUtils
import androidx.core.view.WindowCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

private data class AccentChoice(val cover: Boolean, val fixed: FixedAccent)
private fun SharedPreferences.choice() = AccentChoice(getBoolean("cover", false),
    FixedAccent.entries.find { it.name == getString("fixed", null) } ?: FixedAccent.Ink)

@Composable
private fun choice(): Pair<SharedPreferences, AccentChoice> {
    val prefs = LocalContext.current.getSharedPreferences("detail_accent", Context.MODE_PRIVATE)
    var value by remember(prefs) { mutableStateOf(prefs.choice()) }
    DisposableEffect(prefs) {
        val listener = SharedPreferences.OnSharedPreferenceChangeListener { _, _ -> value = prefs.choice() }
        prefs.registerOnSharedPreferenceChangeListener(listener)
        value = prefs.choice()
        onDispose { prefs.unregisterOnSharedPreferenceChangeListener(listener) }
    }
    return prefs to value
}

@Composable
internal fun DetailAccentEntry() {
    val (prefs, value) = choice()
    var open by rememberSaveable { mutableStateOf(false) }
    TextButton(onClick = { open = true }, modifier = Modifier.heightIn(min = 48.dp).testTag("detail_color_entry")) {
        Text("作品详情配色 · " + if (value.cover) "随本地封面" else value.fixed.label)
    }
    if (open) AlertDialog(onDismissRequest = { open = false }, title = { Text("作品详情配色") }, text = {
        Column(Modifier.verticalScroll(rememberScrollState())) {
            Column(Modifier.selectableGroup()) {
                PaletteOption("固定配色", !value.cover) { prefs.edit().putBoolean("cover", false).apply() }
                PaletteOption("随本地封面", value.cover) { prefs.edit().putBoolean("cover", true).apply() }
            }
            HorizontalDivider()
            Text(if (value.cover) "封面缺失或没有明显色彩时使用" else "固定强调色")
            Column(Modifier.selectableGroup()) {
                FixedAccent.entries.forEach { color ->
                    PaletteOption(color.label, value.fixed == color) { prefs.edit().putString("fixed", color.name).apply() }
                }
            }
        }
    }, confirmButton = { TextButton(onClick = { open = false }) { Text("完成") } })
}

@Composable
private fun PaletteOption(label: String, selected: Boolean, select: () -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).selectable(selected, role = Role.RadioButton, onClick = select),
        verticalAlignment = Alignment.CenterVertically) {
        RadioButton(selected = selected, onClick = null)
        Text(label, Modifier.padding(start = 12.dp))
    }
}

@Composable
private fun highContrast(ctx: Context): Boolean {
    val manager = remember(ctx) { ctx.getSystemService(Context.UI_MODE_SERVICE) as UiModeManager }
    fun read() = Settings.Secure.getInt(ctx.contentResolver, "high_text_contrast_enabled", 0) != 0 ||
        (Build.VERSION.SDK_INT >= 34 && manager.contrast > 0f)
    var enabled by remember(ctx) { mutableStateOf(read()) }
    DisposableEffect(ctx) {
        val observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
            override fun onChange(selfChange: Boolean) { enabled = read() }
        }
        ctx.contentResolver.registerContentObserver(Settings.Secure.getUriFor("high_text_contrast_enabled"), false, observer)
        val remove: () -> Unit = if (Build.VERSION.SDK_INT >= 34) {
            val listener = UiModeManager.ContrastChangeListener { enabled = read() }
            manager.addContrastChangeListener(ctx.mainExecutor, listener)
            val unregister = { manager.removeContrastChangeListener(listener) }
            unregister
        } else { {} }
        onDispose { ctx.contentResolver.unregisterContentObserver(observer); remove() }
    }
    return enabled
}

@Composable
internal fun DetailAccentScaffold(cover: DetailCover, revision: Any? = null, topBar: @Composable () -> Unit = {},
    content: @Composable (PaddingValues) -> Unit) {
    val ctx = LocalContext.current.applicationContext
    val (_, preference) = choice()
    val owner = LocalLifecycleOwner.current
    var resume by remember { mutableIntStateOf(0) }
    DisposableEffect(owner) {
        val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_RESUME) resume++ }
        owner.lifecycle.addObserver(observer)
        onDispose { owner.lifecycle.removeObserver(observer) }
    }
    var sampled by remember(cover, preference.cover, revision, resume) { mutableStateOf<Int?>(null) }
    LaunchedEffect(cover, preference.cover, revision, resume) {
        if (preference.cover) sampled = withContext(Dispatchers.IO) {
            try { readDetailAccent(ctx, cover) } catch (_: Exception) { null }
        }
    }
    val dark = isSystemInDarkTheme()
    val host = LocalContext.current
    DisposableEffect(host, dark) {
        val window = generateSequence(host) { (it as? ContextWrapper)?.baseContext }
            .filterIsInstance<Activity>().firstOrNull()?.window
        if (dark && window != null) {
            val bars = WindowCompat.getInsetsController(window, window.decorView)
            // On API 35 gesture navigation both bars are transparent over the window.
            val originalBackground = window.decorView.background
            val darkBackground = 0xff171b1f.toInt()
            window.setBackgroundDrawable(ColorDrawable(darkBackground))
            val status = window.statusBarColor
            val nav = window.navigationBarColor
            val lightStatus = bars.isAppearanceLightStatusBars
            val lightNav = bars.isAppearanceLightNavigationBars
            window.statusBarColor = darkBackground
            window.navigationBarColor = darkBackground
            bars.isAppearanceLightStatusBars = false
            bars.isAppearanceLightNavigationBars = false
            onDispose {
                window.setBackgroundDrawable(originalBackground)
                window.statusBarColor = status
                window.navigationBarColor = nav
                bars.isAppearanceLightStatusBars = lightStatus
                bars.isAppearanceLightNavigationBars = lightNav
            }
        } else onDispose {}
    }
    val base = if (dark) darkColorScheme(
        surface = Color(0xFF1B2024), background = Color(0xFF171B1F), surfaceVariant = Color(0xFF2E3439),
        surfaceContainer = Color(0xFF252A2E), onSurface = Color(0xFFF0F2F3), onSurfaceVariant = Color(0xFFCCD1D4)
    ) else MaterialTheme.colorScheme
    val high = highContrast(ctx)
    val scheme = remember(base, preference.fixed, sampled, high) {
        val color = legibleAccent(sampled ?: preference.fixed.rgb,
            listOf(base.background, base.surface, base.surfaceVariant, base.surfaceContainer,
                base.surfaceContainerHigh, base.surfaceContainerHighest).map(Color::toArgb), high)
        val ink = if (ColorUtils.calculateContrast(android.graphics.Color.WHITE, color) >=
            ColorUtils.calculateContrast(android.graphics.Color.BLACK, color)) Color.White else Color.Black
        base.copy(primary = Color(color), onPrimary = ink, secondary = Color(color), onSecondary = ink,
            primaryContainer = base.surfaceVariant, onPrimaryContainer = Color(color), surfaceTint = Color(color))
    }
    MaterialTheme(colorScheme = scheme) {
        Scaffold(modifier = Modifier.testTag("detail_accent_surface"), topBar = topBar, content = content)
    }
}

private data class DiskMangaDetailData(
    val book: OfflineStore.OfflineManga,
    val chapters: List<MangaChapter>,
    val unread: Int?,
    val resume: MangaShortcutPosition?,
    val claimed: Boolean,
    val missingPosition: Boolean,
)

private fun diskMangaDetail(root: java.io.File, source: String, comic: String): DiskMangaDetailData? {
    val book = OfflineStore.diskManga(root, source, comic) ?: return null
    val catalog = OfflineStore.mangaFileCatalog(root, source, comic)
    val history = try { OfflineStore.mangaFileHistory(root, source, comic, catalog) }
    catch (error: kotlinx.coroutines.CancellationException) { throw error }
    catch (_: Exception) { null }
    val widget = runCatching { WidgetDiskReading.latest(root) }.getOrNull()?.takeIf {
        it.manga && OfflineStore.matchesMangaHistoryKey(it.key, source, comic) && it.ts > (history?.timestamp ?: 0.0)
    }
    val cursor = widget?.let { MangaShortcutPosition.from(it.record) } ?: history?.position
    val resume = cursor?.let(catalog::readablePosition)
    return DiskMangaDetailData(book, catalog.readingChapters, history?.let { book.chapterCount - it.readIds.size },
        resume, widget == null && history?.claimed == true, cursor != null && resume == null)
}

@Composable
internal fun DiskMangaAccentDetail(source: String, comic: String, onBack: () -> Unit,
                                   onActivity: (String) -> Unit, onReconnect: () -> Unit, onReread: () -> Unit,
                                   onPrivateRead: ((String?, Int) -> Unit)? = null, onRead: (String?, Int) -> Unit) {
    val root = OfflineStore.runtimeDir(LocalContext.current)
    DetailAccentScaffold(DetailCover.Manga(source, comic)) { pad ->
        OfflineFileContent(source to comic, { diskMangaDetail(root, source, comic) }) { detail ->
            if (detail != null) ReadingPageTitle(ActivityBook("manga", comic, source), detail.book.title)
            LazyColumn(Modifier.padding(pad).fillMaxSize().testTag("disk_manga_catalog"),
                contentPadding = PaddingValues(16.dp)) {
                item {
                    TextButton(onClick = onBack) { Text("← 返回") }
                    detail?.let {
                        val copy = detail.book
                        Text(copy.title, style = MaterialTheme.typography.headlineSmall)
                        Text(copy.label)
                        Text(detail.unread?.let { "本地未读 $it 话" } ?: "本地已读记录暂不可用", Modifier.testTag("disk_manga_unread"))
                        val resume = detail.resume
                        Button(enabled = !detail.missingPosition, onClick = { onRead(resume?.id, resume?.page ?: 1) },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("manga_read_primary")) {
                            Text(when {
                                detail.missingPosition -> "原阅读位置不可用，请从目录选章"
                                resume == null -> "阅读本地漫画"
                                detail.claimed -> "从认领位置续读 · 第 ${resume.page} 页"
                                else -> "继续阅读 ${resume.label} · 第 ${resume.page} 页"
                            })
                        }
                        onPrivateRead?.let { open ->
                            PrivateReadingEntry(detail.chapters.isNotEmpty()) { open(resume?.id, resume?.page ?: 1) }
                        }
                        BookActivityEntry { onActivity(copy.title) }
                        DiskRetentionEntry(onReconnect)
                        TextButton(onClick = onReread) { Text("从本地首话重读") }
                        Text("本地目录", style = MaterialTheme.typography.titleMedium)
                    } ?: Text("本机没有可读的漫画内容")
                }
                items(detail?.chapters.orEmpty(), key = { it.id }) { chapter ->
                    TextButton(onClick = { onRead(chapter.id, 1) },
                        modifier = Modifier.fillMaxWidth().testTag("disk_manga_chapter:${chapter.id}")) {
                        Column(Modifier.fillMaxWidth()) {
                            Text(chapter.catalogLabel)
                            if (chapter.group.isNotBlank()) Text(chapter.group, style = MaterialTheme.typography.labelSmall)
                        }
                    }
                }
            }
        }
    }
}
